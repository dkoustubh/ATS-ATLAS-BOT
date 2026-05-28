"""
Atlas Data Pipeline — Document → Structured Knowledge Pipeline.

Orchestrates: Upload → Parse (text + tables) → Extract Structured JSON
→ Store on NAS + Database JSONB → Generate Embeddings

NAS structure:
  /ATS ATLAS BOT/Data/<ProjCode_ProjName>/<filename>_structured.json
  /ATS ATLAS BOT/Data/<ProjCode_ProjName>/<filename>_raw.txt
"""
import json
import logging

logger = logging.getLogger(__name__)


async def run_structured_pipeline(
    file_bytes: bytes,
    filename: str,
    project_code: str,
    project_name: str,
    comments: str = "",
) -> dict:
    """
    Full structured pipeline:
    1. Parse document → text + tables
    2. Extract structured JSON via Qwen
    3. Save to NAS /ATS ATLAS BOT/Data/<project>/ folder
    4. Save raw text to NAS
    5. Return {raw_text, json_data, tables, nas_paths}

    Returns:
        dict with keys: raw_text, json_data, tables, nas_paths
    """
    from rag.parser import parse_document
    from bot.structured_json_extractor import extract_structured_json
    from rag.nas_client import upload_structured_data_to_nas

    # 1. Parse
    parse_result = await parse_document(file_bytes, filename)
    raw_text = parse_result.get("raw_text", "")
    tables = parse_result.get("tables", [])

    if not raw_text.strip():
        raw_text = f"[User comment: {comments}]" if comments else "[No text extracted]"

    # 2. Extract structured JSON
    json_data = await extract_structured_json(raw_text, filename, tables)

    # 3. Save to NAS /ATS ATLAS BOT/Data/<project>/
    nas_paths = {}
    try:
        nas_paths = await upload_structured_data_to_nas(
            raw_text=raw_text,
            structured_json=json_data,
            filename=filename,
            project_code=project_code,
            project_name=project_name,
        )
        logger.info(f"Structured data saved to NAS: {nas_paths.get('data_folder')}")
    except Exception as e:
        logger.warning(f"Could not save structured data to NAS: {e}")

    return {
        "raw_text": raw_text,
        "json_data": json_data,
        "tables": tables,
        "nas_paths": nas_paths,
    }


async def get_structured_data(project_code: str, project_name: str = "", filename: str = None) -> list:
    """Retrieve structured JSON data for a project from the database JSONB column."""
    from db.connection import db
    def _parse_json(v):
        if isinstance(v, str):
            try: return json.loads(v)
            except: pass
        return v or {}

    try:
        if filename:
            rows = await db.fetch(
                "SELECT json_data FROM uploads "
                "WHERE project_code = $1 AND file_name = $2 "
                "AND json_data != '{}'::jsonb ORDER BY created_at DESC",
                project_code, filename
            )
        else:
            rows = await db.fetch(
                "SELECT json_data FROM uploads "
                "WHERE project_code = $1 AND json_data != '{}'::jsonb "
                "ORDER BY created_at DESC LIMIT 20",
                project_code
            )
        return [_parse_json(r["json_data"]) for r in rows if r["json_data"]]
    except Exception as e:
        logger.warning(f"Error querying structured data: {e}")
        return []


async def query_structured_data(sql_filter: str = None) -> list:
    """Query structured JSON from the database using JSONB."""
    def _parse(v):
        if isinstance(v, str):
            try: return json.loads(v)
            except: pass
        return v

    from db.connection import db
    if sql_filter:
        rows = await db.fetch(
            f"SELECT id, project_code, project_name, file_name, json_data "
            f"FROM uploads WHERE json_data != '{{}}'::jsonb "
            f"AND ({sql_filter}) ORDER BY created_at DESC LIMIT 50"
        )
    else:
        rows = await db.fetch(
            "SELECT id, project_code, project_name, file_name, json_data "
            "FROM uploads WHERE json_data != '{}'::jsonb "
            "ORDER BY created_at DESC LIMIT 50"
        )
    result = []
    for r in rows:
        d = dict(r)
        d["json_data"] = _parse(d["json_data"])
        result.append(d)
    return result
