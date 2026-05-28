import os
import json
import logging
import asyncio
import httpx
import datetime
import html as html_mod
from app.config import settings
from rag.nas_client import get_reachable_nas_url

logger = logging.getLogger(__name__)

# Lock to prevent concurrent modification of the same local JSON file
_file_locks = {}

def get_file_lock(filepath: str) -> asyncio.Lock:
    if filepath not in _file_locks:
        _file_locks[filepath] = asyncio.Lock()
    return _file_locks[filepath]

def generate_chat_html(chat_history: list, emp_name: str, dept: str, date_str: str) -> str:
    """
    Generates a standalone HTML page rendering the chat history in a Telegram-mobile-style chat UI.
    """
    first_name = emp_name.split()[0] if emp_name else "?"
    avatar_initials = "".join(w[0].upper() for w in emp_name.split()[:2]) if emp_name else "?"

    date_header_shown = set()

    messages_html = ""
    for entry in chat_history:
        ts = entry.get("timestamp", "")
        role = entry.get("role", "user")
        raw_text = entry.get("text", "")
        text = html_mod.escape(raw_text)
        attachment = entry.get("attachment_link")

        # Date separator
        day = ts[:10] if ts else ""
        if day and day not in date_header_shown:
            date_header_shown.add(day)
            messages_html += f'<div class="date-sep"><span>{day}</span></div>'

        if role == "user":
            align = "right"
            bubble_class = "sent"
            name = html_mod.escape(emp_name)
        else:
            align = "left"
            bubble_class = "received"
            name = "ATLAS Bot"

        attachment_html = ""
        if attachment:
            attachment_html = f'<div class="attachment"><a href="{html_mod.escape(attachment)}" target="_blank">📎 Attachment</a></div>'

        messages_html += f"""
            <div class="msg-row {align}">
                <div class="bubble {bubble_class}">
                    {f'<div class="sender">{name}</div>' if role == 'bot' else ''}
                    <div class="text">{text}</div>
                    {attachment_html}
                    <div class="time">{ts[11:16] if len(ts) >= 16 else ts}</div>
                </div>
            </div>"""

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>Chat - {html_mod.escape(emp_name)}</title>
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
    background: #0b0b0b;
    display: flex;
    justify-content: center;
    align-items: center;
    min-height: 100vh;
}}
.phone {{
    width: 100%;
    max-width: 420px;
    height: 100vh;
    max-height: 780px;
    background: #efeae2;
    display: flex;
    flex-direction: column;
    border-radius: 0;
    overflow: hidden;
    box-shadow: 0 0 40px rgba(0,0,0,0.4);
    position: relative;
}}
@media (min-width: 500px) {{
    .phone {{ border-radius: 24px; height: 90vh; }}
    body {{ padding: 20px; }}
}}
/* Telegram-style header */
.header {{
    background: #2b5278;
    color: white;
    padding: 10px 12px;
    display: flex;
    align-items: center;
    gap: 10px;
    flex-shrink: 0;
    z-index: 2;
    box-shadow: 0 1px 2px rgba(0,0,0,0.15);
}}
.back-btn {{
    font-size: 22px;
    cursor: default;
    line-height: 1;
    opacity: 0.9;
}}
.avatar {{
    width: 40px;
    height: 40px;
    border-radius: 50%;
    background: #5c8dc0;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 600;
    font-size: 15px;
    color: white;
    flex-shrink: 0;
}}
.header-info {{
    flex: 1;
    min-width: 0;
}}
.header-info h2 {{
    font-size: 16px;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}}
.header-info .status {{
    font-size: 12px;
    opacity: 0.8;
}}
/* Chat background */
.chat-container {{
    flex: 1;
    overflow-y: auto;
    padding: 10px 12px;
    display: flex;
    flex-direction: column;
    gap: 2px;
    background-image: url('data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40" viewBox="0 0 40 40"><path fill="rgba(0,0,0,0.03)" d="M0 0h40v40H0z"/><circle fill="rgba(0,0,0,0.03)" cx="20" cy="20" r="1"/></svg>');
    background-repeat: repeat;
}}
/* Date separator */
.date-sep {{
    text-align: center;
    margin: 8px 0;
}}
.date-sep span {{
    background: rgba(0,0,0,0.08);
    color: #555;
    font-size: 11px;
    padding: 4px 12px;
    border-radius: 12px;
    font-weight: 500;
    backdrop-filter: blur(4px);
}}
/* Message rows */
.msg-row {{
    display: flex;
    width: 100%;
    margin-bottom: 2px;
}}
.msg-row.left {{ justify-content: flex-start; }}
.msg-row.right {{ justify-content: flex-end; }}
/* Bubbles */
.bubble {{
    max-width: 82%;
    padding: 7px 10px;
    border-radius: 14px;
    position: relative;
    word-wrap: break-word;
    line-height: 1.35;
    box-shadow: 0 1px 1px rgba(0,0,0,0.05);
}}
.bubble.sent {{
    background: #d4f0c1;
    border-bottom-right-radius: 4px;
    color: #111;
}}
.bubble.received {{
    background: #ffffff;
    border-bottom-left-radius: 4px;
    color: #111;
}}
.bubble .sender {{
    font-size: 12px;
    font-weight: 600;
    color: #2b5278;
    margin-bottom: 2px;
}}
.bubble .text {{
    font-size: 14px;
    white-space: pre-wrap;
}}
.bubble .time {{
    font-size: 10px;
    color: #8e8e93;
    text-align: right;
    margin-top: 3px;
    line-height: 1;
}}
.bubble.sent .time {{ color: #6b8f5c; }}
.bubble .attachment {{
    margin-top: 5px;
}}
.bubble .attachment a {{
    color: #2b5278;
    text-decoration: underline;
    font-size: 13px;
}}
/* Scrollbar */
.chat-container::-webkit-scrollbar {{ width: 4px; }}
.chat-container::-webkit-scrollbar-thumb {{ background: rgba(0,0,0,0.15); border-radius: 4px; }}
</style>
</head>
<body>
<div class="phone">
    <div class="header">
        <div class="back-btn">‹</div>
        <div class="avatar">{html_mod.escape(avatar_initials)}</div>
        <div class="header-info">
            <h2>{html_mod.escape(emp_name)}</h2>
            <div class="status">{html_mod.escape(dept)} · {html_mod.escape(date_str)}</div>
        </div>
    </div>
    <div class="chat-container" id="chatContainer">
        {messages_html}
    </div>
</div>
<script>
    var container = document.getElementById('chatContainer');
    container.scrollTop = container.scrollHeight;
</script>
</body>
</html>"""
    return html_content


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
        
        # 3. Define local paths — nest inside hour subfolder
        dir_path = os.path.join(settings.local_chat_cache_dir, clean_dept, clean_emp, date_str, hour_str)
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
                
            # Generate and write HTML chat view
            html_filename = f"{hour_str}.html"
            html_local_path = os.path.join(dir_path, html_filename)
            html_content = generate_chat_html(chat_history, clean_emp, clean_dept, date_str)
            with open(html_local_path, "w", encoding="utf-8") as f:
                f.write(html_content)
                
        # 6. Spawn background task to sync both files to NAS
        asyncio.create_task(sync_chat_to_nas(local_file_path, clean_dept, clean_emp, date_str, hour_str, filename))
        asyncio.create_task(sync_chat_to_nas(html_local_path, clean_dept, clean_emp, date_str, hour_str, html_filename))
        
    except Exception as e:
        logger.error(f"Error logging chat message: {e}")

async def sync_chat_to_nas(local_path: str, dept: str, emp: str, date_str: str, hour_str: str, filename: str):
    """
    Background worker that uploads the chat log file to the NAS folder:
      /ATS ATLAS BOT/Chats/<dept>/<emp>/<date_str>/<hour_str>/<filename>
    """
    await asyncio.sleep(0.5)
    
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
                # 2. Create remote folder structure:
                # /ATS ATLAS BOT/Chats/<dept>/<emp>/<date_str>/<hour_str>
                parent_path = f"/ATS ATLAS BOT/Chats/{dept}/{emp}/{date_str}"
                create_folder_url = (
                    f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.CreateFolder&version=2"
                    f"&method=create&folder_path=\"{parent_path}\"&name=\"{hour_str}\""
                    f"&force_parent=true&_sid={sid}"
                )
                r = await client.get(create_folder_url)
                create_res = r.json()
                if not create_res.get("success"):
                    logger.debug(f"Chats Folder creation response: {create_res}")

                # 3. Upload File
                dest_folder = f"{parent_path}/{hour_str}"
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
                logout_url = f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3&method=logout&_sid={sid}"
                try:
                    await client.get(logout_url)
                except Exception:
                    pass
                    
        except Exception as e:
            logger.error(f"Exception during chat NAS sync: {e}")
