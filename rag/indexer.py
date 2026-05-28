import logging
import json
from db.connection import db
from rag.parser import parse_document
from rag.ollama import generate_summary, get_embedding
from bot.metadata_extractor import extract_document_metadata
from rag.nas_client import upload_metadata_sidecar
from bot.data_pipeline import run_structured_pipeline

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
    Parses, extracts structured JSON, summarizes, embeds, and registers a file.

    Pipeline:
      1. Parse document → raw_text + tables
      2. Extract structured JSON via Qwen → /Data folder + json_data
      3. Extract metadata + upload sidecar to NAS
      4. Generate AI summary
      5. Generate embedding
      6. Save to database (uploads table)
    """
    # 1. Run structured pipeline (parse + Qwen JSON extraction + /Data storage)
    pipeline_result = await run_structured_pipeline(
        file_bytes, filename, project_code, project_name, comments
    )
    raw_text = pipeline_result["raw_text"]
    json_data = pipeline_result["json_data"]
    tables = pipeline_result["tables"]

    if not raw_text.strip():
        raw_text = f"Empty file or no text content found. User comment: {comments}"

    # 2. Extract Advanced Metadata
    uploader_info = {
        "employee_name": employee_name,
        "department_name": department_name
    }
    metadata = await extract_document_metadata(file_bytes, filename, uploader_info, comments)

    # Upload metadata sidecar to NAS
    metadata_json = json.dumps(metadata, indent=2).encode("utf-8")
    await upload_metadata_sidecar(
        metadata_json, filename, department_name, employee_name, project_name, file_type
    )

    # 3. Generate AI Summary (using structured JSON + raw text for better results)
    summary_input = raw_text
    if json_data and json_data.get("summary"):
        summary_input = f"Summary: {json_data['summary']}\n\nDetails:\n{raw_text[:5000]}"
    ai_summary = await generate_summary(summary_input, filename, file_type)

    # 4. Create context for embedding
    embedding_context = (
        f"File: {filename}\n"
        f"Type: {file_type}\n"
        f"Project: {project_code} - {project_name}\n"
        f"Department: {department_name}\n"
        f"Employee: {employee_name}\n"
        f"Comments: {comments}\n"
        f"Summary: {ai_summary}\n"
        f"Structured: {json.dumps(json_data, default=str)[:2000]}"
    )

    # 5. Generate Embedding
    embedding = await get_embedding(embedding_context)

    # 6. Save to database
    query = """
        INSERT INTO uploads (
            employee_id, employee_name, department_name, 
            project_code, project_name, file_name, 
            file_path, file_type, comments, 
            ai_summary, embedding, metadata, raw_text, json_data
        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14)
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
            embedding,
            json.dumps(metadata),
            raw_text,
            json.dumps(json_data, default=str)
        )
        logger.info(
            f"File {filename} indexed (ID={upload_id}) with structured JSON "
            f"and {len(tables)} tables"
        )

        # 7. Also index into LlamaIndex PGVectorStore
        try:
            from ai.indexer import index_document
            await index_document(
                file_bytes=file_bytes,
                filename=filename,
                project_code=project_code,
                project_name=project_name,
                department=department_name,
                employee=employee_name,
                file_type=file_type,
                structured_json=json_data,
                raw_text=raw_text,
                comments=comments,
                upload_id=upload_id,
            )
        except Exception as li_err:
            logger.warning(f"LlamaIndex indexing skipped: {li_err}")

        return upload_id
    except Exception as e:
        logger.error(f"Error saving indexed file to database: {e}")
        raise e
