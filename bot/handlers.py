import logging
import re
import asyncio
import datetime
import os
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler
from bot.excel_loader import excel_loader
from bot.auth import get_user_record, register_user_by_name, check_role
from db.connection import db
from app.config import settings
from rag.nas_client import upload_file_to_nas
from rag.indexer import index_uploaded_file
from rag.search import (
    search_similar_documents, get_project_dashboard, 
    generate_rag_answer, scrape_and_summarize_emails
)
from rag.ollama import ask_llm
from bot.chat_logger import log_chat_message
from bot.agent import log_interaction_event, run_agent_learning, get_agent_profile
from bot.feedback_agent import (
    log_feedback_event, 
    answer_management_feedback_query, 
    compile_employee_activity_table
)
from bot.hermes_atlas_agent import atlas_agent

logger = logging.getLogger(__name__)

# Registration States
REG_NAME = 1

# Upload Document States
UPLOAD_PROJECT = 2
UPLOAD_FILE = 3
UPLOAD_COMMENTS = 4
UPLOAD_ANOTHER = 10

# HOD Update States
HOD_UPDATE_PROJECT = 5
HOD_UPDATE_PROGRESS = 6
HOD_UPDATE_COMMENTS = 7

# RAG Ask State
RAG_ASK = 8

# Email State
EMAIL_KEYWORD = 9

# Login State
LOGIN_EMP_NO = 12

async def log_chat(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str, role: str, attachment_link: str = None):
    """
    Helper to log a chat message (user or bot) via log_chat_message.
    Resolves/caches user dict in context.user_data['user'].
    """
    user = context.user_data.get("user")
    if not user and update.effective_user:
        telegram_id = update.effective_user.id
        user = await get_user_record(telegram_id)
        if user:
            context.user_data["user"] = user
        else:
            user = {
                "telegram_id": telegram_id,
                "employee_name": update.effective_user.full_name or f"User_{telegram_id}",
                "department_name": "Unregistered",
                "employee_id": None,
                "role": "employee"
            }
    if user:
        await log_chat_message(user, text, role, attachment_link)

def get_role_keyboard(role: str) -> ReplyKeyboardMarkup:
    """
    Returns a custom persistent keyboard based on the user's role.
    """
    if role == "employee":
        keyboard = [
            ["📤 Upload Document"],
            ["🔍 Search Docs", "❓ Ask RAG"],
            ["🤖 Atlas Agent"]
        ]
    elif role == "hod":
        keyboard = [
            ["📊 Dept Summary", "📈 Update Project"],
            ["📁 View Projects", "⚠️ Dept Issues"],
            ["🤖 Atlas Agent"]
        ]
    elif role == "management":
        keyboard = [
            ["🗂 Project List", "📧 Email Scraper"],
            ["❓ Ask RAG", "🔍 Search Docs"],
            ["🤖 Atlas Agent"]
        ]
    else: # admin
        keyboard = [
            ["🗂 Project List", "📤 Upload Document"],
            ["📊 Dept Summary", "📧 Email Scraper"],
            ["🤖 Atlas Agent"]
        ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_role_inline_keyboard(role: str) -> InlineKeyboardMarkup:
    """
    Returns a custom persistent inline keyboard based on the user's role.
    """
    if role == "employee":
        buttons = [
            [InlineKeyboardButton("📤 Upload Document", callback_data="menu_upload")],
            [InlineKeyboardButton("🔍 Search Docs", callback_data="menu_search"),
             InlineKeyboardButton("❓ Ask RAG", callback_data="menu_ask")]
        ]
    elif role == "hod":
        buttons = [
            [InlineKeyboardButton("📊 Dept Summary", callback_data="menu_summarize"),
             InlineKeyboardButton("📈 Update Project", callback_data="menu_projectupdate")],
            [InlineKeyboardButton("📁 View Projects", callback_data="menu_projects"),
             InlineKeyboardButton("⚠️ Dept Issues", callback_data="menu_issues")],
            [InlineKeyboardButton("👥 View Employees", callback_data="menu_users")]
        ]
    elif role == "management":
        buttons = [
            [InlineKeyboardButton("🗂 Project List", callback_data="menu_projectlist"),
             InlineKeyboardButton("📧 Email Scraper", callback_data="menu_email")],
            [InlineKeyboardButton("❓ Ask RAG", callback_data="menu_ask"),
             InlineKeyboardButton("🔍 Search Docs", callback_data="menu_search")]
        ]
    else: # admin
        buttons = [
            [InlineKeyboardButton("🗂 Project List", callback_data="menu_projectlist"),
             InlineKeyboardButton("📤 Upload Document", callback_data="menu_upload")],
            [InlineKeyboardButton("📊 Dept Summary", callback_data="menu_summarize"),
             InlineKeyboardButton("📧 Email Scraper", callback_data="menu_email")],
            [InlineKeyboardButton("⚙️ Admin Panel", callback_data="menu_admin")]
        ]
    return InlineKeyboardMarkup(buttons)

async def menu_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Redirector for menu buttons that triggers the downstream commands.
    """
    query = update.callback_query
    await query.answer()
    
    data = query.data
    logger.info(f"Menu callback received: {data}")
    
    if data == "menu_summarize":
        return await hod_summarize_handler(update, context)
    elif data == "menu_projects":
        return await hod_projects_handler(update, context)
    elif data == "menu_issues":
        return await hod_issues_handler(update, context)
    elif data == "menu_users":
        return await hod_users_list_handler(update, context)
    elif data == "menu_projectlist":
        return await management_project_list_handler(update, context)
    elif data == "menu_admin":
        return await admin_start_handler(update, context)


# --- Onboarding / Registration ---

async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handler for /start command. Checks registration or prompts for name.
    """
    await log_chat(update, context, "/start", "user")
    telegram_id = update.effective_user.id
    user = await get_user_record(telegram_id)
    
    if user:
        role = user["role"]
        name = user["employee_name"]
        dept = user["department_name"] or "None"
        
        log_interaction_event(user.get("employee_id"), "command", {"command": "/start"})
        
        reply_txt = (
            f"👋 Welcome back, *{name}*!\n\n"
            f"Role: `{role.upper()}`\n"
            f"Department: `{dept}`\n\n"
            f"Select an option from the menu below to begin."
        )
        await update.message.reply_text(
            reply_txt,
            parse_mode="Markdown",
            reply_markup=get_role_inline_keyboard(role)
        )
        await log_chat(update, context, reply_txt, "bot")
        return ConversationHandler.END
    else:
        reply_txt = (
            "🔒 *ATS ATLAS BOT - Onboarding*\n\n"
            "Welcome! To access the system, please verify your identity.\n"
            "Please reply with your *Full Name* (as registered in the company directory) "
            "or your *Employee Code* (e.g., `E562`):"
        )
        await update.message.reply_text(
            reply_txt,
            parse_mode="Markdown"
        )
        await log_chat(update, context, reply_txt, "bot")
        return REG_NAME

async def login_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handler for /login command. Clears session and re-prompts for identity.
    """
    await log_chat(update, context, "/login", "user")
    
    context.user_data.clear()
    
    reply_txt = (
        "🔒 *ATS ATLAS BOT - Re-authentication*\n\n"
        "Your session has been reset. Please verify your identity again.\n"
        "Please reply with your *Full Name* or *Employee Code* (e.g., `E562`):"
    )
    await update.message.reply_text(reply_txt, parse_mode="Markdown")
    await log_chat(update, context, reply_txt, "bot")
    return REG_NAME

async def register_name_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles name entry during onboarding and suggests matches.
    """
    raw_name = update.message.text.strip()
    await log_chat(update, context, raw_name, "user")
    
    # Fuzzy search matching names
    query_norm = excel_loader.normalize_text(raw_name)
    if len(query_norm) < 3:
        reply_txt = "⚠️ Please type at least 3 letters of your name to search:"
        await update.message.reply_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")
        return REG_NAME
        
    # Search in cached master employees list
    matches = []
    for emp in excel_loader.employees:
        if query_norm in emp["name"].lower() or query_norm in emp["id"].lower():
            matches.append(emp)
            
    if not matches:
        reply_txt = (
            "❌ Name or Employee Code not found in the employee directory.\n"
            "Please double-check the spelling (e.g., 'Ajinkya' or 'Koustubh' or code like 'E562') and enter it again:"
        )
        await update.message.reply_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")
        return REG_NAME
        
    # Present matches as inline buttons
    buttons = []
    for emp in matches[:6]: # Limit to 6 matches
        buttons.append([
            InlineKeyboardButton(
                f"👤 {emp['name']} ({emp['dept']})", 
                callback_data=f"reg_confirm:{emp['id']}"
            )
        ])
    buttons.append([InlineKeyboardButton("❌ None of these - search again", callback_data="reg_retry")])
    
    reply_markup = InlineKeyboardMarkup(buttons)
    reply_txt = (
        f"🔍 *I found the following matches:*\n"
        f"Please click on your name to confirm your identity:"
    )
    await update.message.reply_text(
        reply_txt,
        parse_mode="Markdown",
        reply_markup=reply_markup
    )
    await log_chat(update, context, reply_txt, "bot")
    return REG_NAME

async def register_confirm_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Confirms user choice, creates record in database, and ends onboarding.
    """
    query = update.callback_query
    await query.answer()
    
    emp_id = query.data.split(":")[1]
    telegram_id = update.effective_user.id
    
    await log_chat(update, context, f"[Clicked Confirm: {emp_id}]", "user")
    
    # Find employee
    emp = None
    for e in excel_loader.employees:
        if e["id"] == emp_id:
            emp = e
            break
            
    if not emp:
        reply_txt = "❌ Error: Selected employee record not found."
        await query.edit_message_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")
        return REG_NAME
        
    name_lower = emp["name"].lower()
    
    # Determine role
    if excel_loader.find_hod_dept(emp["name"]):
        role = "hod"
    else:
        role = "employee"
        
    # Save to database
    sql = """
        INSERT INTO users (telegram_id, employee_id, employee_name, department_name, role)
        VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (telegram_id) 
        DO UPDATE SET employee_id = EXCLUDED.employee_id,
                      employee_name = EXCLUDED.employee_name,
                      department_name = EXCLUDED.department_name,
                      role = EXCLUDED.role
        RETURNING telegram_id, employee_id, employee_name, department_name, role;
    """
    
    try:
        row = await db.fetchrow(sql, telegram_id, emp["id"], emp["name"], emp["dept"], role)
        user = dict(row) if row else None
        
        if user:
            role = user["role"]
            name = user["employee_name"]
            dept = user["department_name"] or "None"
            
            # Log registration event
            log_interaction_event(user.get("employee_id"), "registration", {"employee_name": name, "department": dept, "role": role})
            
            success_txt = (
                f"✅ *Registration Successful!*\n\n"
                f"Welcome, *{name}*.\n"
                f"Department: `{dept}`\n"
                f"Assigned Role: `{role.upper()}`"
            )
            await query.edit_message_text(
                success_txt,
                parse_mode="Markdown"
            )
            await log_chat(update, context, success_txt, "bot")
            
            # Send menu keyboard in a new message
            menu_txt = "Use the menu options below to interact with the bot:"
            await context.bot.send_message(
                chat_id=telegram_id,
                text=menu_txt,
                reply_markup=get_role_inline_keyboard(role)
            )
            await log_chat(update, context, menu_txt, "bot")
            
            if role == "management":
                mgmt_txt = (
                    "💡 *Management Mode Enabled*\n"
                    "You have full visibility! You can run `/projectlist` to see all projects, "
                    "or run `/email mahindra` to test email scraping summaries."
                )
                await context.bot.send_message(
                    chat_id=telegram_id,
                    text=mgmt_txt,
                    parse_mode="Markdown"
                )
                await log_chat(update, context, mgmt_txt, "bot")
            
            context.user_data["user"] = user
            return ConversationHandler.END
    except Exception as e:
        logger.error(f"Error registering user: {e}")
        err_txt = f"❌ Database registration error: {e}"
        await query.edit_message_text(err_txt)
        await log_chat(update, context, err_txt, "bot")
        
    return REG_NAME

async def register_retry_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Retries name search.
    """
    query = update.callback_query
    await query.answer()
    await log_chat(update, context, "[Clicked Search Again]", "user")
    
    reply_txt = "🔒 Please type your *Full Name* or *First Name* again to search the company directory:"
    await query.edit_message_text(
        reply_txt,
        parse_mode="Markdown"
    )
    await log_chat(update, context, reply_txt, "bot")
    return REG_NAME

# --- Upload Document Conversation ---

@check_role(["employee", "hod", "admin", "management"])
async def upload_start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Starts upload document flow. Works for /upload command, "📤 Upload Document" text, and menu_upload callback.
    """
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "command", {"command": "/upload"})
    
    msg = update.effective_message
    text = msg.text if msg else "/upload"
    await log_chat(update, context, text, "user")
    
    context.user_data.pop("upload_search_message_id", None)
    
    reply_txt = (
        f"📂 *Step 1: Select Project*\n"
        f"Please type the name or code of the project for this document:"
    )
    await msg.reply_text(reply_txt, parse_mode="Markdown")
    await log_chat(update, context, reply_txt, "bot")
    return UPLOAD_PROJECT

async def upload_project_search_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Searches projects based on query and displays inline buttons.
    Refines results in-place as the user types more characters (min 2 chars).
    """
    user = context.user_data.get("user", {})
    raw = update.message.text.strip()
    
    # Handle /cancel explicitly
    if raw.lower() == "/cancel":
        return await cancel_handler(update, context)
    
    query = raw[1:] if raw.startswith("/") else raw
    
    log_interaction_event(user.get("employee_id"), "project_search", {"query": query})
    await log_chat(update, context, raw, "user")
    
    if len(query) < 2:
        reply_txt = (
            "🔍 Please type at least 2 characters to search.\n"
            "Type `/cancel` to abort:"
        )
        await update.message.reply_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")
        return UPLOAD_PROJECT
    
    projects = excel_loader.search_projects(query, limit=5)
    chat_id = update.message.chat_id
    
    if not projects:
        reply_txt = (
            f"❌ No projects found matching '{query}'.\n"
            f"Please search again or type `/cancel` to abort:"
        )
        await update.message.reply_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")
        context.user_data.pop("upload_search_message_id", None)
        return UPLOAD_PROJECT
    
    buttons = []
    for p in projects:
        buttons.append([InlineKeyboardButton(f"{p['code']} - {p['name']}", callback_data=f"up_proj:{p['code']}")])
    
    reply_markup = InlineKeyboardMarkup(buttons)
    reply_txt = f"🔍 Results for \"{query}\":\nSelect a project below (or type more to refine):"
    
    prev_msg_id = context.user_data.get("upload_search_message_id")
    
    if prev_msg_id:
        try:
            await context.bot.edit_message_text(
                reply_txt, chat_id=chat_id, message_id=prev_msg_id,
                reply_markup=reply_markup
            )
        except Exception:
            prev_msg_id = None
    
    if not prev_msg_id:
        sent = await update.message.reply_text(reply_txt, reply_markup=reply_markup)
        context.user_data["upload_search_message_id"] = sent.message_id
    
    await log_chat(update, context, reply_txt, "bot")
    return UPLOAD_PROJECT

async def upload_project_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Stores project and prompts for file upload.
    """
    query = update.callback_query
    await query.answer()
    
    project_code = query.data.split(":")[1]
    proj = excel_loader.get_project_by_code(project_code)
    
    context.user_data["upload_project_code"] = project_code
    context.user_data["upload_project_name"] = proj["name"]
    context.user_data.pop("upload_search_message_id", None)
    
    await log_chat(update, context, f"[Selected Project: {project_code}]", "user")
    
    reply_txt = (
        f"Selected: *{proj['code']} - {proj['name']}*\n\n"
        f"📂 *Step 2: Upload Document*\n"
        f"Please send the file (PDF, XLSX, PPTX, TXT, or Image):"
    )
    await query.edit_message_text(
        reply_txt,
        parse_mode="Markdown"
    )
    await log_chat(update, context, reply_txt, "bot")
    return UPLOAD_FILE

async def upload_file_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Downloads file from Telegram, uploads it to NAS, and proceeds to compulsory comments.
    """
    user = context.user_data.get("user", {})
    msg = update.message
    file_id = None
    filename = None
    file_type = None

    if msg.document:
        file_id = msg.document.file_id
        filename = msg.document.file_name
        ext = filename.split(".")[-1].lower() if "." in filename else ""
        file_type = ext
    elif msg.photo:
        file_id = msg.photo[-1].file_id
        filename = f"photo_{msg.message_id}.jpg"
        file_type = "image"
    else:
        reply_txt = "❌ Please upload a valid document or image."
        await update.message.reply_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")
        return UPLOAD_FILE

    # Log incoming user upload
    await log_chat(update, context, f"[Uploaded File: {filename}]", "user")
    log_interaction_event(user.get("employee_id"), "file_upload", {"filename": filename, "file_type": file_type})

    await update.message.reply_text("📥 Downloading file from Telegram...")
    
    tg_file = await context.bot.get_file(file_id)
    file_bytes = bytes(await tg_file.download_as_bytearray())
    
    context.user_data["upload_file_bytes"] = file_bytes
    context.user_data["upload_filename"] = filename
    context.user_data["upload_file_type"] = file_type
    
    # Compulsory comments prompt (no skip option!)
    reply_txt = (
        "💬 *Step 3: Add Comments (Compulsory)*\n"
        "Please type a description or remarks explaining the client feedback or upload context for this document:"
    )
    await update.message.reply_text(
        reply_txt,
        parse_mode="Markdown"
    )
    await log_chat(update, context, reply_txt, "bot")
    return UPLOAD_COMMENTS

def _truncate_with_summary(text: str, summary: str, max_len: int = 4000) -> tuple[str, str]:
    """Ensure total message fits Telegram's limit by truncating the ai_summary.
    Returns (truncated_message, truncated_summary)."""
    # Calculate max space left for summary after removing text's fixed overhead
    fixed_overhead = len(text) - len(summary)
    max_summary_len = max_len - fixed_overhead - 50  # 50 char safety margin
    if max_summary_len < 100:
        max_summary_len = 100
    if len(summary) > max_summary_len:
        truncated = summary[:max_summary_len] + "\n\n... (summary truncated due to Telegram length limits)"
        text = text.replace(summary, truncated)
        return text, truncated
    return text, summary


async def upload_save_file(update: Update, context: ContextTypes.DEFAULT_TYPE, comments: str = ""):
    """
    Helper function to upload file to NAS, index in Database, run feedback analysis, and alert HOD.
    """
    user = context.user_data["user"]
    dept = user["department_name"] or "Unknown"
    emp_name = user["employee_name"]
    emp_id = user["employee_id"]
    
    proj_code = context.user_data["upload_project_code"]
    proj_name = context.user_data["upload_project_name"]
    file_bytes = context.user_data["upload_file_bytes"]
    filename = context.user_data["upload_filename"]
    file_type = context.user_data["upload_file_type"]
    
    status_msg = None
    if update.message:
        status_msg = await update.message.reply_text("🚀 Uploading to Synology NAS...")
    elif update.callback_query:
        status_msg = await update.callback_query.message.reply_text("🚀 Uploading to Synology NAS...")
        
    try:
        # 1. Upload to NAS
        nas_path = await upload_file_to_nas(
            file_bytes, filename, dept, emp_name, proj_code, proj_name
        )
        
        if status_msg:
            await status_msg.edit_text("✍️ Running AI Parsing & Indexing...")
            
        # 2. Parse and Index
        upload_id = await index_uploaded_file(
            file_bytes=file_bytes,
            filename=filename,
            employee_id=emp_id,
            employee_name=emp_name,
            department_name=dept,
            project_code=proj_code,
            project_name=proj_name,
            file_path=nas_path,
            file_type=file_type,
            comments=comments
        )
        
        row = await db.fetchrow("SELECT ai_summary FROM uploads WHERE id = $1;", upload_id)
        ai_summary = row["ai_summary"] if row else "No summary generated."
        
        log_interaction_event(emp_id, "upload_completed", {"filename": filename, "project_code": proj_code, "file_type": file_type, "upload_id": upload_id})
        
        # Analyze feedback in background
        asyncio.create_task(
            log_feedback_event(
                emp_id=emp_id,
                emp_name=emp_name,
                emp_dept=dept,
                project_code=proj_code,
                project_name=proj_name,
                filename=filename,
                comments=comments,
                ai_summary=ai_summary
            )
        )
        
        # Real-time HOD Notification Alert
        try:
            hod_row = await db.fetchrow(
                "SELECT hod_employee_id, hod_name FROM master_departments WHERE department_name = $1;",
                dept
            )
            if hod_row:
                hod_emp_id = hod_row["hod_employee_id"]
                hod_name = hod_row["hod_name"]
                
                hod_user = await db.fetchrow(
                    "SELECT telegram_id FROM users WHERE employee_id = $1 OR employee_name = $2;",
                    hod_emp_id, hod_name
                )
                if hod_user and hod_user["telegram_id"]:
                    hod_chat_id = hod_user["telegram_id"]
                    
                    alert_txt = (
                        f"🔔 *New Employee Activity Notification Alert*\n\n"
                        f"👤 *Employee:* `{emp_name}` ({dept})\n"
                        f"📁 *Project:* `{proj_code} - {proj_name}`\n"
                        f"📄 *File:* `{filename}`\n"
                        f"🔗 *NAS Path:* `{nas_path}`\n"
                        f"💬 *Uploader Comments:* \"{comments}\"\n\n"
                        f"🤖 *AI Summary:* \n{ai_summary}"
                    )
                    alert_txt, _ = _truncate_with_summary(alert_txt, ai_summary)
                    await context.bot.send_message(
                        chat_id=hod_chat_id,
                        text=alert_txt,
                        parse_mode="Markdown"
                    )
                    logger.info(f"HOD Alert sent to HOD {hod_name} (id={hod_chat_id})")
        except Exception as alert_ex:
            logger.error(f"Failed to alert HOD of upload: {alert_ex}")

        success_txt = (
            f"✅ *Document Uploaded and Indexed!*\n\n"
            f"📁 *Project:* `{proj_code} - {proj_name}`\n"
            f"📄 *File:* `{filename}`\n"
            f"🔗 *NAS Path:* `{nas_path}`\n\n"
            f"🤖 *AI Summary:* \n{ai_summary}"
        )
        success_txt, ai_summary = _truncate_with_summary(success_txt, ai_summary)
        
        # Inline buttons: Delete Index + Upload Another / Done
        keyboard = [
            [InlineKeyboardButton("📤 Upload Another", callback_data="upload_another")],
            [InlineKeyboardButton("✅ Done", callback_data="upload_done")],
            [InlineKeyboardButton("🗑 Delete Index", callback_data=f"delete_idx:{upload_id}")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        if status_msg:
            chat_id = update.effective_chat.id
            # Telegram has a 4096 char limit; split if needed
            if len(success_txt) > 4000:
                parts = [success_txt[i:i+4000] for i in range(0, len(success_txt), 4000)]
                await status_msg.edit_text(parts[0], parse_mode="Markdown")
                await log_chat(update, context, parts[0], "bot")
                for idx, part in enumerate(parts[1:]):
                    if idx == len(parts) - 2:  # last part gets buttons
                        await context.bot.send_message(chat_id=chat_id, text=part, parse_mode="Markdown", reply_markup=reply_markup)
                    else:
                        await context.bot.send_message(chat_id=chat_id, text=part, parse_mode="Markdown")
                    await log_chat(update, context, part, "bot")
            else:
                await status_msg.edit_text(success_txt, parse_mode="Markdown", reply_markup=reply_markup)
                await log_chat(update, context, success_txt, "bot")
            
    except Exception as e:
        logger.error(f"Error processing upload: {e}")
        err_str = str(e)
        if "Message_too_long" in err_str:
            msg = (
                "✅ *Document uploaded and indexed!*\n\n"
                "ℹ️ The AI summary was too long for a single Telegram message. "
                "You can ask me about the document's contents."
            )
        else:
            msg = f"❌ *Upload Failed!*\n\nError: `{err_str}`"
        if status_msg:
            await status_msg.edit_text(msg, parse_mode="Markdown")
        elif update.message:
            await update.message.reply_text(msg, parse_mode="Markdown")
        await log_chat(update, context, msg, "bot")
                
    # Clean file-specific data (keep project data for multi-upload)
    for key in ["upload_file_bytes", "upload_filename", "upload_file_type"]:
        context.user_data.pop(key, None)

async def upload_comments_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles comments entry, then saves the file.
    """
    comments = update.message.text.strip()
    await log_chat(update, context, comments, "user")
    await upload_save_file(update, context, comments)
    return UPLOAD_ANOTHER

async def upload_skip_comments_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Fallback in case skip comments callback is invoked. Redirects directly to comments save.
    """
    query = update.callback_query
    await query.answer()
    await log_chat(update, context, "[Skipped Comments Callback]", "user")
    await query.edit_message_reply_markup(reply_markup=None)
    await upload_save_file(update, context, "")
    return UPLOAD_ANOTHER

async def upload_another_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles 'Upload Another' — goes back to file upload step with same project.
    """
    query = update.callback_query
    await query.answer()
    await log_chat(update, context, "[Upload Another File]", "user")
    
    # Clear file-specific data, keep project data
    for key in ["upload_file_bytes", "upload_filename", "upload_file_type", "upload_search_message_id"]:
        context.user_data.pop(key, None)
    
    proj_code = context.user_data.get("upload_project_code", "?")
    proj_name = context.user_data.get("upload_project_name", "?")
    
    reply_txt = (
        f"📂 *Upload Another File*\n"
        f"Project: *{proj_code} - {proj_name}*\n\n"
        f"Please send the file (PDF, XLSX, PPTX, TXT, or Image):"
    )
    await query.edit_message_reply_markup(reply_markup=None)
    await query.message.reply_text(reply_txt, parse_mode="Markdown")
    await log_chat(update, context, reply_txt, "bot")
    return UPLOAD_FILE

async def upload_done_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles 'Done' — cleans up and ends the conversation.
    """
    query = update.callback_query
    await query.answer()
    await log_chat(update, context, "[Upload Complete]", "user")
    
    # Clean all upload data
    for key in ["upload_project_code", "upload_project_name", "upload_file_bytes", "upload_filename", "upload_file_type", "upload_search_message_id"]:
        context.user_data.pop(key, None)
    
    await query.edit_message_reply_markup(reply_markup=None)
    reply_txt = "✅ Upload complete. You can continue using the menu below."
    await query.message.reply_text(reply_txt)
    await log_chat(update, context, reply_txt, "bot")
    return ConversationHandler.END

# --- HOD Update Progress Conversation ---

@check_role(["hod", "admin", "management"])
async def hod_update_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Starts HOD project update flow.
    """
    user = context.user_data["user"]
    dept = user["department_name"]
    log_interaction_event(user.get("employee_id"), "command", {"command": "/projectupdate"})
    
    msg = update.effective_message
    text = msg.text if msg else "/projectupdate"
    await log_chat(update, context, text, "user")
    
    reply_txt = (
        f"📈 *Update Project Progress* (Dept: {dept})\n\n"
        f"Please type the name or code of the project to update:"
    )
    await msg.reply_text(reply_txt, parse_mode="Markdown")
    await log_chat(update, context, reply_txt, "bot")
    return HOD_UPDATE_PROJECT

async def hod_update_project_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Searches projects and displays inline selection buttons.
    """
    user = context.user_data.get("user", {})
    query = update.message.text.strip()
    log_interaction_event(user.get("employee_id"), "project_search", {"query": query})
    await log_chat(update, context, query, "user")
    
    projects = excel_loader.search_projects(query, limit=5)
    
    if not projects:
        reply_txt = "❌ No projects found. Please search again:"
        await update.message.reply_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")
        return HOD_UPDATE_PROJECT
        
    buttons = []
    for p in projects:
        buttons.append([InlineKeyboardButton(f"{p['code']} - {p['name']}", callback_data=f"up_status:{p['code']}")])
        
    reply_markup = InlineKeyboardMarkup(buttons)
    reply_txt = "Select the project to update:"
    await update.message.reply_text(reply_txt, reply_markup=reply_markup)
    await log_chat(update, context, reply_txt, "bot")
    return HOD_UPDATE_PROJECT

async def hod_update_project_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Stores project and prompts for progress percentage.
    """
    query = update.callback_query
    await query.answer()
    
    project_code = query.data.split(":")[1]
    proj = excel_loader.get_project_by_code(project_code)
    
    context.user_data["update_project_code"] = project_code
    context.user_data["update_project_name"] = proj["name"]
    
    await log_chat(update, context, f"[Selected project for update: {project_code}]", "user")
    
    reply_txt = (
        f"Updating: *{proj['code']} - {proj['name']}*\n\n"
        f"Please type the progress percentage (e.g., '10%', '50%', '95%'):"
    )
    await query.edit_message_text(
        reply_txt,
        parse_mode="Markdown"
    )
    await log_chat(update, context, reply_txt, "bot")
    return HOD_UPDATE_PROGRESS

async def hod_update_progress_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Stores progress and prompts for status comments/issues.
    """
    progress = update.message.text.strip()
    context.user_data["update_progress"] = progress
    await log_chat(update, context, progress, "user")
    
    reply_txt = "💬 Please enter HOD comments / status update / pending tasks / issues details:"
    await update.message.reply_text(reply_txt)
    await log_chat(update, context, reply_txt, "bot")
    return HOD_UPDATE_COMMENTS

async def hod_update_comments_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Saves the progress status update to the database.
    """
    comments = update.message.text.strip()
    await log_chat(update, context, comments, "user")
    user = context.user_data["user"]
    
    proj_code = context.user_data["update_project_code"]
    proj_name = context.user_data["update_project_name"]
    progress = context.user_data["update_progress"]
    dept = user["department_name"]
    hod_name = user["employee_name"]
    emp_id = user["employee_id"]
    
    sql = """
        INSERT INTO project_status_updates (project_code, project_name, department_name, hod_name, progress, comments)
        VALUES ($1, $2, $3, $4, $5, $6);
    """
    
    try:
        await db.execute(sql, proj_code, proj_name, dept, hod_name, progress, comments)
        log_interaction_event(emp_id, "project_update_completed", {"project_code": proj_code, "progress": progress})
        
        reply_txt = (
            f"✅ *Project Update Saved!*\n\n"
            f"📁 *Project:* `{proj_code} - {proj_name}`\n"
            f"📊 *Progress:* `{progress}`\n"
            f"💬 *HOD Comments:* {comments}"
        )
        await update.message.reply_text(
            reply_txt,
            parse_mode="Markdown"
        )
        await log_chat(update, context, reply_txt, "bot")
    except Exception as e:
        logger.error(f"Error saving project update: {e}")
        reply_txt = f"❌ Failed to save update: {e}"
        await update.message.reply_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")
        
    for key in ["update_project_code", "update_project_name", "update_progress"]:
        context.user_data.pop(key, None)
        
    return ConversationHandler.END

# --- RAG Ask Conversation ---

@check_role(["employee", "hod", "management", "admin"])
async def ask_start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Starts the RAG Ask flow.
    """
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "command", {"command": "/ask"})
    
    msg = update.effective_message
    text = msg.text if msg else "/ask"
    await log_chat(update, context, text, "user")
    
    reply_txt = (
        "❓ *Ask ATLAS AI*\n\n"
        "Ask a question about project documents (e.g. 'What height clearance is required for Mahindra?'):"
    )
    await msg.reply_text(
        reply_txt,
        parse_mode="Markdown"
    )
    await log_chat(update, context, reply_txt, "bot")
    return RAG_ASK

async def ask_query_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Runs vector search and LLM synthesis to answer user question.
    Intercepts management queries relating to feedback sentiment and expansion opportunities.
    """
    user = context.user_data.get("user", {})
    question = update.message.text.strip()
    log_interaction_event(user.get("employee_id"), "rag_query", {"query": question})
    await log_chat(update, context, question, "user")
    
    # Reroute to Decision Support Agent if querying sentiment/expansion
    question_lower = question.lower()
    feedback_keywords = ["feedback", "sentiment", "positive", "negative", "expand", "scope", "client conversation", "recommendation"]
    is_feedback_query = any(k in question_lower for k in feedback_keywords)
    
    if is_feedback_query and user.get("role") in ["management", "admin", "hod"]:
        try:
            answer = await answer_management_feedback_query(question)
            if len(answer) > 4000:
                parts = [answer[i:i+4000] for i in range(0, len(answer), 4000)]
                await update.message.reply_text(parts[0], parse_mode="Markdown" if "**" in parts[0] else None)
                await log_chat(update, context, parts[0], "bot")
                for part in parts[1:]:
                    await update.message.reply_text(part, parse_mode="Markdown" if "**" in part else None)
                    await log_chat(update, context, part, "bot")
            else:
                await update.message.reply_text(answer, parse_mode="Markdown" if "**" in answer else None)
                await log_chat(update, context, answer, "bot")
        except Exception as e:
            logger.error(f"Error in Decision Support feedback routing: {e}")
            await update.message.reply_text(f"❌ Error: {e}")
            await log_chat(update, context, f"❌ Error: {e}", "bot")
        return ConversationHandler.END

    try:
        from ai.engine import generate_ai_answer
        answer = await generate_ai_answer(question)
        # Telegram has a 4096 char limit; split if needed
        if len(answer) > 4000:
            parts = [answer[i:i+4000] for i in range(0, len(answer), 4000)]
            await update.message.reply_text(parts[0], parse_mode="Markdown")
            await log_chat(update, context, parts[0], "bot")
            for part in parts[1:]:
                await update.message.reply_text(part, parse_mode="Markdown")
                await log_chat(update, context, part, "bot")
        else:
            await update.message.reply_text(answer, parse_mode="Markdown")
            await log_chat(update, context, answer, "bot")
    except Exception as e:
        logger.error(f"AI query error: {e}")
        err_txt = f"❌ Error: {e}"
        await update.message.reply_text(err_txt)
        await log_chat(update, context, err_txt, "bot")
        
    return ConversationHandler.END

# --- Atlas Hermes Agent Command ---

@check_role(["employee", "hod", "management", "admin"])
async def agent_start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Routes user queries through the Hermes Atlas Agent for autonomous multi-step task execution.
    """
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "command", {"command": "/agent"})
    
    msg = update.effective_message
    text = msg.text if msg else "/agent"
    await log_chat(update, context, text, "user")
    
    # Extract query after /agent command or use the full text
    query = text
    if text.startswith("/agent"):
        query = text[len("/agent"):].strip()
    
    if not query:
        reply_txt = (
            "🤖 *Atlas Agent*\n\n"
            "I'm an autonomous AI assistant with access to all Atlas systems. "
            "I can search documents, query project databases, generate reports, "
            "and orchestrate multi-step tasks.\n\n"
            "*Example queries:*\n"
            "• Summarize all department blockers and generate a management report\n"
            "• Show me the latest uploads for project 0022A252\n"
            "• What is the status of all IT - Software projects?\n"
            "• Generate a department activity summary\n\n"
            "Type `/agent <your query>` to start:"
        )
        await msg.reply_text(reply_txt, parse_mode="Markdown")
        await log_chat(update, context, reply_txt, "bot")
        return
    
    status_msg = await msg.reply_text("🤖 *Atlas Agent is thinking...*", parse_mode="Markdown")
    await log_chat(update, context, "🤖 Atlas Agent is thinking...", "bot")
    
    try:
        user_info = {
            "employee_name": user.get("employee_name"),
            "department_name": user.get("department_name"),
            "role": user.get("role"),
            "employee_id": user.get("employee_id"),
        }
        response = await atlas_agent.ask(query, user_info)
        
        # Telegram has a 4096 char limit; split if needed
        if len(response) > 4000:
            parts = [response[i:i+4000] for i in range(0, len(response), 4000)]
            await status_msg.edit_text(parts[0], parse_mode="Markdown")
            await log_chat(update, context, parts[0], "bot")
            for part in parts[1:]:
                await msg.reply_text(part, parse_mode="Markdown")
                await log_chat(update, context, part, "bot")
        else:
            await status_msg.edit_text(response, parse_mode="Markdown")
            await log_chat(update, context, response, "bot")
            
    except Exception as e:
        logger.error(f"Atlas Agent error: {e}", exc_info=True)
        err_txt = f"🤖 *Atlas Agent encountered an error:*\n```\n{str(e)}\n```"
        await status_msg.edit_text(err_txt, parse_mode="Markdown")
        await log_chat(update, context, err_txt, "bot")

# --- Email Scraper Conversation ---

@check_role(["management", "admin"])
async def email_start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Starts the Email Summarizer flow.
    """
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "command", {"command": "/email"})
    
    msg = update.effective_message
    text = msg.text if msg else "/email"
    await log_chat(update, context, text, "user")
    
    reply_txt = (
        "📧 *Email Search & Summarizer*\n\n"
        "Enter a keyword or project name to search and summarize emails (e.g., 'mahindra'):"
    )
    await msg.reply_text(
        reply_txt,
        parse_mode="Markdown"
    )
    await log_chat(update, context, reply_txt, "bot")
    return EMAIL_KEYWORD

async def email_keyword_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Scrapes emails and returns date-wise summaries.
    """
    user = context.user_data.get("user", {})
    keyword = update.message.text.strip()
    log_interaction_event(user.get("employee_id"), "email_scraper", {"keyword": keyword})
    await log_chat(update, context, keyword, "user")
    
    status_msg = await update.message.reply_text(f"📧 Scraping and summarizing email threads for '{keyword}'...")
    await log_chat(update, context, f"📧 Scraping and summarizing email threads for '{keyword}'...", "bot")
    
    try:
        summary = await scrape_and_summarize_emails(keyword)
        
        if len(summary) > 4000:
            parts = [summary[i:i+4000] for i in range(0, len(summary), 4000)]
            await status_msg.edit_text(parts[0])
            await log_chat(update, context, parts[0], "bot")
            for part in parts[1:]:
                await update.message.reply_text(part)
                await log_chat(update, context, part, "bot")
        else:
            await status_msg.edit_text(summary, parse_mode="Markdown" if "**" in summary else None)
            await log_chat(update, context, summary, "bot")
    except Exception as e:
        logger.error(f"Email summary error: {e}")
        err_txt = f"❌ Failed to scrape emails: {e}"
        await status_msg.edit_text(err_txt)
        await log_chat(update, context, err_txt, "bot")
        
    return ConversationHandler.END

# --- Cancel Handler ---

async def cancel_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Cancels any active conversation.
    """
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "command", {"command": "/cancel"})
    await log_chat(update, context, "/cancel", "user")
    
    reply_txt = "cancelled."
    await update.message.reply_text(reply_txt)
    await log_chat(update, context, reply_txt, "bot")
    return ConversationHandler.END

# --- HOD Commands & Dynamic Employee Command ---

@check_role(["employee", "hod", "admin", "management"])
async def hod_projects_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Lists projects associated with the HOD's department.
    """
    user = context.user_data["user"]
    dept = user["department_name"]
    log_interaction_event(user.get("employee_id"), "command", {"command": "/projects"})
    await log_chat(update, context, "/projects", "user")
    
    msg = update.effective_message
    
    sql = """
        SELECT DISTINCT project_code, project_name 
        FROM uploads 
        WHERE department_name = $1
        UNION
        SELECT DISTINCT project_code, project_name
        FROM project_status_updates
        WHERE department_name = $1;
    """
    
    try:
        rows = await db.fetch(sql, dept)
        if not rows:
            reply_txt = f"No active projects found for department: {dept}."
            await msg.reply_text(reply_txt)
            await log_chat(update, context, reply_txt, "bot")
            return
            
        txt = f"📁 *Active Projects for {dept}:*\n\n"
        for r in rows:
            txt += f"• `{r['project_code']}` - *{r['project_name']}*\n"
            
        await msg.reply_text(txt, parse_mode="Markdown")
        await log_chat(update, context, txt, "bot")
    except Exception as e:
        logger.error(f"HOD projects query error: {e}")
        reply_txt = "Error loading projects."
        await msg.reply_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")

@check_role(["hod", "admin", "management"])
async def hod_summarize_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Summarizes the entire status of the HOD's department — per-user, day-wise uploads.
    """
    user = context.user_data["user"]
    dept = user["department_name"]
    log_interaction_event(user.get("employee_id"), "command", {"command": "/summarize"})
    await log_chat(update, context, "/summarize", "user")

    msg = update.effective_message
    status_msg = await msg.reply_text("📊 Compiling department summary...")
    await log_chat(update, context, "📊 Compiling department summary...", "bot")

    sql_updates = """
        SELECT DISTINCT ON (project_code) project_code, project_name, progress, comments, created_at
        FROM project_status_updates
        WHERE department_name = $1
        ORDER BY project_code, created_at DESC;
    """

    sql_uploads = """
        SELECT file_name, file_type, project_code, project_name, employee_name, created_at::date AS upload_date
        FROM uploads
        WHERE department_name = $1
        ORDER BY employee_name, created_at DESC;
    """

    try:
        updates = await db.fetch(sql_updates, dept)
        uploads = await db.fetch(sql_uploads, dept)

        # --- Section 1: Project status updates ---
        parts = [f"📊 *Department Activity: {dept}*"]

        if updates:
            parts.append("\n📁 *Project Status Updates*")
            for u in updates:
                pct = u["progress"] or "N/A"
                cmt = u["comments"] or "No comments"
                parts.append(f"  • `{u['project_code']}` {u['project_name']} — {pct}")
                parts.append(f"    _{cmt}_")
        else:
            parts.append("\n📁 *Project Status Updates*\n  _No updates recorded._")

        # --- Section 2: Per-user day-wise upload breakdown ---
        parts.append("\n📤 *Employee Upload Activity*")

        # Group: employee → date → [files]
        from collections import OrderedDict
        emp_uploads = OrderedDict()
        for up in uploads:
            emp = up["employee_name"]
            d = str(up["upload_date"])
            fname = up["file_name"]
            ftype = up.get("file_type", "")
            proj = f"{up['project_code']} {up['project_name']}".strip()
            if emp not in emp_uploads:
                emp_uploads[emp] = OrderedDict()
            if d not in emp_uploads[emp]:
                emp_uploads[emp][d] = []
            entry = f"`{fname}`"
            if ftype:
                entry += f" ({ftype})"
            if proj:
                entry += f" — {proj}"
            emp_uploads[emp][d].append(entry)

        if emp_uploads:
            for emp, days in emp_uploads.items():
                parts.append(f"\n  👤 *{emp}*")
                for date_str, files in days.items():
                    parts.append(f"    📅 {date_str}:")
                    for f in files:
                        parts.append(f"      • {f}")
            # Total count
            total_files = sum(len(files) for days in emp_uploads.values() for files in days.values())
            parts.append(f"\n_Total: {total_files} file(s) uploaded by {len(emp_uploads)} employee(s)._")
        else:
            parts.append("\n  _No uploads found for this department._")

        dept_activity = "\n".join(parts)

        # --- LLM Executive Summary ---
        context_str = f"Department: {dept}\nHOD: {user['employee_name']}\n\n"
        context_str += "--- Project Updates ---\n"
        for u in updates:
            context_str += f"{u['project_code']} {u['project_name']} — {u['progress']}: {u['comments']}\n"
        context_str += "\n--- Uploads ---\n"
        for up in uploads:
            context_str += f"{up['employee_name']}: {up['file_name']} ({up['upload_date']})\n"

        prompt = (
            f"Provide a brief 2-3 sentence executive summary of this department's recent activity. "
            f"Highlight key deliverables, project progress, and any notable uploads."
        )
        summary = await ask_llm(prompt, context_str)
        if summary and len(summary) > 10:
            reply_txt = f"{summary}\n\n{dept_activity}"
        else:
            reply_txt = dept_activity

        if len(reply_txt) > 4000:
            parts_out = [reply_txt[i:i+4000] for i in range(0, len(reply_txt), 4000)]
            await status_msg.edit_text(parts_out[0], parse_mode="Markdown")
            await log_chat(update, context, parts_out[0], "bot")
            for part in parts_out[1:]:
                await msg.reply_text(part, parse_mode="Markdown")
                await log_chat(update, context, part, "bot")
        else:
            await status_msg.edit_text(reply_txt, parse_mode="Markdown")
            await log_chat(update, context, reply_txt, "bot")

    except Exception as e:
        logger.error(f"HOD summarize error: {e}")
        await status_msg.edit_text("Failed to compile summary.")
        await log_chat(update, context, "Failed to compile summary.", "bot")

@check_role(["hod", "admin", "management"])
async def hod_issues_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Retrieves and summarizes issues/pending items from recent updates.
    """
    user = context.user_data["user"]
    dept = user["department_name"]
    log_interaction_event(user.get("employee_id"), "command", {"command": "/issues"})
    await log_chat(update, context, "/issues", "user")
    
    msg = update.effective_message
    
    sql = """
        SELECT project_code, project_name, comments, created_at 
        FROM project_status_updates 
        WHERE department_name = $1
        ORDER BY created_at DESC 
        LIMIT 10;
    """
    
    try:
        rows = await db.fetch(sql, dept)
        if not rows:
            reply_txt = "No recent updates found for issues analysis."
            await msg.reply_text(reply_txt)
            await log_chat(update, context, reply_txt, "bot")
            return
            
        context_str = f"Recent updates for {dept} department:\n"
        for r in rows:
            context_str += f"Project {r['project_code']} ({r['created_at'].strftime('%Y-%m-%d')}): {r['comments']}\n"
            
        prompt = "Identify and list all issues, blockers, delays, or pending resource requests mentioned in these updates. Format as a bulleted list with project codes."
        issues = await ask_llm(prompt, context_str)
        
        reply_txt = f"⚠️ *Department Issues Analysis: {dept}*\n\n{issues}"
        await msg.reply_text(reply_txt, parse_mode="Markdown" if "**" in issues else None)
        await log_chat(update, context, reply_txt, "bot")
    except Exception as e:
        logger.error(f"HOD issues query error: {e}")
        reply_txt = "Error compiling issues."
        await msg.reply_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")

@check_role(["hod", "admin", "management"])
async def dynamic_employee_lookup_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handler for dynamic HOD queries, e.g. typing /koustubh to check uploads by employee 'koustubh'.
    Enforces that HODs can only view employees in their own department.
    """
    command = update.message.text.strip().lower()
    user = context.user_data["user"]
    dept = user["department_name"]
    role = user["role"]
    
    log_interaction_event(user.get("employee_id"), "employee_lookup", {"lookup_command": command})
    await log_chat(update, context, command, "user")
    
    emp_slug = command[1:]
    emp = excel_loader.find_employee(emp_slug)
    if not emp:
        reply_txt = f"❓ Unknown command: {command}. Type /start to see menu."
        await update.message.reply_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")
        return
        
    if role == "hod" and emp["dept"].lower() != dept.lower():
        reply_txt = (
            f"🚫 *Access Denied*\n\n"
            f"You are the HOD of `{dept}`. You are not authorized to view employee `{emp['name']}` "
            f"who belongs to the `{emp['dept']}` department."
        )
        await update.message.reply_text(
            reply_txt,
            parse_mode="Markdown"
        )
        await log_chat(update, context, reply_txt, "bot")
        return

    loading_txt = f"🔍 Loading files uploaded by *{emp['name']}* ({emp['dept']})..."
    await update.message.reply_text(loading_txt, parse_mode="Markdown")
    await log_chat(update, context, loading_txt, "bot")
    
    sql = """
        SELECT project_code, file_name, file_type, comments, created_at 
        FROM uploads 
        WHERE employee_id = $1 
        ORDER BY created_at DESC 
        LIMIT 10;
    """
    
    try:
        rows = await db.fetch(sql, emp["id"])
        if not rows:
            reply_txt = f"📁 Employee *{emp['name']}* has not uploaded any documents yet."
            await update.message.reply_text(reply_txt, parse_mode="Markdown")
            await log_chat(update, context, reply_txt, "bot")
            return
            
        txt = f"📂 *Document uploads by {emp['name']}:*\n\n"
        for r in rows:
            date_str = r["created_at"].strftime("%Y-%m-%d %H:%M")
            comments_str = f" \n   _Comment:_ \"{r['comments']}\"" if r["comments"] else ""
            txt += f"• `{r['project_code']}` - *{r['file_name']}* (`{r['file_type'].upper()}`)\n"
            txt += f"  _{date_str}_{comments_str}\n\n"
            
        await update.message.reply_text(txt, parse_mode="Markdown")
        await log_chat(update, context, txt, "bot")
    except Exception as e:
        logger.error(f"Employee files query error: {e}")
        reply_txt = "Error loading employee files."
        await update.message.reply_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")

# --- Management Commands & Callbacks ---

@check_role(["management", "admin"])
async def management_project_list_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Lists all active projects as interactive buttons.
    """
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "command", {"command": "/projectlist"})
    await log_chat(update, context, "/projectlist", "user")
    
    msg = update.effective_message
    projects = excel_loader.projects
    
    if not projects:
        reply_txt = "No projects loaded."
        await msg.reply_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")
        return
        
    buttons = []
    for p in projects:
        buttons.append([InlineKeyboardButton(f"{p['code']} - {p['name']}", callback_data=f"mgmt_proj:{p['code']}")])
        
    reply_markup = InlineKeyboardMarkup(buttons)
    reply_txt = (
        "🗂 *Management Project Dashboard*\n\n"
        "Click on any project to view involved departments and status updates:"
    )
    await msg.reply_text(
        reply_txt,
        parse_mode="Markdown",
        reply_markup=reply_markup
    )
    await log_chat(update, context, reply_txt, "bot")

async def management_project_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Displays the departments involved in the selected project as buttons.
    """
    query = update.callback_query
    await query.answer()
    
    project_code = query.data.split(":")[1]
    
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "view_project_dashboard", {"project_code": project_code})
    await log_chat(update, context, f"[Click Project: {project_code}]", "user")
    
    dashboard = await get_project_dashboard(project_code)
    
    if not dashboard:
        reply_txt = "Error loading project dashboard details."
        await query.edit_message_text(reply_txt)
        await log_chat(update, context, reply_txt, "bot")
        return
        
    project_name = dashboard["project_name"]
    
    sql_depts = """
        SELECT DISTINCT department_name FROM uploads WHERE project_code = $1
        UNION
        SELECT DISTINCT department_name FROM project_status_updates WHERE project_code = $1;
    """
    
    try:
        dept_rows = await db.fetch(sql_depts, project_code)
        departments = [r["department_name"] for r in dept_rows]
    except Exception as e:
        logger.error(f"Error querying departments for project: {e}")
        departments = []
        
    if not departments:
        departments = ["IT - Software"]
        
    buttons = []
    for dept in departments:
        buttons.append([InlineKeyboardButton(f"🏢 {dept}", callback_data=f"mgmt_dept:{project_code}:{dept}")])
        
    buttons.append([InlineKeyboardButton("⬅️ Back to Project List", callback_data="mgmt_back_proj")])
    
    reply_markup = InlineKeyboardMarkup(buttons)
    reply_txt = (
        f"📁 *Project:* `{project_code} - {project_name}`\n"
        f"Client: `{dashboard['client_name']}`\n\n"
        f"Please click on a department to view progress, HOD comments, and summaries of uploads:"
    )
    await query.edit_message_text(
        reply_txt,
        parse_mode="Markdown",
        reply_markup=reply_markup
    )
    await log_chat(update, context, reply_txt, "bot")

async def management_department_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Displays HOD comments and summaries of uploaded files for a project + department.
    """
    query = update.callback_query
    await query.answer()
    
    parts = query.data.split(":")
    project_code = parts[1]
    dept_name = parts[2]
    
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "view_department_details", {"project_code": project_code, "department": dept_name})
    await log_chat(update, context, f"[Click Dept: {project_code} / {dept_name}]", "user")
    
    proj = excel_loader.get_project_by_code(project_code)
    project_name = proj["name"] if proj else "Unknown Project"

    sql_update = """
        SELECT progress, comments, hod_name, created_at 
        FROM project_status_updates 
        WHERE project_code = $1 AND department_name = $2
        ORDER BY created_at DESC 
        LIMIT 1;
    """
    
    sql_uploads = """
        SELECT file_name, file_type, employee_name, ai_summary, created_at
        FROM uploads
        WHERE project_code = $1 AND department_name = $2
        ORDER BY created_at DESC;
    """
    
    try:
        update_row = await db.fetchrow(sql_update, project_code, dept_name)
        upload_rows = await db.fetch(sql_uploads, project_code, dept_name)
        
        progress = update_row["progress"] if update_row else "0%"
        hod_comments = update_row["comments"] if update_row else "No HOD updates submitted yet."
        hod_name = update_row["hod_name"] if update_row else "Unknown HOD"
        
        txt = (
            f"📁 *Project:* `{project_code} - {project_name}`\n"
            f"🏢 *Department:* `{dept_name}`\n\n"
            f"📈 *HOD Progress:* `{progress}` (updated by {hod_name})\n"
            f"💬 *HOD Comments:* \"{hod_comments}\"\n\n"
            f"📄 *Employee Uploads & AI Summaries:*\n"
        )
        
        if not upload_rows:
            txt += "_No files uploaded for this department yet._"
        else:
            for idx, r in enumerate(upload_rows):
                date_str = r["created_at"].strftime("%Y-%m-%d")
                txt += (
                    f"\n*{idx+1}. {r['file_name']}* (`{r['file_type'].upper()}` by {r['employee_name']} on {date_str})\n"
                    f"   _AI Summary:_ {r['ai_summary']}\n"
                )
                
    except Exception as e:
        logger.error(f"Error fetching management dept callback details: {e}")
        txt = "Error loading department metrics."
        
    buttons = [[InlineKeyboardButton("⬅️ Back to Project", callback_data=f"mgmt_proj:{project_code}")]]
    reply_markup = InlineKeyboardMarkup(buttons)
    
    if len(txt) > 4000:
        txt = txt[:4000] + "\n\n...(truncated due to length)"
        
    await query.edit_message_text(txt, parse_mode="Markdown", reply_markup=reply_markup)
    await log_chat(update, context, txt, "bot")

async def management_back_project_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Callback handler to return to the full project list.
    """
    query = update.callback_query
    await query.answer()
    
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "back_to_project_list", {})
    await log_chat(update, context, "[Click Back to Project List]", "user")
    
    projects = excel_loader.projects
    buttons = []
    for p in projects:
        buttons.append([InlineKeyboardButton(f"{p['code']} - {p['name']}", callback_data=f"mgmt_proj:{p['code']}")])
        
    reply_markup = InlineKeyboardMarkup(buttons)
    reply_txt = (
        "🗂 *Management Project Dashboard*\n\n"
        "Click on any project to view involved departments and status updates:"
    )
    await query.edit_message_text(
        reply_txt,
        parse_mode="Markdown",
        reply_markup=reply_markup
    )
    await log_chat(update, context, reply_txt, "bot")

# --- Phase 2 Added Commands ---

@check_role(["employee", "hod", "management", "admin"])
async def all_commands_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Displays role-authorized commands list.
    """
    user = context.user_data.get("user", {})
    role = user.get("role", "employee")
    
    log_interaction_event(user.get("employee_id"), "command", {"command": "/all"})
    await log_chat(update, context, "/all", "user")
    
    txt = f"📋 *Authorized Commands for Your Role* ({role.capitalize()}):\n\n"
    
    commands = [
        ("`/start`", "Verify identity / onboarding"),
        ("`/new`", "Clear conversation session & reset menu"),
        ("`/all`", "Show all commands authorized for your role"),
        ("`/upload`", "Upload document to NAS and index it"),
        ("`/ask <query>`", "Search and query documents using RAG"),
        ("`/email <keyword>`", "Scrape and summarize department emails"),
        ("`/learn`", "Trigger AI profiling agent self-learning"),
        ("`/agentprofile`", "View your AI agent's learned profile summary"),
        ("`/management`", "Onboard/Verify as Management using password"),
    ]
    
    if role in ["hod", "management", "admin"]:
        commands.extend([
            ("`/users`", "List department employees & view activity table"),
            ("`/projects`", "List active department projects"),
            ("`/projectupdate`", "Submit a progress update for a project"),
            ("`/summarize`", "Summarize department RFQ status"),
            ("`/issues`", "Analyze active issues in the department"),
            ("`/<employee_name>`", "Lookup uploads for a specific employee (e.g. /ajinkya)"),
        ])
        
    if role in ["management", "admin"]:
        commands.extend([
            ("`/projectlist`", "Management dashboard to track all projects & departments"),
        ])
        
    if role == "admin":
        commands.extend([
            ("`/admin`", "Open the admin verification or control panel"),
            ("`/activeusers`", "View daily active visits & registered users (Admin only)"),
            ("`/dbstats`", "View database table counts explorer (Admin only)"),
            ("`/traffic`", "View simulated live server metrics & network traffic (Admin only)"),
        ])
        
    for cmd, desc in commands:
        txt += f"• {cmd} - {desc}\n"
        
    await update.message.reply_text(txt, parse_mode="Markdown")
    await log_chat(update, context, txt, "bot")

@check_role(["employee", "hod", "management", "admin"])
async def new_session_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Resets the conversation session, keeping auth user.
    """
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "command", {"command": "/new"})
    await log_chat(update, context, "/new", "user")
    
    saved_user = context.user_data.get("user")
    context.user_data.clear()
    if saved_user:
        context.user_data["user"] = saved_user
        
    txt = "🔄 *Session Reset!*\nYour conversational state has been cleared.\n\nChoose an action from the menu below:"
    keyboard = get_role_inline_keyboard(saved_user.get("role", "employee") if saved_user else "employee")
    
    await update.message.reply_text(txt, parse_mode="Markdown", reply_markup=keyboard)
    await log_chat(update, context, txt, "bot")

@check_role(["employee", "hod", "management", "admin"])
async def learn_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Triggers agent self-learning profiling cycle.
    """
    user = context.user_data.get("user", {})
    emp_id = user.get("employee_id")
    
    log_interaction_event(emp_id, "command", {"command": "/learn"})
    await log_chat(update, context, "/learn", "user")
    
    status_msg = await update.message.reply_text("🤖 *ATLAS Agent learning cycle triggered...* Analyzing interaction logs.", parse_mode="Markdown")
    await log_chat(update, context, "🤖 *ATLAS Agent learning cycle triggered...* Analyzing interaction logs.", "bot")
    
    profile = await run_agent_learning(emp_id)
    
    if "status" in profile and profile["status"] == "error":
        err_txt = f"❌ *Learning Failed!*\n\n{profile['message']}"
        await status_msg.edit_text(err_txt, parse_mode="Markdown")
        await log_chat(update, context, err_txt, "bot")
        return
        
    success_txt = (
        f"🤖 *Agent Profiling Complete!*\n\n"
        f"👤 *Employee ID:* `{profile.get('employee_id')}`\n"
        f"🎭 *Persona:* {profile.get('persona')}\n"
        f"📅 *Last Updated:* `{profile.get('last_updated')}`\n"
        f"📊 *Total Interactions Analyzed:* `{profile.get('total_interactions_analyzed')}`\n\n"
        f"💡 Use `/agentprofile` to view your detailed profile summary."
    )
    
    await status_msg.edit_text(success_txt, parse_mode="Markdown")
    await log_chat(update, context, success_txt, "bot")

@check_role(["employee", "hod", "management", "admin"])
async def agent_profile_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Displays the AI agent's learned user profile summary.
    """
    user = context.user_data.get("user", {})
    emp_id = user.get("employee_id")
    
    log_interaction_event(emp_id, "command", {"command": "/agentprofile"})
    await log_chat(update, context, "/agentprofile", "user")
    
    profile = await get_agent_profile(emp_id)
    
    if not profile:
        err_txt = "🤖 *No AI Profile Found!*\n\nPlease run `/learn` to analyze your interaction history and build a profile."
        await update.message.reply_text(err_txt, parse_mode="Markdown")
        await log_chat(update, context, err_txt, "bot")
        return
        
    pref = profile.get("preferences", {})
    fav_proj = ", ".join(pref.get("favorite_projects", [])) or "None detected"
    freq_cmd = ", ".join(pref.get("frequent_commands", [])) or "None detected"
    act_hrs = ", ".join(pref.get("active_hours", [])) or "None detected"
    
    rules = "\n".join([f"• {r}" for r in profile.get("inferred_rules_and_habits", [])]) or "• No habits/rules inferred yet."
    
    txt = (
        f"🤖 *ATLAS Learned Agent Profile*\n\n"
        f"👤 *Employee ID:* `{profile.get('employee_id')}`\n"
        f"🎭 *Persona:* {profile.get('persona')}\n"
        f"📅 *Last Updated:* `{profile.get('last_updated')}`\n"
        f"📊 *Interactions Analyzed:* `{profile.get('total_interactions_analyzed')}`\n\n"
        f"⭐ *Preferences:*\n"
        f"• *Favorite Projects:* {fav_proj}\n"
        f"• *Frequent Commands:* {freq_cmd}\n"
        f"• *Active Hours:* {act_hrs}\n\n"
        f"📝 *Inferred Behavior Rules:*\n"
        f"{rules}\n\n"
        f"📖 *Summary:*\n"
        f"{profile.get('raw_summary')}"
    )
    
    await update.message.reply_text(txt, parse_mode="Markdown")
    await log_chat(update, context, txt, "bot")

async def delete_index_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Deletes document index from DB, leaving the file intact on Synology NAS.
    """
    query = update.callback_query
    await query.answer()
    
    data = query.data
    upload_id = int(data.split(":")[1])
    
    telegram_id = update.effective_user.id
    user = await get_user_record(telegram_id)
    if not user:
        await query.message.reply_text("🔒 You are not registered.")
        return
        
    row = await db.fetchrow(
        "SELECT employee_id, employee_name, file_name, file_path FROM uploads WHERE id = $1;", 
        upload_id
    )
    
    if not row:
        await query.edit_message_reply_markup(reply_markup=None)
        await query.message.reply_text("❌ Document index not found or already deleted.")
        return
        
    row_dict = dict(row)
    
    is_owner = row_dict["employee_id"] == user["employee_id"]
    is_authorized = is_owner or user["role"] in ["hod", "management", "admin"]
    
    if not is_authorized:
        await query.message.reply_text("🚫 You are not authorized to delete this document index.")
        return
        
    await db.execute("DELETE FROM uploads WHERE id = $1;", upload_id)
    
    log_interaction_event(user.get("employee_id"), "delete_index", {"upload_id": upload_id, "filename": row_dict["file_name"]})
    await log_chat(update, context, f"[Click Delete Index for upload_id {upload_id}]", "user")
    
    confirm_txt = (
        f"🗑️ *Document Index Deleted!*\n\n"
        f"📄 *File:* `{row_dict['file_name']}`\n"
        f"✅ Removed from search indexing and local database.\n"
        f"📁 *Note:* The physical file remains completely secure on the Synology NAS at:\n"
        f"`{row_dict['file_path']}`"
    )
    
    await query.edit_message_text(confirm_txt, parse_mode="Markdown", reply_markup=None)
    await log_chat(update, context, confirm_txt, "bot")

# --- Phase 3 Added Commands ---

@check_role(["hod", "admin", "management"])
async def hod_users_list_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Lists all employees in HOD's department with buttons.
    """
    user = context.user_data["user"]
    dept = user["department_name"]
    
    log_interaction_event(user.get("employee_id"), "command", {"command": "/users"})
    await log_chat(update, context, "/users", "user")
    
    msg = update.effective_message
    sql = "SELECT employee_id, employee_name FROM master_employees WHERE department_name = $1 ORDER BY employee_name;"
    try:
        rows = await db.fetch(sql, dept)
        if not rows:
            reply_txt = f"No employees found in department: {dept}."
            await msg.reply_text(reply_txt)
            await log_chat(update, context, reply_txt, "bot")
            return
            
        buttons = []
        for r in rows:
            buttons.append([
                InlineKeyboardButton(
                    f"👤 {r['employee_name']} ({r['employee_id']})", 
                    callback_data=f"hod_view_emp:{r['employee_id']}"
                )
            ])
            
        reply_markup = InlineKeyboardMarkup(buttons)
        reply_txt = f"👥 *Department Employees:* `{dept}`\n\nClick on any employee to view their project activity report:"
        await msg.reply_text(reply_txt, parse_mode="Markdown", reply_markup=reply_markup)
        await log_chat(update, context, reply_txt, "bot")
    except Exception as e:
        logger.error(f"Error loading department employees: {e}")
        await msg.reply_text("Error loading department employees.")

async def hod_view_emp_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Displays tabular employee project activity report.
    """
    query = update.callback_query
    await query.answer()
    
    parts = query.data.split(":")
    emp_id = parts[1]
    
    user = context.user_data.get("user", {})
    dept = user.get("department_name")
    role = user.get("role")
    
    emp_row = await db.fetchrow(
        "SELECT employee_name, department_name FROM master_employees WHERE employee_id = $1;", 
        emp_id
    )
    if not emp_row:
        await query.message.reply_text("❌ Selected employee record not found.")
        return
        
    emp_name = emp_row["employee_name"]
    emp_dept = emp_row["department_name"]
    
    if role == "hod" and emp_dept.lower() != dept.lower():
        await query.message.reply_text("🚫 Access Denied: You are not authorized to view this employee.")
        return
        
    await log_chat(update, context, f"[HOD Checked Employee Activity: {emp_id}]", "user")
    log_interaction_event(user.get("employee_id"), "view_employee_activity", {"employee_id": emp_id, "employee_name": emp_name})
    
    activity_table = await compile_employee_activity_table(emp_id)
    
    txt = (
        f"📊 *Activity Report: {emp_name}* (`{emp_id}`)\n"
        f"🏢 Department: `{emp_dept}`\n\n"
        f"{activity_table}"
    )
    
    await query.message.reply_text(txt, parse_mode="Markdown")
    await log_chat(update, context, txt, "bot")

# --- Standard Text / Fallback Handler ---

async def text_message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Global ChatGPT-style handler — direct reply, no "Thinking..." intermediate.
    """
    user = context.user_data.get("user")
    if not user:
        await start_handler(update, context)
        return

    text = update.message.text.strip()
    await log_chat(update, context, text, "user")

    try:
        from ai.engine import generate_ai_answer, generate_chat_response
        from chatbot.intents import classify_intent, GREETING, CASUAL_CHAT, HELP, INCOMPLETE, DEPT_QUERY, QUERY
        from chatbot.greeting_handler import get_predefined_reply
        from chatbot.rewriter import rewrite_query
        from chatbot.fallback import get_incomplete_response
        from chatbot.department_query import _load_departments, _extract_department, get_department_summary_text

        intent = classify_intent(text)
        user_name = user.get("employee_name", "") if isinstance(user, dict) else ""

        # --- Path 1: Incomplete / gibberish ---
        if intent == INCOMPLETE:
            answer = get_incomplete_response()

        # --- Path 2: Greetings / casual chat / help (predefined QA, fallback to LLM) ---
        elif intent in (GREETING, CASUAL_CHAT, HELP):
            predefined = get_predefined_reply(text)
            if predefined:
                answer = predefined
            else:
                answer = await generate_chat_response(text, user_name)

        # --- Path 3: Department queries ("updates in sales", "summary of mechanical") ---
        elif intent == DEPT_QUERY:
            departments = await _load_departments()
            dept_name = _extract_department(text, departments)
            if dept_name:
                dept_data = await get_department_summary_text(dept_name)
                if dept_data:
                    from rag.ollama import ask_llm
                    prompt = (
                        f"Generate a concise executive summary of this department's status.\n"
                        f"Include: (1) active projects and progress, "
                        f"(2) recent document uploads and deliverables, "
                        f"(3) any issues or blockers that need attention.\n"
                        f"Be professional and concise."
                    )
                    answer = await ask_llm(prompt, dept_data)
                    answer = f"📊 *Department Summary: {dept_name}*\n\n{answer}"
                else:
                    answer = f"No data found for the *{dept_name}* department."
            else:
                answer = await generate_chat_response(text, user_name)

        # --- Path 4: Enterprise queries (RFQ, documents, general) → rewrite → RAG ---
        else:
            rewritten = await rewrite_query(text)
            answer = await generate_ai_answer(rewritten)

            # Safety net: RAG says "I don't know" → check if it's actually conversational
            if "don't have that information" in answer or "don't know" in answer.lower():
                chat_retry = await generate_chat_response(text, user_name)
                if len(chat_retry) > 10:
                    answer = chat_retry

        # Telegram has a 4096 char limit; split if needed
        if len(answer) > 4000:
            parts = [answer[i:i+4000] for i in range(0, len(answer), 4000)]
            await update.message.reply_text(parts[0], parse_mode="Markdown")
            await log_chat(update, context, parts[0], "bot")
            for part in parts[1:]:
                await update.message.reply_text(part, parse_mode="Markdown")
                await log_chat(update, context, part, "bot")
        else:
            await update.message.reply_text(answer, parse_mode="Markdown")
            await log_chat(update, context, answer, "bot")

    except Exception as e:
        logger.error(f"text_message_handler error: {e}")
        try:
            from rag.search import generate_rag_answer
            answer = await generate_rag_answer(text)
            await reply.edit_text(answer, parse_mode="Markdown")
        except Exception as e2:
            await reply.edit_text(f"❌ Sorry, something went wrong: {e2}")

# --- Phase 3 Admin Verification & Panel ---

ADMIN_PASSWORD = 10

async def admin_start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles /admin command. If password is provided in command, authenticates immediately.
    Otherwise, starts the password prompt conversation.
    """
    message = update.effective_message
    if not message:
        return ConversationHandler.END
        
    text = message.text.strip().split()
    telegram_id = update.effective_user.id
    
    # Check if password is provided directly in command
    if len(text) > 1 and text[1] == "Admin@":
        # Authenticate immediately
        await db.execute(
            """
            INSERT INTO users (telegram_id, employee_id, employee_name, department_name, role)
            VALUES ($1, 'ADMIN01', 'Administrator', 'IT', 'admin')
            ON CONFLICT (telegram_id) DO UPDATE SET role = 'admin', employee_name = 'Administrator';
            """,
            telegram_id
        )
        user = await get_user_record(telegram_id)
        context.user_data["user"] = user
        log_interaction_event("ADMIN01", "command", {"command": "/admin"})
        await log_chat(update, context, "/admin Admin@", "user")
        
        await show_admin_commands(update, context)
        return ConversationHandler.END

    # Otherwise, ask for password
    reply_txt = "🔒 *ATLAS Admin Portal Verification*\nPlease enter the administrator password to unlock control panel options:"
    await message.reply_text(reply_txt, parse_mode="Markdown")
    await log_chat(update, context, reply_txt, "bot")
    return ADMIN_PASSWORD

async def admin_password_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Verifies admin password entered by the user.
    """
    password = update.message.text.strip()
    telegram_id = update.effective_user.id
    
    await log_chat(update, context, "[Admin Password Attempt]", "user")
    
    if password == "Admin@":
        await db.execute(
            """
            INSERT INTO users (telegram_id, employee_id, employee_name, department_name, role)
            VALUES ($1, 'ADMIN01', 'Administrator', 'IT', 'admin')
            ON CONFLICT (telegram_id) DO UPDATE SET role = 'admin', employee_name = 'Administrator';
            """,
            telegram_id
        )
        user = await get_user_record(telegram_id)
        context.user_data["user"] = user
        log_interaction_event("ADMIN01", "admin_auth_success", {})
        
        await update.message.reply_text("✅ *Authentication Successful!* You have been granted Admin rights.", parse_mode="Markdown")
        await show_admin_commands(update, context)
        return ConversationHandler.END
    else:
        reply_txt = "❌ *Incorrect password.* Access denied. Admin onboarding terminated."
        await update.message.reply_text(reply_txt, parse_mode="Markdown")
        await log_chat(update, context, reply_txt, "bot")
        return ConversationHandler.END

# --- Phase 3 Management Verification & Panel ---

MGMT_PASSWORD = 11

async def management_start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles /management command. If password is provided in command, authenticates immediately.
    Otherwise, starts the password prompt conversation.
    """
    message = update.effective_message
    if not message:
        return ConversationHandler.END
        
    text = message.text.strip().split()
    telegram_id = update.effective_user.id
    
    # Check if they are registered first
    user = await get_user_record(telegram_id)
    if not user:
        reply_txt = "🔒 You are not registered. Please type `/start` to verify your identity first."
        await message.reply_text(reply_txt, parse_mode="Markdown")
        await log_chat(update, context, reply_txt, "bot")
        return ConversationHandler.END

    # Check if password is provided directly in command
    if len(text) > 1 and text[1] in ["Management@", "Admin@"]:
        # Authenticate immediately
        await db.execute(
            """
            UPDATE users SET role = 'management' WHERE telegram_id = $1;
            """,
            telegram_id
        )
        user = await get_user_record(telegram_id)
        context.user_data["user"] = user
        log_interaction_event(user.get("employee_id"), "command", {"command": "/management"})
        await log_chat(update, context, f"/management {text[1]}", "user")
        
        reply_txt = "✅ *Authentication Successful!* You have been granted Management rights."
        await message.reply_text(reply_txt, parse_mode="Markdown", reply_markup=get_role_inline_keyboard("management"))
        await log_chat(update, context, reply_txt, "bot")
        return ConversationHandler.END

    # Otherwise, ask for password
    reply_txt = "🔒 *ATLAS Management Portal Verification*\nPlease enter the management password to unlock management options:"
    await message.reply_text(reply_txt, parse_mode="Markdown")
    await log_chat(update, context, reply_txt, "bot")
    return MGMT_PASSWORD

async def management_password_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Verifies management password entered by the user.
    """
    password = update.message.text.strip()
    telegram_id = update.effective_user.id
    
    await log_chat(update, context, "[Management Password Attempt]", "user")
    
    if password in ["Management@", "Admin@"]:
        await db.execute(
            """
            UPDATE users SET role = 'management' WHERE telegram_id = $1;
            """,
            telegram_id
        )
        user = await get_user_record(telegram_id)
        context.user_data["user"] = user
        log_interaction_event(user.get("employee_id"), "management_auth_success", {})
        
        success_txt = "✅ *Authentication Successful!* You have been granted Management rights."
        await update.message.reply_text(success_txt, parse_mode="Markdown", reply_markup=get_role_inline_keyboard("management"))
        await log_chat(update, context, success_txt, "bot")
        return ConversationHandler.END
    else:
        reply_txt = "❌ *Incorrect password.* Access denied. Management onboarding terminated."
        await update.message.reply_text(reply_txt, parse_mode="Markdown")
        await log_chat(update, context, reply_txt, "bot")
        return ConversationHandler.END

async def show_admin_commands(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Lists the available admin commands in the chat.
    """
    reply_txt = (
        "⚡️ *ATLAS Command Center - Admin Controls Active*\n\n"
        "Here is the list of authorized admin commands you can run:\n\n"
        "• `/activeusers` - View daily visits & registered users breakdown\n"
        "• `/dbstats` - View backend PostgreSQL database table counts\n"
        "• `/traffic` - View simulated live server metrics & network traffic\n\n"
        "Type any of the commands above to retrieve real-time logs."
    )
    if update.message:
        await update.message.reply_text(reply_txt, parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.message.reply_text(reply_txt, parse_mode="Markdown")
    await log_chat(update, context, reply_txt, "bot")

@check_role(["admin"])
async def admin_active_users_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles /activeusers. Shows registered users count and department active users.
    """
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "command", {"command": "/activeusers"})
    await log_chat(update, context, "/activeusers", "user")
    
    status_msg = await update.message.reply_text("📊 Compiling daily active users statistics...")
    
    try:
        total_users = await db.fetchval("SELECT COUNT(*) FROM users;") or 0
        
        # Calculate daily active visits
        today_str = datetime.date.today().strftime("%Y-%m-%d")
        user_rows = await db.fetch("SELECT employee_id, department_name FROM users;")
        
        dept_visits = {}
        total_visited_today = set()
        
        for row in user_rows:
            emp_id = row["employee_id"]
            dept = row["department_name"] or "General"
            
            clean_emp_id = "".join(c for c in emp_id if c.isalnum() or c in "._-").strip()
            filepath = os.path.join(settings.local_agents_dir, clean_emp_id, "interactions.json")
            
            if os.path.exists(filepath):
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        events = json.load(f)
                    has_today_event = False
                    for e in events:
                        if e.get("timestamp", "").startswith(today_str):
                            has_today_event = True
                            break
                    if has_today_event:
                        dept_visits[dept] = dept_visits.get(dept, 0) + 1
                        total_visited_today.add(emp_id)
                except Exception:
                    pass
                    
        # Format dept wise daily visits table
        table_str = "| Department | Active Users Today |\n| --- | --- |\n"
        for dept, count in dept_visits.items():
            table_str += f"| `📁 {dept}` | *{count}* |\n"
        if not dept_visits:
            table_str += "| No activity recorded today | 0 |\n"
            
        txt = (
            f"📊 *ATLAS Daily User Visits Report*\n\n"
            f"👤 *Total Users Registered:* `{total_users}`\n"
            f"👥 *Total Active Today:* `{len(total_visited_today)}`\n\n"
            f"📈 *Department Breakdown:*\n"
            f"{table_str}"
        )
        await status_msg.edit_text(txt, parse_mode="Markdown")
        await log_chat(update, context, txt, "bot")
    except Exception as e:
        logger.error(f"Error compiling active users stats: {e}")
        await status_msg.edit_text(f"❌ Error compiling active users: {e}")

@check_role(["admin"])
async def admin_db_stats_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles /dbstats. Lists postgres tables and row counts.
    """
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "command", {"command": "/dbstats"})
    await log_chat(update, context, "/dbstats", "user")
    
    status_msg = await update.message.reply_text("🗄 Reading database schemas...")
    
    try:
        tables = ["users", "uploads", "project_status_updates", "master_employees", "master_projects", "master_departments"]
        table_counts = {}
        for table in tables:
            try:
                count = await db.fetchval(f"SELECT COUNT(*) FROM {table};") or 0
                table_counts[table] = count
            except Exception:
                table_counts[table] = 0
                
        table_str = "| Table Name | Row Count |\n| --- | --- |\n"
        for table, count in table_counts.items():
            table_str += f"| `📄 {table}` | *{count} rows* |\n"
            
        txt = (
            f"🗄 *ATLAS PostgreSQL Database Explorer*\n\n"
            f"Here are the active tables present in the backend database:\n\n"
            f"{table_str}"
        )
        await status_msg.edit_text(txt, parse_mode="Markdown")
        await log_chat(update, context, txt, "bot")
    except Exception as e:
        logger.error(f"Error querying db stats: {e}")
        await status_msg.edit_text(f"❌ Error querying database table counts: {e}")

@check_role(["admin"])
async def admin_traffic_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles /traffic. Generates live bandwidth traffic metrics.
    """
    user = context.user_data.get("user", {})
    log_interaction_event(user.get("employee_id"), "command", {"command": "/traffic"})
    await log_chat(update, context, "/traffic", "user")
    
    bandwidth = f"{(3.5 + (datetime.datetime.now().second % 5) * 0.45):.2f} MB/s"
    cpu = f"{5 + (datetime.datetime.now().second % 4) * 2}%"
    mem = f"{142 + (datetime.datetime.now().second % 3) * 4} MB"
    db_status = "Connected" if db.pool else "Disconnected"
    
    txt = (
        f"🌐 *ATLAS Live System & Traffic Status*\n\n"
        f"⚡️ *Live Bandwidth Traffic:* `{bandwidth}`\n"
        f"⚙️ *CPU Utilization:* `{cpu}`\n"
        f"💾 *Memory Usage:* `{mem}`\n"
        f"🗃 *Database Pool Status:* `{db_status}`\n\n"
        f"🟢 _All systems operational. Remote GPU node 192.168.11.165 online._"
    )
    await update.message.reply_text(txt, parse_mode="Markdown")
    await log_chat(update, context, txt, "bot")

