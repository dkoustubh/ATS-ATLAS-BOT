import os
import json
import datetime
import logging
import asyncio
import httpx
from app.config import settings
from rag.ollama import get_ollama_base_url, select_models
from bot.excel_loader import excel_loader
from rag.nas_client import sync_file_to_nas

logger = logging.getLogger(__name__)

_feedback_lock = asyncio.Lock()

async def log_feedback_event(
    emp_id: str,
    emp_name: str,
    emp_dept: str,
    project_code: str,
    project_name: str,
    filename: str,
    comments: str,
    ai_summary: str
):
    """
    Background worker that runs LLM analysis on the employee uploader comment + uploader file summary
    to determine sentiment and expansion scope, then stores it in Agents/feedback_history.json.
    """
    try:
        chat_model, _, _, _ = await select_models()
        base_url = await get_ollama_base_url()
        
        prompt = (
            f"You are the ATLAS Client Feedback Analyzer. Analyze the employee comments and document summary below.\n\n"
            f"Employee Name: {emp_name} ({emp_dept})\n"
            f"Project: {project_code} - {project_name}\n"
            f"File Uploaded: {filename}\n"
            f"Employee Comment: {comments}\n"
            f"Document AI Summary: {ai_summary}\n\n"
            f"Instruction:\n"
            f"1. sentiment: Choose exactly one from: positive, negative, neutral.\n"
            f"2. expansion_scope: Choose exactly one from: high, medium, low.\n"
            f"3. analysis: Write a 1-2 sentence brief explanation summarizing the client feedback and why.\n\n"
            f"Format your response as a JSON object, exactly like this example:\n"
            f"{{\n"
            f"  \"sentiment\": \"positive\",\n"
            f"  \"expansion_scope\": \"high\",\n"
            f"  \"analysis\": \"The client is positive and wants to expand the project scope.\"\n"
            f"}}\n"
        )
        
        analysis_data = {
            "sentiment": "neutral",
            "expansion_scope": "low",
            "analysis": comments
        }
        
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                url = f"{base_url}/api/generate"
                payload = {
                    "model": chat_model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {
                        "temperature": 0.1
                    }
                }
                r = await client.post(url, json=payload)
                if r.status_code == 200:
                    response_text = r.json().get("response", "").strip()
                    
                    # Try parsing JSON first
                    parsed = None
                    try:
                        json_content = response_text
                        if "```json" in response_text:
                            json_content = response_text.split("```json")[1].split("```")[0].strip()
                        elif "```" in response_text:
                            json_content = response_text.split("```")[1].split("```")[0].strip()
                        parsed = json.loads(json_content)
                    except Exception:
                        pass
                        
                    sentiment = "neutral"
                    scope = "low"
                    analysis = comments
                    
                    if parsed and isinstance(parsed, dict):
                        sentiment = parsed.get("sentiment", "neutral").lower()
                        scope = parsed.get("expansion_scope", "low").lower()
                        analysis = parsed.get("analysis", comments)
                    elif parsed and isinstance(parsed, list) and len(parsed) > 0 and isinstance(parsed[0], dict):
                        sentiment = parsed[0].get("sentiment", "neutral").lower()
                        scope = parsed[0].get("expansion_scope", "low").lower()
                        analysis = parsed[0].get("analysis", comments)
                    else:
                        parsed = None
                        
                    # If JSON parsing failed or returned a template/placeholder list of options, try Regex
                    if not parsed or "/" in sentiment or "/" in scope:
                        import re
                        for opt in ["positive", "negative", "neutral"]:
                            pattern = rf"\b(?:sentiment)\b[^\w]*(?:is|:|-)?\s*(?<!/)\b{opt}\b(?!/)"
                            if re.search(pattern, response_text, re.IGNORECASE):
                                sentiment = opt
                                break
                        for opt in ["high", "medium", "low"]:
                            pattern = rf"\b(?:scope|expansion)\b[^\w]*(?:is|:|-)?\s*(?<!/)\b{opt}\b(?!/)"
                            if re.search(pattern, response_text, re.IGNORECASE):
                                scope = opt
                                break
                        # Find reason/analysis block
                        analysis_match = re.search(r"\b(?:analysis|reason)\b[^\w]*(?:is|:|-)?\s*(.*)", response_text, re.IGNORECASE)
                        if analysis_match:
                            analysis = analysis_match.group(1).strip()
                            
                    # Apply keyword heuristics if values are still defaults or placeholders
                    lower_comments = comments.lower()
                    if sentiment not in ["positive", "negative"] or "/" in sentiment:
                        if any(w in lower_comments for w in ["positive", "good", "great", "excellent", "win", "happy", "satisfied", "success", "appreciat", "thank", "ok", "yes"]):
                            sentiment = "positive"
                        elif any(w in lower_comments for w in ["negative", "bad", "poor", "fail", "delay", "issue", "error", "problem", "disappointed", "complaint", "reject"]):
                            sentiment = "negative"
                        else:
                            sentiment = "neutral"
                            
                    if scope not in ["high", "medium"] or "/" in scope:
                        if any(w in lower_comments for w in ["expand", "add", "grow", "new phase", "scope", "more features", "scale", "extension", "additional", "opportunity"]):
                            scope = "high"
                        else:
                            scope = "low"
                            
                    analysis_data["sentiment"] = sentiment
                    analysis_data["expansion_scope"] = scope
                    analysis_data["analysis"] = analysis
        except Exception as ex:
            logger.warning(f"Failed to analyze feedback sentiment with Ollama: {ex}")
            # Fallback based on basic heuristics if LLM fails
            lower_comments = comments.lower()
            if any(w in lower_comments for w in ["positive", "good", "great", "excellent", "win", "expand", "add", "grow"]):
                analysis_data["sentiment"] = "positive"
                analysis_data["expansion_scope"] = "high"
            analysis_data["analysis"] = f"Fallback Analysis: {comments}"

        os.makedirs(settings.local_agents_dir, exist_ok=True)
        feedback_file = os.path.join(settings.local_agents_dir, "feedback_history.json")
        
        now = datetime.datetime.now()
        feedback_entry = {
            "timestamp": now.strftime("%Y-%m-%d %H:%M:%S"),
            "employee_id": emp_id,
            "employee_name": emp_name,
            "employee_department": emp_dept,
            "project_code": project_code,
            "project_name": project_name,
            "file_name": filename,
            "comment": comments,
            "ai_summary": ai_summary,
            "sentiment": analysis_data["sentiment"],
            "expansion_scope": analysis_data["expansion_scope"],
            "analysis": analysis_data["analysis"]
        }
        
        async with _feedback_lock:
            history = []
            if os.path.exists(feedback_file):
                try:
                    with open(feedback_file, "r", encoding="utf-8") as f:
                        history = json.load(f)
                except Exception:
                    history = []
            
            history.append(feedback_entry)
            
            if len(history) > 1000:
                history = history[-1000:]
                
            with open(feedback_file, "w", encoding="utf-8") as f:
                json.dump(history, f, indent=2, ensure_ascii=False)
                
            logger.info(f"Feedback entry logged for project {project_code}: sentiment={analysis_data['sentiment']}")
        
        # Sync feedback_history.json to NAS in background
        nas_dest = "/ATS ATLAS BOT/Agents"
        asyncio.create_task(sync_file_to_nas(feedback_file, nas_dest, "feedback_history.json"))
            
    except Exception as e:
        logger.error(f"Error logging feedback event: {e}")

async def answer_management_feedback_query(question: str) -> str:
    """
    Reads recent feedback logs and prompts Ollama to compile a decision report
    for management regarding positive sentiment, expansion scope, or client updates.
    """
    try:
        feedback_file = os.path.join(settings.local_agents_dir, "feedback_history.json")
        
        feedbacks = []
        if os.path.exists(feedback_file):
            try:
                with open(feedback_file, "r", encoding="utf-8") as f:
                    feedbacks = json.load(f)
            except Exception:
                pass
                
        if not feedbacks:
            return (
                "🤖 *ATLAS Decision Support Agent*\n\n"
                "No client feedback logs or uploader document comments have been indexed yet. "
                "Please upload project documents with comments first!"
            )
            
        lines = []
        for f in feedbacks[-30:]:
            lines.append(
                f"- [Project: {f['project_code']} - {f['project_name']}] "
                f"Client Feedback: \"{f['comment']}\" (Logged by {f['employee_name']} in {f['employee_department']}). "
                f"Sentiment: {f['sentiment'].upper()}, Expansion Scope: {f['expansion_scope'].upper()}. "
                f"File Summary: {f['ai_summary'][:300]}..."
            )
        feedbacks_text = "\n".join(lines)
        
        chat_model, _, _, _ = await select_models()
        base_url = await get_ollama_base_url()
        
        prompt = (
            f"You are the ATLAS Decision Support Agent helping company management make strategic decisions.\n"
            f"Management has asked: \"{question}\"\n\n"
            f"Here is the database of client feedbacks compiled from employee uploads:\n"
            f"{feedbacks_text}\n\n"
            f"Instructions:\n"
            f"Draft a clear, structured recommendation report for management. "
            f"Suggest specific projects (e.g. Lumax, Mahindra, etc.) that have positive client feedback, "
            f"high expansion scope, or positive impact. Cite the employee name, their department, and their "
            f"feedback comments. Properly summarize the conversation or attached files, explain their positive impact, "
            f"and propose actionable next steps or recommendations to help management come to a decision."
        )
        
        async with httpx.AsyncClient(timeout=90.0) as client:
            url = f"{base_url}/api/generate"
            payload = {
                "model": chat_model,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.3
                }
            }
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                return r.json().get("response", "").strip()
            else:
                return f"Error from Ollama backend: {r.status_code}"
                
    except Exception as e:
        logger.error(f"Error answering management feedback query: {e}")
        return f"Decision Support Agent failed to generate recommendation: {str(e)}"

async def compile_employee_activity_table(emp_id: str) -> str:
    """
    Reads local interactions.json for an employee and builds a beautiful
    markdown table compiling their activity counts grouped by project.
    """
    try:
        clean_emp_id = "".join(c for c in emp_id if c.isalnum() or c in "._-").strip()
        filepath = os.path.join(settings.local_agents_dir, clean_emp_id, "interactions.json")
        
        events = []
        if os.path.exists(filepath):
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    events = json.load(f)
            except Exception:
                pass
                
        if not events:
            return "No activity records found in this employee's interaction logs."
            
        project_activity = {}
        
        for e in events:
            etype = e.get("event_type")
            details = e.get("details", {})
            
            if etype == "upload_completed":
                proj_code = details.get("project_code") or "Unknown"
                proj_name = "Unknown Project"
                proj_rec = excel_loader.get_project_by_code(proj_code)
                if proj_rec:
                    proj_name = proj_rec["name"]
                    
                file_type = details.get("file_type", "unknown").lower()
                
                if proj_code not in project_activity:
                    project_activity[proj_code] = {
                        "name": proj_name,
                        "uploads": {},
                        "deletes": 0
                    }
                project_activity[proj_code]["uploads"][file_type] = project_activity[proj_code]["uploads"].get(file_type, 0) + 1
                
            elif etype == "delete_index":
                filename = details.get("filename")
                proj_code = "Unknown"
                
                for prev_e in reversed(events):
                    if prev_e.get("event_type") == "upload_completed" and prev_e.get("details", {}).get("filename") == filename:
                        proj_code = prev_e.get("details", {}).get("project_code")
                        break
                        
                if proj_code != "Unknown":
                    proj_name = "Unknown Project"
                    proj_rec = excel_loader.get_project_by_code(proj_code)
                    if proj_rec:
                        proj_name = proj_rec["name"]
                        
                    if proj_code not in project_activity:
                        project_activity[proj_code] = {
                            "name": proj_name,
                            "uploads": {},
                            "deletes": 0
                        }
                    project_activity[proj_code]["deletes"] += 1
                    
        if not project_activity:
            return "No file uploads or indexing actions found in uploader logs."
            
        # Build Table
        table_str = "| Project Code & Name | Activity |\n| --- | --- |\n"
        for proj_code, data in project_activity.items():
            upload_parts = []
            for ftype, count in data["uploads"].items():
                upload_parts.append(f"{count} {ftype}")
                
            upload_desc = ", ".join(upload_parts) if upload_parts else "0 uploads"
            delete_desc = f", Deleted {data['deletes']} index(es)" if data["deletes"] > 0 else ""
            
            table_str += f"| `{proj_code} - {data['name']}` | Uploaded {upload_desc}{delete_desc} |\n"
            
        return table_str
    except Exception as e:
        logger.error(f"Error compiling activity table: {e}")
        return f"Error compiling activity report: {str(e)}"
