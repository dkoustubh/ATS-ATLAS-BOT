import logging
import json
import io
from typing import Optional, TypedDict
from openpyxl import load_workbook
from pdfplumber import open as open_pdf
from pptx import Presentation
from rag.ollama import select_models, get_ollama_base_url

logger = logging.getLogger(__name__)

class DocumentMetadata(TypedDict):
    file_info: dict
    structural_metadata: dict
    ai_metadata: dict

async def extract_document_metadata(file_bytes: bytes, filename: str, uploader_info: dict, comments: str) -> dict:
    """
    Compiles comprehensive structural and AI-enriched metadata for a document.
    """
    ext = filename.split(".")[-1].lower() if "." in filename else ""
    
    # 1. Basic File Structure
    file_info = {
        "filename": filename,
        "extension": ext,
        "size_bytes": len(file_bytes),
        "uploader": uploader_info.get("employee_name"),
        "department": uploader_info.get("department_name"),
        "uploader_comments": comments
    }
    
    # 2. Structural Metadata (Type Specific)
    structural = {}
    try:
        if ext == "pdf":
            with open_pdf(io.BytesIO(file_bytes)) as pdf:
                structural["page_count"] = len(pdf.pages)
        elif ext in ("xlsx", "xls"):
            wb = load_workbook(io.BytesIO(file_bytes), data_only=True)
            structural["sheet_names"] = wb.sheetnames
            structural["total_sheets"] = len(wb.sheetnames)
            # Sample row counts for each sheet
            structural["sheet_details"] = {s: len(wb[s].rows) for s in wb.sheetnames}
        elif ext in ("pptx", "ppt"):
            prs = Presentation(io.BytesIO(file_bytes))
            structural["slide_count"] = len(prs.slides)
        elif ext in ("png", "jpg", "jpeg", "webp", "bmp", "svg"):
            structural["type"] = "image"
    except Exception as e:
        logger.warning(f"Error extracting structural metadata: {e}")
        structural["error"] = str(e)

    # 3. AI-Enriched Metadata
    # We need the parsed text to feed into the LLM for entity extraction
    # For this, we'll assume the caller provides the parsed text or we call the parser here.
    # To avoid circular imports, we'll use a simple prompt if text is passed or 
    # we'll expect the parsed_text to be passed as an argument.
    # Since the function signature in the plan was (file_bytes, filename, uploader_info, comments),
    # we will need to import the parser inside the function or change the signature.
    # Let's import the parser locally.
    
    from rag.parser import parse_document
    parsed = await parse_document(file_bytes, filename)
    parsed_text = parsed.get("raw_text", "") if isinstance(parsed, dict) else str(parsed)
    
    ai_metadata = await _analyze_text_for_metadata(parsed_text, filename)
    
    return {
        "file_info": file_info,
        "structural_metadata": structural,
        "ai_metadata": ai_metadata
    }

async def _analyze_text_for_metadata(text: str, filename: str) -> dict:
    """
    Prompts Ollama to extract key entities and classify the document.
    """
    base_url = await get_ollama_base_url()
    chat_model, _, _, _ = await select_models()
    
    system_prompt = (
        "You are a Metadata Extraction Agent. Your goal is to analyze document text "
        "and extract structured information into JSON.\n\n"
        "EXTRACT THE FOLLOWING:\n"
        "1. Key Entities: Clients, Vendors, Project Codes, Total Values, Key Dates.\n"
        "2. Classification: Proposal, Technical Specification, Minutes of Meeting, Invoice, Report, etc.\n"
        "3. RAG Keywords: 5-10 primary lookup tags that would help find this document.\n"
        "4. Brief Summary: A one-sentence essence of the document.\n\n"
        "OUTPUT FORMAT:\n"
        "Respond ONLY with a valid JSON object. No markdown, no conversational text.\n"
        "{\n"
        "  \"entities\": { \"clients\": [], \"vendors\": [], \"project_codes\": [], \"values\": [], \"dates\": [] },\n"
        "  \"classification\": \"...\",\n"
        "  \"rag_keywords\": [],\n"
        "  \"summary\": \"...\"\n"
        "}"
    )
    
    user_prompt = f"Document Name: {filename}\n\nContent:\n{text[:15000]}"
    
    try:
        import httpx
        async with httpx.AsyncClient(timeout=30.0) as client:
            url = f"{base_url}/api/generate"
            payload = {
                "model": chat_model,
                "prompt": f"{system_prompt}\n\n{user_prompt}",
                "stream": False,
                "format": "json",
                "options": {
                    "temperature": 0.0
                }
            }
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                return json.loads(r.json().get("response", "").strip())
            else:
                logger.error(f"Metadata AI error: {r.status_code} - {r.text}")
    except Exception as e:
        logger.error(f"Error in _analyze_text_for_metadata: {e}")
        
    return {
        "entities": {"clients": [], "vendors": [], "project_codes": [], "values": [], "dates": []},
        "classification": "Unknown",
        "rag_keywords": [],
        "summary": "AI metadata extraction failed."
    }
