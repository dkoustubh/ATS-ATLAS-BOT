import logging
from db.connection import db
from rag.parser import parse_document
from rag.ollama import generate_summary, get_embedding

logger = logging.getLogger(__name__)

async def index_uploaded_file(
    file_bytes: bytes,
    filename: str,
    employee_id: str,
    employee_name: str,
    department_name: str,
    project_code: str,
    project_name: str,
    file_path: str,
    file_type: str,
    comments: str = ""
) -> int:
    """
    Parses, summarizes, embed, and registers a file in the database uploads table.
    """
    # 1. Parse document text
    parsed_text = await parse_document(file_bytes, filename)
    
    # Clean text if it is extremely empty
    if not parsed_text.strip():
        parsed_text = f"Empty file or no text content found. User comment: {comments}"

    # 2. Generate AI Summary
    ai_summary = await generate_summary(parsed_text, filename, file_type)
    
    # 3. Create context for embedding
    # We combine the metadata and summary so that matches can be found for project, employee, dept, etc.
    embedding_context = (
        f"File: {filename}\n"
        f"Type: {file_type}\n"
        f"Project: {project_code} - {project_name}\n"
        f"Department: {department_name}\n"
        f"Employee: {employee_name}\n"
        f"Comments: {comments}\n"
        f"Summary: {ai_summary}"
    )
    
    # 4. Generate Embedding (768 dimensions)
    embedding = await get_embedding(embedding_context)
    
    # 5. Save to database
    query = """
        INSERT INTO uploads (
            employee_id, employee_name, department_name, 
            project_code, project_name, file_name, 
            file_path, file_type, comments, 
            ai_summary, embedding
        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
        RETURNING id;
    """
    
    try:
        upload_id = await db.fetchval(
            query,
            employee_id,
            employee_name,
            department_name,
            project_code,
            project_name,
            filename,
            file_path,
            file_type,
            comments,
            ai_summary,
            embedding
        )
        logger.info(f"File {filename} successfully indexed in database with ID: {upload_id}")
        return upload_id
    except Exception as e:
        logger.error(f"Error saving indexed file to database: {e}")
        raise e
