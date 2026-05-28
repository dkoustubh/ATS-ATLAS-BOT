import os
import json
import datetime
import logging
import asyncio
import httpx
from app.config import settings
from rag.ollama import get_ollama_base_url, select_models
from rag.nas_client import sync_file_to_nas

logger = logging.getLogger(__name__)

_agent_locks = {}

def get_agent_lock(filepath: str) -> asyncio.Lock:
    if filepath not in _agent_locks:
        _agent_locks[filepath] = asyncio.Lock()
    return _agent_locks[filepath]

def log_interaction_event(emp_id: str, event_type: str, details: dict):
    """
    Synchronous-looking wrapper that schedules the logging as a background task.
    """
    if not emp_id:
        return
    asyncio.create_task(_log_interaction_async(emp_id, event_type, details))

async def _log_interaction_async(emp_id: str, event_type: str, details: dict):
    try:
        clean_emp_id = "".join(c for c in emp_id if c.isalnum() or c in "._-").strip()
        dir_path = os.path.join(settings.local_agents_dir, clean_emp_id)
        os.makedirs(dir_path, exist_ok=True)
        
        filepath = os.path.join(dir_path, "interactions.json")
        lock = get_agent_lock(filepath)
        
        now = datetime.datetime.now()
        event_entry = {
            "timestamp": now.strftime("%Y-%m-%d %H:%M:%S"),
            "event_type": event_type,
            "details": details
        }
        
        async with lock:
            events = []
            if os.path.exists(filepath):
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        events = json.load(f)
                except Exception:
                    events = []
            
            events.append(event_entry)
            
            # Keep log file bounded to last 200 events to avoid bloated payloads to LLM
            if len(events) > 200:
                events = events[-200:]
                
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(events, f, indent=2, ensure_ascii=False)
        
        # Sync to NAS in background: /ATS ATLAS BOT/Agents/<emp_id>/
        nas_dest = f"/ATS ATLAS BOT/Agents/{clean_emp_id}"
        asyncio.create_task(sync_file_to_nas(filepath, nas_dest, "interactions.json"))
                
    except Exception as e:
        logger.error(f"Error logging interaction event for {emp_id}: {e}")

async def run_agent_learning(emp_id: str) -> dict:
    """
    Reads the raw interaction events for a user, passes them to Ollama model
    to analyze their behavior, habits, preferences, and saves a profile.json.
    """
    try:
        clean_emp_id = "".join(c for c in emp_id if c.isalnum() or c in "._-").strip()
        dir_path = os.path.join(settings.local_agents_dir, clean_emp_id)
        os.makedirs(dir_path, exist_ok=True)
        
        interactions_file = os.path.join(dir_path, "interactions.json")
        profile_file = os.path.join(dir_path, "profile.json")
        
        # 1. Read interactions
        events = []
        if os.path.exists(interactions_file):
            try:
                with open(interactions_file, "r", encoding="utf-8") as f:
                    events = json.load(f)
            except Exception:
                pass
                
        if not events:
            return {
                "status": "error",
                "message": "No interaction logs found for this user. Perform some actions first!"
            }
            
        # 2. Prepare summary of interactions for LLM context
        # We format the last 50 events as a text list
        event_summary_lines = []
        for e in events[-50:]:
            timestamp = e.get("timestamp", "")
            etype = e.get("event_type", "")
            details = json.dumps(e.get("details", {}))
            event_summary_lines.append(f"[{timestamp}] {etype}: {details}")
            
        events_text = "\n".join(event_summary_lines)
        
        # 3. Call Ollama with a profiling prompt
        chat_model, _, _, _ = await select_models()
        base_url = await get_ollama_base_url()
        
        prompt = (
            f"You are the ATLAS AI Profiling Agent. Your task is to analyze an employee's interaction logs "
            f"with the corporate Telegram bot and build a structured, professional profile representing "
            f"their habits, workspace preferences, active project involvement, and inferred behavior rules.\n\n"
            f"Employee ID: {emp_id}\n\n"
            f"Recent Interaction Logs:\n"
            f"{events_text}\n\n"
            f"Instructions:\n"
            f"Synthesize the logs and output a clean, valid JSON object containing exactly the following keys. "
            f"Do not output any introductory or concluding conversational text. Only output the JSON object enclosed "
            f"in a markdown block (```json ... ```).\n"
            f"JSON Schema:\n"
            f"{{\n"
            f"  \"employee_id\": \"{emp_id}\",\n"
            f"  \"persona\": \"Brief professional description of this user's primary function based on their interactions (e.g. Active Project Contributor, RAG Inquirer)\",\n"
            f"  \"preferences\": {{\n"
            f"    \"favorite_projects\": [\"List of unique project codes they interact with the most\"],\n"
            f"    \"frequent_commands\": [\"List of commands they execute most frequently\"],\n"
            f"    \"active_hours\": [\"Typical hours/times of day they log activity, inferred from timestamps\"]\n"
            f"  }},\n"
            f"  \"inferred_rules_and_habits\": [\n"
            f"    \"List of specific workflow behaviors or habits, e.g., 'Frequently queries vendor specifications', 'Updates progress on Wednesday mornings'\"\n"
            f"  ],\n"
            f"  \"raw_summary\": \"A short paragraph summarizing their overall bot usage profile.\"\n"
            f"}}\n"
        )
        
        async with httpx.AsyncClient(timeout=90.0) as client:
            url = f"{base_url}/api/generate"
            payload = {
                "model": chat_model,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.2
                }
            }
            r = await client.post(url, json=payload)
            if r.status_code != 200:
                raise IOError(f"Ollama returned status code {r.status_code}")
                
            response_text = r.json().get("response", "").strip()
            
        # 4. Parse the LLM JSON response
        json_content = response_text
        if "```json" in response_text:
            try:
                json_content = response_text.split("```json")[1].split("```")[0].strip()
            except Exception:
                pass
        elif "```" in response_text:
            try:
                json_content = response_text.split("```")[1].split("```")[0].strip()
            except Exception:
                pass
                
        try:
            profile_data = json.loads(json_content)
        except Exception:
            # Fallback if LLM output was malformed JSON
            profile_data = {
                "employee_id": emp_id,
                "persona": "Standard Employee",
                "preferences": {
                    "favorite_projects": [],
                    "frequent_commands": [],
                    "active_hours": []
                },
                "inferred_rules_and_habits": [
                    "Failed to parse structured rules. Raw profiling summary generated."
                ],
                "raw_summary": response_text
            }
            
        profile_data["last_updated"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        profile_data["total_interactions_analyzed"] = len(events)
        
        # 5. Write to profile.json
        lock = get_agent_lock(profile_file)
        async with lock:
            with open(profile_file, "w", encoding="utf-8") as f:
                json.dump(profile_data, f, indent=2, ensure_ascii=False)
        
        # Sync profile to NAS in background
        nas_dest = f"/ATS ATLAS BOT/Agents/{clean_emp_id}"
        asyncio.create_task(sync_file_to_nas(profile_file, nas_dest, "profile.json"))
                
        return profile_data
        
    except Exception as e:
        logger.exception(f"Error running agent learning for {emp_id}")
        return {
            "status": "error",
            "message": f"Agent learning run failed: {str(e)}"
        }

async def get_agent_profile(emp_id: str) -> dict:
    """
    Retrieves the existing learned profile for the employee, if any.
    """
    clean_emp_id = "".join(c for c in emp_id if c.isalnum() or c in "._-").strip()
    profile_file = os.path.join(settings.local_agents_dir, clean_emp_id, "profile.json")
    if os.path.exists(profile_file):
        try:
            with open(profile_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return None
