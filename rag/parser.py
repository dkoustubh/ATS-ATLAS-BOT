import io
import logging
from pdfplumber import open as open_pdf
from openpyxl import load_workbook
from pptx import Presentation
from rag.ollama import perform_ocr_on_image

logger = logging.getLogger(__name__)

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

async def parse_document(file_bytes: bytes, filename: str) -> str:
    """
    Directs the document parser based on file extension.
    """
    ext = filename.split(".")[-1].lower() if "." in filename else ""
    
    if ext == "pdf":
        logger.info(f"Parsing PDF document: {filename}")
        return extract_text_from_pdf(file_bytes)
    elif ext in ("xlsx", "xls"):
        logger.info(f"Parsing Excel sheet: {filename}")
        return extract_text_from_xlsx(file_bytes)
    elif ext in ("pptx", "ppt"):
        logger.info(f"Parsing PowerPoint slides: {filename}")
        return extract_text_from_pptx(file_bytes)
    elif ext in ("png", "jpg", "jpeg", "webp", "bmp"):
        logger.info(f"Routing image to Ollama vision: {filename}")
        return await perform_ocr_on_image(file_bytes, filename)
    elif ext in ("txt", "csv", "md", "json", "xml", "html"):
        logger.info(f"Parsing text document: {filename}")
        return extract_text_from_txt(file_bytes)
    else:
        logger.warning(f"Unsupported file extension: {ext}")
        return f"[Unsupported document type: .{ext}. Attempting raw text decoding...]\n" + extract_text_from_txt(file_bytes)
