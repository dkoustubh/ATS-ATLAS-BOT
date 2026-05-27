import openpyxl
import os
import re
import logging
from app.config import settings

logger = logging.getLogger(__name__)

class ExcelLoader:
    def __init__(self):
        self.employees = []
        self.hods = {}  # hod_name.lower(): department_name
        self.projects = []
        self.load_data()

    def normalize_text(self, text):
        if text is None:
            return ""
        # Remove multiple spaces, convert to lowercase, and strip
        return re.sub(r'\s+', ' ', str(text)).strip().lower()

    def load_data(self):
        path = settings.employee_details_path
        if not os.path.exists(path):
            raise FileNotFoundError(f"Employee details excel not found at: {path}")

        wb = openpyxl.load_workbook(path, data_only=True)

        # 1. Load Master Employee
        if "Master Employee" in wb.sheetnames:
            sheet = wb["Master Employee"]
            # Find column indices
            headers = [self.normalize_text(cell.value) for cell in sheet[1]]
            
            id_idx = -1
            name_idx = -1
            dept_idx = -1

            for idx, h in enumerate(headers):
                if "id" in h:
                    id_idx = idx
                elif "name" in h and "dept" not in h and "department" not in h:
                    name_idx = idx
                elif "dept" in h or "department" in h:
                    dept_idx = idx

            # Fallback to defaults if headers don't match
            id_idx = id_idx if id_idx != -1 else 0
            name_idx = name_idx if name_idx != -1 else 1
            dept_idx = dept_idx if dept_idx != -1 else 2

            for r in range(2, sheet.max_row + 1):
                emp_id = sheet.cell(r, id_idx + 1).value
                emp_name = sheet.cell(r, name_idx + 1).value
                dept_name = sheet.cell(r, dept_idx + 1).value

                if emp_id and emp_name:
                    # Clean department name: normalize internal spaces
                    clean_dept = re.sub(r'\s+', ' ', str(dept_name or "")).strip()
                    self.employees.append({
                        "id": str(emp_id).strip(),
                        "name": str(emp_name).strip(),
                        "dept": clean_dept
                    })

        # 2. Load Master Department
        if "Master Department" in wb.sheetnames:
            sheet = wb["Master Department"]
            headers = [self.normalize_text(cell.value) for cell in sheet[1]]
            
            dept_idx = 0
            hod_idx = 1

            for idx, h in enumerate(headers):
                if "dept" in h or "department" in h:
                    dept_idx = idx
                elif "head" in h or "hod" in h or "manager" in h:
                    hod_idx = idx

            for r in range(2, sheet.max_row + 1):
                dept_name = sheet.cell(r, dept_idx + 1).value
                hod_name = sheet.cell(r, hod_idx + 1).value

                if dept_name and hod_name:
                    clean_dept = re.sub(r'\s+', ' ', str(dept_name)).strip()
                    clean_hod = re.sub(r'\s+', ' ', str(hod_name)).strip()
                    self.hods[clean_hod.lower()] = clean_dept

        # 3. Load Master Project
        if "Master Project" in wb.sheetnames:
            sheet = wb["Master Project"]
            headers = [self.normalize_text(cell.value) for cell in sheet[1]]
            
            code_idx = 0
            name_idx = 1
            client_idx = 2

            for idx, h in enumerate(headers):
                if "code" in h:
                    code_idx = idx
                elif "name" in h:
                    name_idx = idx
                elif "client" in h:
                    client_idx = idx

            for r in range(2, sheet.max_row + 1):
                code = sheet.cell(r, code_idx + 1).value
                name = sheet.cell(r, name_idx + 1).value
                client = sheet.cell(r, client_idx + 1).value

                if code and name:
                    self.projects.append({
                        "code": str(code).strip(),
                        "name": str(name).strip(),
                        "client": str(client or "").strip()
                    })

    async def load_from_db(self):
        """
        Loads employees, HODs, and projects from the remote database into memory.
        This provides high performance and fallback support.
        """
        from db.connection import db
        if not db.pool:
            logger.warning("Database not connected, cannot load master tables from database.")
            return False
            
        try:
            logger.info("Loading master directory data from remote PostgreSQL database...")
            
            # 1. Load Employees
            emp_rows = await db.fetch("SELECT employee_id, employee_name, department_name FROM master_employees;")
            if emp_rows:
                self.employees = []
                for r in emp_rows:
                    self.employees.append({
                        "id": r["employee_id"],
                        "name": r["employee_name"],
                        "dept": r["department_name"]
                    })
                    
            # 2. Load HODs
            hod_rows = await db.fetch("SELECT department_name, hod_name FROM master_departments;")
            if hod_rows:
                self.hods = {}
                for r in hod_rows:
                    self.hods[r["hod_name"].lower()] = r["department_name"]
                    
            # 3. Load Projects
            proj_rows = await db.fetch("SELECT project_code, project_name, client_name FROM master_projects;")
            if proj_rows:
                self.projects = []
                for r in proj_rows:
                    self.projects.append({
                        "code": r["project_code"],
                        "name": r["project_name"],
                        "client": r["client_name"] or ""
                    })
            logger.info(f"Successfully loaded master lists from database: {len(self.employees)} employees, {len(self.hods)} HODs, {len(self.projects)} projects.")
            return True
        except Exception as e:
            logger.error(f"Error loading master tables from remote database: {e}. Keeping Excel cached data.")
            return False

    def find_employee(self, query):
        """
        Find an employee by ID or by name (case-insensitive substring).
        """
        query_norm = self.normalize_text(query)
        if not query_norm:
            return None
        
        # Try direct ID match
        for emp in self.employees:
            if emp["id"].lower() == query_norm:
                return emp
                
        # Try substring match on name
        for emp in self.employees:
            if query_norm in emp["name"].lower():
                return emp
        return None

    def find_hod_dept(self, query):
        """
        Find HOD by name and return their managed department.
        """
        query_norm = self.normalize_text(query)
        if not query_norm:
            return None
        
        # Try direct match
        if query_norm in self.hods:
            return self.hods[query_norm]
            
        # Try substring match
        for hod_name, dept in self.hods.items():
            if query_norm in hod_name:
                return dept
        return None

    def search_projects(self, query, limit=5):
        """
        Fuzzy search projects by code or name.
        """
        query_norm = self.normalize_text(query)
        if not query_norm:
            return self.projects[:limit]
            
        matches = []
        for proj in self.projects:
            # Check code or name contains query
            if query_norm in proj["code"].lower() or query_norm in proj["name"].lower():
                matches.append(proj)
                
        return matches[:limit]

    def get_project_by_code(self, code):
        code_norm = code.strip().lower()
        for proj in self.projects:
            if proj["code"].lower() == code_norm:
                return proj
        return None

excel_loader = ExcelLoader()
if __name__ == "__main__":
    print(f"Loaded {len(excel_loader.employees)} employees.")
    print(f"Loaded {len(excel_loader.hods)} HODs.")
    print(f"Loaded {len(excel_loader.projects)} projects.")
