import io
import json
import logging
from bs4 import BeautifulSoup
import xml.etree.ElementTree as ET
from pdfplumber import open as open_pdf
from openpyxl import load_workbook
from pptx import Presentation
import fitz  # PyMuPDF
from rag.ollama import perform_ocr_on_image

logger = logging.getLogger(__name__)

def extract_tables_from_pdf(file_bytes: bytes) -> list:
    """Extract tables from PDF using pdfplumber, returns list of {headers, rows}."""
    tables = []
    try:
        with open_pdf(io.BytesIO(file_bytes)) as pdf:
            for i, page in enumerate(pdf.pages):
                page_tables = page.extract_tables()
                for ti, tab in enumerate(page_tables):
                    if not tab or len(tab) < 2:
                        continue
                    headers = [str(c).strip() if c else "" for c in tab[0]]
                    rows = []
                    for row in tab[1:]:
                        row_data = [str(c).strip() if c else "" for c in row]
                        if any(cell for cell in row_data):
                            rows.append(row_data)
                    if rows:
                        tables.append({
                            "page": i + 1,
                            "table_index": ti,
                            "headers": headers,
                            "rows": rows
                        })
    except Exception as e:
        logger.warning(f"Table extraction error: {e}")
    return tables

def extract_text_from_pdf(file_bytes: bytes) -> str:
    text = ""
    try:
        with open_pdf(io.BytesIO(file_bytes)) as pdf:
            for i, page in enumerate(pdf.pages):
                page_text = page.extract_text()
                if page_text:
                    text += f"--- Page {i+1} ---\n{page_text}\n"
    except Exception as e:
        logger.error(f"Error parsing PDF: {e}")
        return f"[PDF parsing error: {e}]"
    return text

def extract_text_from_xlsx(file_bytes: bytes) -> str:
    text = ""
    try:
        wb = load_workbook(io.BytesIO(file_bytes), data_only=True)
        for name in wb.sheetnames:
            sheet = wb[name]
            text += f"--- Sheet: {name} ---\n"
            for r in range(1, sheet.max_row + 1):
                row_vals = [sheet.cell(r, c).value for c in range(1, sheet.max_column + 1)]
                row_str = " | ".join([str(v) for v in row_vals if v is not None])
                if row_str.strip():
                    text += f"Row {r}: {row_str}\n"
    except Exception as e:
        logger.error(f"Error parsing Excel: {e}")
        return f"[Excel parsing error: {e}]"
    return text

def extract_text_from_pptx(file_bytes: bytes) -> str:
    text = ""
    try:
        prs = Presentation(io.BytesIO(file_bytes))
        for i, slide in enumerate(prs.slides):
            text += f"--- Slide {i+1} ---\n"
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text.strip():
                    text += f"{shape.text.strip()}\n"
    except Exception as e:
        logger.error(f"Error parsing PowerPoint: {e}")
        return f"[PowerPoint parsing error: {e}]"
    return text

def extract_text_from_txt(file_bytes: bytes) -> str:
    for encoding in ("utf-8", "latin-1", "utf-16"):
        try:
            return file_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return "[Text decoding failed]"

def extract_text_from_html(file_bytes: bytes) -> str:
    try:
        content = file_bytes.decode("utf-8", errors="ignore")
        soup = BeautifulSoup(content, "html.parser")
        # Extract title and all text
        text = f"Title: {soup.title.string if soup.title else 'No Title'}\n"
        text += soup.get_text(separator=" ", strip=True)
        return text
    except Exception as e:
        logger.error(f"Error parsing HTML: {e}")
        return f"[HTML parsing error: {e}]"

async def extract_text_from_svg(file_bytes: bytes) -> str:
    try:
        content = file_bytes.decode("utf-8", errors="ignore")
        # Try XML parsing first to get text elements
        root = ET.fromstring(content)
        texts = [node.text for node in root.iter() if node.text and node.text.strip()]
        if texts:
            return " ".join(texts)
        
        # Fallback: treat as image for vision OCR
        logger.info("SVG has no text elements, routing to vision OCR")
        return await perform_ocr_on_image(file_bytes, "svg_file")
    except Exception as e:
        logger.error(f"Error parsing SVG: {e}")
        return f"[SVG parsing error: {e}]"

async def parse_document(file_bytes: bytes, filename: str) -> dict:
    """
    Parses a document and returns both raw text and structured data (tables, etc.).

    Returns:
        dict with keys:
            "raw_text" (str): full extracted text
            "tables" (list): structured table data [{headers, rows}]
            "document_type" (str): detected type (pdf, xlsx, etc.)
    """
    ext = filename.split(".")[-1].lower() if "." in filename else ""
    result = {"raw_text": "", "tables": [], "document_type": ext}
    
    if ext == "pdf":
        logger.info(f"Parsing PDF document: {filename}")
        result["raw_text"] = extract_text_from_pdf(file_bytes)
        result["tables"] = extract_tables_from_pdf(file_bytes)
    elif ext in ("xlsx", "xls"):
        logger.info(f"Parsing Excel sheet: {filename}")
        result["raw_text"] = extract_text_from_xlsx(file_bytes)
    elif ext in ("pptx", "ppt"):
        logger.info(f"Parsing PowerPoint slides: {filename}")
        result["raw_text"] = extract_text_from_pptx(file_bytes)
    elif ext in ("png", "jpg", "jpeg", "webp", "bmp", "svg"):
        logger.info(f"Routing image/SVG to Ollama vision: {filename}")
        if ext == "svg":
            result["raw_text"] = await extract_text_from_svg(file_bytes)
        else:
            result["raw_text"] = await perform_ocr_on_image(file_bytes, filename)
    elif ext in ("txt", "csv", "md", "json", "xml", "html"):
        logger.info(f"Parsing text document: {filename}")
        if ext == "html":
            result["raw_text"] = extract_text_from_html(file_bytes)
        else:
            result["raw_text"] = extract_text_from_txt(file_bytes)
    else:
        logger.warning(f"Unsupported file extension: {ext}")
        result["raw_text"] = f"[Unsupported document type: .{ext}. Attempting raw text decoding...]\n" + extract_text_from_txt(file_bytes)
    
    return result
