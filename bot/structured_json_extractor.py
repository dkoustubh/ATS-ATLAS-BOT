"""
Structured JSON Extractor — uses Qwen (via Ollama) to convert raw document text
+ tables into structured JSON. The JSON follows a schema based on document type
(RFQ, Proposal, Spec, Invoice, Report, MoM, etc.).
"""
import json
import logging

logger = logging.getLogger(__name__)

STRUCTURE_SYSTEM_PROMPT = """You are a Document Intelligence Engine. Your job is to extract structured information from documents and output clean JSON.

ANALYZE the document text below and extract ALL technical/business details into structured JSON.

RULES:
1. Identify the document type first (RFQ, Proposal, Specification, Invoice, Report, Minutes of Meeting, Purchase Order, Contract, etc.)
2. Extract all key entities: project names, vendors, clients, part numbers, quantities, materials, dates, values
3. For tables: convert each row into structured objects with named fields
4. Output ONLY valid JSON — no markdown, no explanation, no conversational text

OUTPUT SCHEMA:
{
  "document_type": "RFQ|Proposal|Spec|Invoice|Report|MoM|PO|Contract|Other",
  "title": "document title or filename",
  "project": {
    "name": "project name",
    "code": "project code if found",
    "client": "client name",
    "vendor": "vendor name"
  },
  "dates": {
    "document_date": "YYYY-MM-DD",
    "due_date": "YYYY-MM-DD if found",
    "valid_until": "YYYY-MM-DD if found"
  },
  "amounts": {
    "total_value": 0.0,
    "currency": "INR/USD/etc"
  },
  "items": [
    {
      "name": "item name/description",
      "quantity": 0,
      "unit": "pcs/kg/m/etc",
      "material": "material specification",
      "vendor": "preferred vendor",
      "part_no": "part number",
      "rate": 0.0,
      "notes": "any notes"
    }
  ],
  "key_entities": {
    "vendors": ["vendor1", "vendor2"],
    "clients": ["client1"],
    "part_numbers": ["PN-001"],
    "materials": ["SS304", "MS"],
    "certifications": ["ISO"]
  },
  "summary": "One-sentence summary of the document",
  "tables_summary": "Description of what the table data represents, if tables were found"
}"""


async def extract_structured_json(
    raw_text: str,
    filename: str,
    tables: list = None,
) -> dict:
    """
    Uses Qwen (via Ollama) to convert raw document text + tables into
    structured JSON.

    Args:
        raw_text: Full extracted text from document.
        filename: Original filename (for context).
        tables: List of extracted tables [{headers, rows}].

    Returns:
        dict: Structured JSON following the schema above.
    """
    # Build the prompt
    tables_text = ""
    if tables:
        for ti, tab in enumerate(tables):
            tables_text += f"\n[Table {ti+1} (Page {tab.get('page', '?')})]\n"
            tables_text += " | ".join(tab.get("headers", [])) + "\n"
            for row in tab.get("rows", []):
                tables_text += " | ".join(row) + "\n"

    user_prompt = (
        f"Document: {filename}\n\n"
        f"RAW TEXT:\n{raw_text[:12000]}\n\n"
        f"EXTRACTED TABLES:\n{tables_text if tables_text else 'No tables found in this document.'}\n\n"
        f"Output the structured JSON now:"
    )

    try:
        from rag.ollama import get_ollama_base_url
        import httpx

        base_url = await get_ollama_base_url()
        from rag.ollama import select_models
        _, chat_model, _, _ = await select_models()

        async with httpx.AsyncClient(timeout=120.0) as client:
            url = f"{base_url}/api/generate"
            payload = {
                "model": chat_model,
                "prompt": f"{STRUCTURE_SYSTEM_PROMPT}\n\n{user_prompt}",
                "stream": False,
                "format": "json",
                "options": {"temperature": 0.0, "num_predict": 4096}
            }
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                resp_text = r.json().get("response", "").strip()
                parsed = json.loads(resp_text)
                logger.info(f"Structured JSON extracted for {filename}")
                return parsed
            else:
                logger.error(f"Ollama extraction error: {r.status_code} - {r.text}")
    except json.JSONDecodeError as e:
        logger.warning(f"JSON parse error from Qwen response: {e}")
    except Exception as e:
        logger.error(f"Error in structured JSON extraction: {e}")

    # Fallback: basic structure
    return {
        "document_type": "Unknown",
        "title": filename,
        "project": {},
        "items": [],
        "key_entities": {},
        "summary": "AI structured extraction failed. Falling back to raw text search.",
        "raw_text_snippet": raw_text[:500]
    }
