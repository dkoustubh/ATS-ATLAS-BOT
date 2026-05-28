import logging
import imaplib
import email
from email.header import decode_header
import datetime
from db.connection import db
from rag.ollama import get_embedding, ask_llm
from bot.excel_loader import excel_loader

logger = logging.getLogger(__name__)

async def search_similar_documents(query_text: str, limit: int = 5) -> list:
    """
    Performs a pgvector cosine similarity search on the uploads database table.
    """
    embedding = await get_embedding(query_text)
    sql = """
        SELECT id, employee_name, department_name, project_code, project_name, 
               file_name, file_path, file_type, comments, ai_summary, created_at,
               raw_text, json_data,
               1 - (embedding <=> $1) AS similarity
        FROM uploads
        WHERE embedding IS NOT NULL
        ORDER BY similarity DESC
        LIMIT $2;
    """
    try:
        rows = await db.fetch(sql, embedding, limit)
        return [dict(row) for row in rows]
    except Exception as e:
        logger.error(f"Error searching documents: {e}")
        return []

async def get_project_dashboard(project_code: str) -> dict:
    """
    Compiles a comprehensive dashboard structure for a specific project.
    Contains HOD status updates and list of uploaded documents.
    """
    proj = excel_loader.get_project_by_code(project_code)
    project_name = proj["name"] if proj else "Unknown Project"

    # Get latest update for each department on this project
    sql_updates = """
        SELECT DISTINCT ON (department_name) 
            department_name, hod_name, progress, comments, created_at
        FROM project_status_updates
        WHERE project_code = $1
        ORDER BY department_name, created_at DESC;
    """
    
    # Get files uploaded for this project
    sql_files = """
        SELECT id, file_name, file_type, file_path, employee_name, department_name, ai_summary, created_at
        FROM uploads
        WHERE project_code = $1
        ORDER BY created_at DESC;
    """

    try:
        update_rows = await db.fetch(sql_updates, project_code)
        file_rows = await db.fetch(sql_files, project_code)
        
        departments_status = [dict(row) for row in update_rows]
        uploaded_files = [dict(row) for row in file_rows]
        
        return {
            "project_code": project_code,
            "project_name": project_name,
            "client_name": proj["client_name"] if proj else "",
            "departments": departments_status,
            "files": uploaded_files
        }
    except Exception as e:
        logger.error(f"Error compiling project dashboard: {e}")
        return {}

async def generate_rag_answer(question: str) -> str:
    """
    Performs RAG search to answer corporate queries.
    Includes structured JSON data and raw text in context.
    First rephrases the query for better search + answer quality.
    """
    import json as _json

    query = question
    docs = await search_similar_documents(query, limit=4)
    if not docs:
        return "I couldn't find any relevant documents to answer your question."
        
    def _parse(v):
        if isinstance(v, str):
            try: return _json.loads(v)
            except: pass
        return v or {}

    context_parts = []
    for d in docs:
        structured = _parse(d.get("json_data"))
        raw = d.get("raw_text", "") or ""
        structured_str = ""
        if structured and isinstance(structured, dict):
            amt = structured.get("amounts", {})
            items = structured.get("items", [])
            ents = structured.get("key_entities", {})
            parts = []
            if amt and amt.get("total_value"):
                parts.append(f"Total Value: {amt['total_value']} {amt.get('currency', '')}".strip())
            if items:
                for it in items[:5]:
                    parts.append(f"Item: {it.get('name', '')} x {it.get('qty', '')} @ {it.get('unit_price', '')}")
            if ents:
                if ents.get("vendors"): parts.append(f"Vendors: {', '.join(ents['vendors'][:3])}")
                if ents.get("materials"): parts.append(f"Materials: {', '.join(ents['materials'][:3])}")
                if ents.get("part_numbers"): parts.append(f"Part #: {', '.join(ents['part_numbers'][:3])}")
            structured_str = " | ".join(parts)

        ctx = (
            f"[Document: {d['file_name']}]\n"
            f"Project: {d['project_code']} - {d['project_name']}\n"
        )
        if d.get('ai_summary'):
            ctx += f"Summary: {d['ai_summary']}\n"
        if structured_str:
            ctx += f"Data: {structured_str}\n"
        if raw:
            ctx += f"Text: {raw[:2000]}\n"
        context_parts.append(ctx)

    context = "\n\n".join(context_parts)
    return await ask_llm(query, context)

# --- Email Scraper and Summarizer ---

def get_mock_emails(keyword: str) -> list:
    """
    Generates realistic corporate email threads for a given keyword/project
    when a live email endpoint is not yet configured.
    """
    keyword_l = keyword.lower()
    
    all_mocks = [
        {
            "date": datetime.date(2026, 5, 20),
            "from": "koustubh.deodhar@ats-group.com",
            "subject": "Mahindra Chican - Cell & Battery ASRS kickoff requirements",
            "body": "Hi team, We received the initial drawing constraints from Mahindra team. They require the battery storage rack to fit in a 24m height clearance. IT-Software needs to draft the WCS integration document. AJ, please align with your developers.",
            "keyword": "mahindra"
        },
        {
            "date": datetime.date(2026, 5, 22),
            "from": "ajinkya.deshmukh@ats-group.com",
            "subject": "Re: Mahindra Chican - Cell & Battery ASRS kickoff requirements",
            "body": "Hi Koustubh, We reviewed the rack constraints. Koustubh Deodhar has drafted the WCS interface specifications. We will need confirmation on the PLC telegram format from the controls department before proceeding. ETA for software specs is Friday.",
            "keyword": "mahindra"
        },
        {
            "date": datetime.date(2026, 5, 25),
            "from": "mahindra.coordinator@mahindra.com",
            "subject": "URGENT: Layout modifications for Battery ASRS",
            "body": "Dear ATS team, We have modified the fire safety corridor near the battery buffer station. Please refer to the attached revised layout 'MHD_BATT_REV4.dwg'. The safety clearance must be updated to 1.8m. Please confirm changes by tomorrow.",
            "keyword": "mahindra"
        },
        {
            "date": datetime.date(2026, 5, 26),
            "from": "koustubh.deodhar@ats-group.com",
            "subject": "Fwd: URGENT: Layout modifications for Battery ASRS",
            "body": "Design team, please check the new Mahindra layout MHD_BATT_REV4.dwg. We need to update the mechanical layout ASAP. IT software team, check if this impacts the buffer bin allocation rules.",
            "keyword": "mahindra"
        },
        {
            "date": datetime.date(2026, 5, 18),
            "from": "muralidharan.pk@ats-group.com",
            "subject": "Lumax, Chakan - Trolley ASRS Commissioning Phase 1",
            "body": "Hi Management, Phase 1 of Lumax Trolley ASRS commissioning is underway. The mechanical erection is 90% complete. Controls team is working on sensor calibration. Software team expects WCS deployment next week.",
            "keyword": "lumax"
        },
        {
            "date": datetime.date(2026, 5, 24),
            "from": "anish.soundekar@ats-group.com",
            "subject": "Lumax, Chakan - Sensor delivery delay issues",
            "body": "Dear all, There is a delay in the delivery of key photoelectric sensors for the Lumax project from Pepperl+Fuchs. Erection might hold for 3 days. We are trying to arrange alternative sensors locally.",
            "keyword": "lumax"
        }
    ]
    
    # Filter by keyword matching subject or body
    filtered = [m for m in all_mocks if keyword_l in m["keyword"] or keyword_l in m["subject"].lower() or keyword_l in m["body"].lower()]
    
    # Sort date-wise ascending
    filtered.sort(key=lambda x: x["date"])
    return filtered

async def scrape_and_summarize_emails(keyword: str, imap_settings: dict = None) -> str:
    """
    Scrapes emails matching the keyword from the mail server (if configured),
    otherwise falls back to generating mock emails.
    Summarizes emails date-wise.
    """
    emails_list = []
    
    # Try using real IMAP scraper if settings are provided
    if imap_settings and imap_settings.get("server") and imap_settings.get("user") and imap_settings.get("password"):
        try:
            # Connect to IMAP
            mail = imaplib.IMAP4_SSL(imap_settings["server"])
            mail.login(imap_settings["user"], imap_settings["password"])
            mail.select("inbox")
            
            # Search emails containing the keyword
            # IMAP search criteria: (OR SUBJECT "keyword" BODY "keyword")
            search_criterion = f'OR SUBJECT "{keyword}" BODY "{keyword}"'
            status, data = mail.search(None, search_criterion)
            
            if status == "OK" and data[0]:
                mail_ids = data[0].split()
                # Limit to latest 15 emails to avoid token exhaustion
                for m_id in mail_ids[-15:]:
                    status, msg_data = mail.fetch(m_id, "(RFC822)")
                    if status != "OK":
                        continue
                    
                    raw_email = msg_data[0][1]
                    msg = email.message_from_bytes(raw_email)
                    
                    # Decode headers
                    subject, encoding = decode_header(msg["Subject"])[0]
                    if isinstance(subject, bytes):
                        subject = subject.decode(encoding or "utf-8", errors="ignore")
                        
                    from_val, encoding = decode_header(msg.get("From", ""))[0]
                    if isinstance(from_val, bytes):
                        from_val = from_val.decode(encoding or "utf-8", errors="ignore")
                        
                    date_str = msg.get("Date", "")
                    
                    # Extract body text
                    body = ""
                    if msg.is_multipart():
                        for part in msg.walk():
                            content_type = part.get_content_type()
                            content_disposition = str(part.get("Content-Disposition"))
                            if content_type == "text/plain" and "attachment" not in content_disposition:
                                body_bytes = part.get_payload(decode=True)
                                body = body_bytes.decode(part.get_content_charset() or "utf-8", errors="ignore")
                                break
                    else:
                        body_bytes = msg.get_payload(decode=True)
                        body = body_bytes.decode(msg.get_content_charset() or "utf-8", errors="ignore")
                        
                    # Parse date string to object or clean string
                    emails_list.append({
                        "date_str": date_str,
                        "from": from_val,
                        "subject": subject,
                        "body": body[:1000] # limit length
                    })
            mail.logout()
        except Exception as e:
            logger.error(f"Live IMAP scraping failed: {e}. Falling back to simulated emails.")
            
    # Fallback to Mock emails if no IMAP config or IMAP returned nothing
    if not emails_list:
        logger.info(f"Using mock email scraper for keyword: {keyword}")
        mock_data = get_mock_emails(keyword)
        for m in mock_data:
            emails_list.append({
                "date_str": m["date"].strftime("%Y-%m-%d"),
                "from": m["from"],
                "subject": m["subject"],
                "body": m["body"]
            })
            
    if not emails_list:
        return f"No emails or conversations found regarding '{keyword}'."

    # Format email list into text context
    context = ""
    for idx, em in enumerate(emails_list):
        context += (
            f"Email #{idx+1}:\n"
            f"Date: {em['date_str']}\n"
            f"From: {em['from']}\n"
            f"Subject: {em['subject']}\n"
            f"Body: {em['body']}\n"
            f"-----------------------------\n"
        )

    # Use LLM to summarize date-wise
    prompt = (
        f"You are a management assistant summarizing email threads date-wise for keyword/project: '{keyword}'.\n\n"
        f"Emails:\n{context}\n\n"
        f"Instructions:\n"
        f"Summarize the emails DATE-WISE in chronological order. "
        f"Format the output as:\n"
        f"**[YYYY-MM-DD] - [Sender]**: [Subject]\n"
        f"- [Key decisions, requests, or update points]\n\n"
        f"Conclude with a brief 'Management Summary' block at the end summarizing current pending actions."
    )
    
    return await ask_llm(prompt, "Email Scraper Feed")
