import os
import json
import logging
import asyncio
import httpx
import datetime
from app.config import settings
from rag.nas_client import get_reachable_nas_url

logger = logging.getLogger(__name__)

# Lock to prevent concurrent modification of the same local JSON file
_file_locks = {}

def get_file_lock(filepath: str) -> asyncio.Lock:
    if filepath not in _file_locks:
        _file_locks[filepath] = asyncio.Lock()
    return _file_locks[filepath]

async def log_chat_message(user_dict: dict, text: str, role: str, attachment_link: str = None):
    """
    Logs a chat message (user or bot) locally and triggers background sync to the NAS.
    """
    try:
        # 1. Resolve user details
        dept = user_dict.get("department_name") or "Unregistered"
        emp_name = user_dict.get("employee_name") or f"User_{user_dict.get('telegram_id')}"
        telegram_id = user_dict.get("telegram_id")
        
        # Clean folder names
        def clean_name(name):
            return "".join(c for c in name if c.isalnum() or c in "._- ").strip()
            
        clean_dept = clean_name(dept)
        clean_emp = clean_name(emp_name)
        
        # 2. Get date and hour strings
        now = datetime.datetime.now()
        # Format: dd_mm_yy_Dayoftheweek -> e.g. 27_05_26_Wednesday
        date_str = now.strftime("%d_%m_%y_%A")
        # Format: 11AM, 1PM
        hour_str = now.strftime("%I%p").lstrip('0')
        
        # 3. Define local paths
        dir_path = os.path.join(settings.local_chat_cache_dir, clean_dept, clean_emp, date_str)
        os.makedirs(dir_path, exist_ok=True)
        
        filename = f"{hour_str}.json"
        local_file_path = os.path.join(dir_path, filename)
        
        # 4. Create log record
        log_entry = {
            "timestamp": now.strftime("%Y-%m-%d %H:%M:%S"),
            "telegram_id": telegram_id,
            "role": role, # 'user' or 'bot'
            "text": text,
            "attachment_link": attachment_link
        }
        
        # 5. Thread-safe local file write
        lock = get_file_lock(local_file_path)
        async with lock:
            chat_history = []
            if os.path.exists(local_file_path):
                try:
                    with open(local_file_path, "r", encoding="utf-8") as f:
                        chat_history = json.load(f)
                except Exception:
                    chat_history = []
                    
            chat_history.append(log_entry)
            
            with open(local_file_path, "w", encoding="utf-8") as f:
                json.dump(chat_history, f, indent=2, ensure_ascii=False)
                
        # 6. Spawn background task to sync this file to NAS
        asyncio.create_task(sync_chat_to_nas(local_file_path, clean_dept, clean_emp, date_str, filename))
        
    except Exception as e:
        logger.error(f"Error logging chat message: {e}")

async def sync_chat_to_nas(local_path: str, dept: str, emp: str, date_str: str, filename: str):
    """
    Background worker that uploads the chat JSON log file to the NAS folder:
      /ATS ATLAS BOT/Chats/<dept>/<emp>/<date_str>/<filename>
    """
    # Wait a moment for file lock release and minor batching
    await asyncio.sleep(0.5)
    
    # Read the file contents
    lock = get_file_lock(local_path)
    async with lock:
        try:
            with open(local_path, "rb") as f:
                file_bytes = f.read()
        except Exception as e:
            logger.error(f"Failed to read local chat file: {e}")
            return

    base_url = await get_reachable_nas_url()
    if not base_url:
        logger.warning("NAS is not reachable. Chat sync skipped. Will retry on next message.")
        return

    async with httpx.AsyncClient(verify=False, timeout=30.0) as client:
        try:
            # 1. Login
            login_url = (
                f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3"
                f"&method=login&account={settings.nas_username}&passwd={settings.nas_password}"
                f"&format=cookie&session=FileStation"
            )
            r = await client.get(login_url)
            login_res = r.json()
            if not login_res.get("success"):
                logger.error(f"NAS login failed for chat sync: {login_res}")
                return
            
            sid = login_res["data"]["sid"]
            
            try:
                # 2. Create remote Chats folder structure:
                # /ATS ATLAS BOT/Chats/<dept>/<emp>/<date_str>
                parent_path = f"/ATS ATLAS BOT/Chats/{dept}/{emp}"
                create_folder_url = (
                    f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.CreateFolder&version=2"
                    f"&method=create&folder_path=\"{parent_path}\"&name=\"{date_str}\""
                    f"&force_parent=true&_sid={sid}"
                )
                r = await client.get(create_folder_url)
                create_res = r.json()
                if not create_res.get("success"):
                    # This is normal if the folder already exists
                    logger.debug(f"Chats Folder creation response: {create_res}")

                # 3. Upload File
                dest_folder = f"{parent_path}/{date_str}"
                upload_url = f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.Upload&version=2&method=upload&_sid={sid}"
                
                files = {
                    'file': (filename, file_bytes, 'application/json')
                }
                data_fields = {
                    'path': dest_folder,
                    'overwrite': 'true',
                    'create_parents': 'true'
                }
                
                r = await client.post(upload_url, data=data_fields, files=files)
                upload_res = r.json()
                
                if not upload_res.get("success"):
                    logger.error(f"NAS Chat upload failed: {upload_res}")
                else:
                    logger.info(f"Synced chat log to NAS: {dest_folder}/{filename}")
                    
            finally:
                # 4. Logout
                logout_url = f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3&method=logout&_sid={sid}"
                try:
                    await client.get(logout_url)
                except Exception:
                    pass
                    
        except Exception as e:
            logger.error(f"Exception during chat NAS sync: {e}")
