"""
Atlas Tool Definitions — Python functions callable by Hermes Agent via execute_code.

Each function is standalone (creates own DB connection) so it can be called
from a Hermes execute_code subprocess or directly.
"""
import logging
from datetime import datetime

from db.connection import db
from rag.search import search_similar_documents, get_project_dashboard, generate_rag_answer
from bot.data_pipeline import get_structured_data, query_structured_data

logger = logging.getLogger(__name__)

TOOL_DESCRIPTIONS = """
AVAILABLE ATLAS TOOL FUNCTIONS (import via `from bot.atlas_tools_def import ...`):
(Note: all async functions need `await` when called)



1. atlas_search_docs(query: str, limit: int = 5) -> list
   Search uploaded documents by semantic similarity. Returns list of {filename, project, summary, score}.

2. atlas_project_dashboard(project_code: str) -> dict
   Get full dashboard for a project: uploads, status updates, AI summary, metrics.

3. atlas_list_projects(dept: str = None) -> list
   List all projects. Optionally filter by department name.

4. atlas_project_status(project_code: str) -> dict
   Get latest status update for a project (progress %, comments, date).

5. atlas_department_summary(dept: str) -> str
   Generate a text summary of all projects and activity in a department.

6. atlas_employee_activity(employee_name: str = None, dept: str = None) -> list
   List recent uploads/activity by employee or department.

7. atlas_rag_answer(question: str) -> str
   Ask a question about uploaded documents using RAG.

8. atlas_db_query(sql: str, params: list = None) -> list
   Run a raw SQL SELECT query against the database. Returns list of dicts.
   WARNING: Only SELECT queries allowed.

9. atlas_get_dept_projects(dept: str) -> list
   Get all projects for a specific department with latest status.

10. atlas_system_stats() -> dict
    Get system statistics: total uploads, projects, employees, users.

11. atlas_query_structured(sql_filter: str = None) -> list
    Query structured JSONB in database. Example: json_data->>'vendor' = 'SKF'

12. atlas_get_project_structured(project_code, project_name="") -> list
    Get structured JSON files from /Data/<project>/ folder.

Each function connects to the database independently. 
Use them with proper error handling (try/except).
"""


async def atlas_search_docs(query: str, limit: int = 5) -> list:
    try:
        results = await search_similar_documents(query, limit=limit)
        return results
    except Exception as e:
        return [{"error": str(e)}]


async def atlas_project_dashboard(project_code: str) -> dict:
    try:
        return await get_project_dashboard(project_code)
    except Exception as e:
        return {"error": str(e)}


async def atlas_list_projects(dept: str = None) -> list:
    try:
        if dept:
            rows = await db.fetch(
                "SELECT DISTINCT project_code, project_name FROM uploads WHERE department_name = $1 ORDER BY project_code",
                dept
            )
        else:
            rows = await db.fetch(
                "SELECT DISTINCT project_code, project_name FROM uploads ORDER BY project_code"
            )
        return [dict(r) for r in rows]
    except Exception as e:
        return [{"error": str(e)}]


async def atlas_project_status(project_code: str) -> dict:
    try:
        row = await db.fetchrow(
            "SELECT project_code, project_name, progress, comments, created_at "
            "FROM project_status_updates WHERE project_code = $1 ORDER BY created_at DESC LIMIT 1",
            project_code
        )
        return dict(row) if row else {"error": f"No status found for {project_code}"}
    except Exception as e:
        return {"error": str(e)}


async def atlas_department_summary(dept: str) -> str:
    try:
        projects = await db.fetch(
            "SELECT DISTINCT project_code, project_name FROM uploads WHERE department_name = $1",
            dept
        )
        if not projects:
            return f"No projects found for department: {dept}"
        lines = [f"Department: {dept}", f"Projects: {len(projects)}", ""]
        for p in projects:
            status = await db.fetchrow(
                "SELECT progress, comments FROM project_status_updates "
                "WHERE project_code = $1 ORDER BY created_at DESC LIMIT 1",
                p["project_code"]
            )
            prog = status["progress"] if status else "N/A"
            lines.append(f"  • {p['project_code']} - {p['project_name']} (Progress: {prog})")
        upload_count = await db.fetchval(
            "SELECT COUNT(*) FROM uploads WHERE department_name = $1", dept
        )
        lines.append(f"\nTotal Uploads: {upload_count}")
        return "\n".join(lines)
    except Exception as e:
        return f"Error: {str(e)}"


async def atlas_employee_activity(employee_name: str = None, dept: str = None) -> list:
    try:
        conditions = []
        params = []
        idx = 1
        if employee_name:
            conditions.append(f"employee_name ILIKE ${idx}")
            params.append(f"%{employee_name}%")
            idx += 1
        if dept:
            conditions.append(f"department_name = ${idx}")
            params.append(dept)
            idx += 1
        where = " AND ".join(conditions) if conditions else "TRUE"
        rows = await db.fetch(
            f"SELECT employee_name, project_code, project_name, file_name, "
            f"ai_summary, comments, created_at FROM uploads "
            f"WHERE {where} ORDER BY created_at DESC LIMIT 20",
            *params
        )
        return [dict(r) for r in rows]
    except Exception as e:
        return [{"error": str(e)}]


async def atlas_rag_answer(question: str) -> str:
    try:
        return await generate_rag_answer(question)
    except Exception as e:
        return f"Error: {str(e)}"


async def atlas_db_query(sql: str, params: list = None) -> list:
    try:
        sql_upper = sql.strip().upper()
        if not sql_upper.startswith("SELECT"):
            return [{"error": "Only SELECT queries are allowed"}]
        if params:
            rows = await db.fetch(sql, *params)
        else:
            rows = await db.fetch(sql)
        return [dict(r) for r in rows]
    except Exception as e:
        return [{"error": str(e)}]


async def atlas_get_dept_projects(dept: str) -> list:
    try:
        rows = await db.fetch(
            "SELECT DISTINCT u.project_code, u.project_name, "
            "(SELECT progress FROM project_status_updates ps WHERE ps.project_code = u.project_code ORDER BY created_at DESC LIMIT 1) as progress "
            "FROM uploads u WHERE u.department_name = $1 ORDER BY u.project_code",
            dept
        )
        return [dict(r) for r in rows]
    except Exception as e:
        return [{"error": str(e)}]


async def atlas_system_stats() -> dict:
    try:
        uploads = await db.fetchval("SELECT COUNT(*) FROM uploads")
        projects = await db.fetchval("SELECT COUNT(DISTINCT project_code) FROM uploads")
        employees = await db.fetchval("SELECT COUNT(DISTINCT employee_name) FROM uploads")
        users = await db.fetchval("SELECT COUNT(*) FROM users")
        return {
            "total_uploads": uploads,
            "total_projects": projects,
            "total_employees": employees,
            "total_users": users,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        return {"error": str(e)}


async def atlas_query_structured(sql_filter: str = None) -> list:
    """Query structured JSON data stored in JSONB. sql_filter is optional SQL WHERE clause.
    Example: json_data->>'vendor' = 'SKF'
    Returns list of {id, project_code, project_name, file_name, json_data}."""
    try:
        return await query_structured_data(sql_filter)
    except Exception as e:
        return [{"error": str(e)}]


async def atlas_get_project_structured(project_code: str, project_name: str = "") -> list:
    """Get all structured JSON files for a project from the /Data folder.
    Returns list of extracted JSON objects."""
    try:
        return await get_structured_data(project_code, project_name or "")
    except Exception as e:
        return [{"error": str(e)}]
