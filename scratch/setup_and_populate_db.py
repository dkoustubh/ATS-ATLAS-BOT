import asyncio
import openpyxl
import asyncpg
import re
import os

# DB URLs
ADMIN_DB_URL = "postgresql://admin:Ats%40123*@192.168.11.165:5432/postgres"
ATLAS_DB_URL = "postgresql://admin:Ats%40123*@192.168.11.165:5432/atlas_rfq"
SCHEMA_PATH = "/Users/admin/Desktop/ATS ATLAS BOT/db/schema.sql"
EXCEL_PATH = "/Users/admin/Desktop/ATS ATLAS BOT/EmpoyeeDetails.xlsx"

async def setup_and_populate():
    print("Connecting to postgres database to check/create atlas_rfq...")
    
    # 1. Create database if it doesn't exist
    conn = await asyncpg.connect(ADMIN_DB_URL)
    try:
        databases = await conn.fetch("SELECT datname FROM pg_database;")
        db_names = [db['datname'] for db in databases]
        if 'atlas_rfq' not in db_names:
            print("Creating database 'atlas_rfq'...")
            # We cannot run CREATE DATABASE in a transaction block
            await conn.execute("CREATE DATABASE atlas_rfq;")
            print("Database 'atlas_rfq' created successfully.")
        else:
            print("Database 'atlas_rfq' already exists.")
    finally:
        await conn.close()

    # 2. Connect to atlas_rfq and apply schema
    print("\nConnecting to atlas_rfq database...")
    conn = await asyncpg.connect(ATLAS_DB_URL)
    
    try:
        print("Enabling pgvector extension...")
        await conn.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        print("pgvector extension enabled.")

        print(f"Reading schema from {SCHEMA_PATH}...")
        with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
            schema_sql = f.read()

        print("Applying schema...")
        await conn.execute(schema_sql)
        print("Schema applied successfully.")

        # 3. Populate master data from Excel
        print(f"\nReading Excel file from {EXCEL_PATH}...")
        wb = openpyxl.load_workbook(EXCEL_PATH, data_only=True)
        
        def normalize(text):
            if text is None:
                return ""
            return re.sub(r'\s+', ' ', str(text)).strip()

        # Parse Employees
        employees = []
        if "Master Employee" in wb.sheetnames:
            sheet = wb["Master Employee"]
            for r in range(2, sheet.max_row + 1):
                emp_id = normalize(sheet.cell(r, 1).value)
                emp_name = normalize(sheet.cell(r, 2).value)
                dept_name = normalize(sheet.cell(r, 3).value)
                if emp_id and emp_name:
                    employees.append((emp_id, emp_name, dept_name))
            print(f"Loaded {len(employees)} employees from Excel.")
        else:
            print("WARNING: 'Master Employee' sheet not found in Excel!")

        # Parse HODs & Departments
        hods = []
        if "Master Department" in wb.sheetnames:
            sheet = wb["Master Department"]
            for r in range(2, sheet.max_row + 1):
                dept_name = normalize(sheet.cell(r, 1).value)
                hod_name = normalize(sheet.cell(r, 2).value)
                if dept_name and hod_name:
                    # Find matching employee ID for this HOD
                    hod_emp_id = None
                    hod_name_lower = hod_name.lower()
                    for emp_id, emp_name, _ in employees:
                        if emp_name.lower() == hod_name_lower:
                            hod_emp_id = emp_id
                            break
                    hods.append((dept_name, hod_name, hod_emp_id))
            print(f"Loaded {len(hods)} departments/HODs from Excel.")
        else:
            print("WARNING: 'Master Department' sheet not found in Excel!")

        # Parse Projects
        projects = []
        if "Master Project" in wb.sheetnames:
            sheet = wb["Master Project"]
            for r in range(2, sheet.max_row + 1):
                code = normalize(sheet.cell(r, 1).value)
                name = normalize(sheet.cell(r, 2).value)
                client = normalize(sheet.cell(r, 3).value)
                if code and name:
                    projects.append((code, name, client))
            print(f"Loaded {len(projects)} projects from Excel.")
        else:
            print("WARNING: 'Master Project' sheet not found in Excel!")

        # Clear and insert records
        print("\nClearing existing master tables...")
        await conn.execute("TRUNCATE TABLE master_employees, master_departments, master_projects CASCADE;")

        if employees:
            print("Inserting master employees...")
            await conn.executemany("""
                INSERT INTO master_employees (employee_id, employee_name, department_name)
                VALUES ($1, $2, $3)
                ON CONFLICT (employee_id) DO NOTHING;
            """, employees)

        if hods:
            print("Inserting master departments/HODs...")
            await conn.executemany("""
                INSERT INTO master_departments (department_name, hod_name, hod_employee_id)
                VALUES ($1, $2, $3)
                ON CONFLICT (department_name) DO NOTHING;
            """, hods)

        if projects:
            print("Inserting master projects...")
            await conn.executemany("""
                INSERT INTO master_projects (project_code, project_name, client_name)
                VALUES ($1, $2, $3)
                ON CONFLICT (project_code) DO NOTHING;
            """, projects)

        # Verification queries
        emp_count = await conn.fetchval("SELECT count(*) FROM master_employees;")
        dept_count = await conn.fetchval("SELECT count(*) FROM master_departments;")
        proj_count = await conn.fetchval("SELECT count(*) FROM master_projects;")

        print(f"\nDatabase setup and population verified:")
        print(f"  master_employees: {emp_count}")
        print(f"  master_departments: {dept_count}")
        print(f"  master_projects: {proj_count}")

    except Exception as e:
        print(f"Error during setup and population: {e}")
        import traceback
        traceback.print_exc()
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(setup_and_populate())
