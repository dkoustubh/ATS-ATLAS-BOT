import sys
import logging
import asyncio
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler, 
    CallbackQueryHandler, ConversationHandler, filters
)
from app.config import settings
from db.connection import db

# Import all handlers
from bot.handlers import (
    start_handler, login_handler, register_name_handler, REG_NAME,
    register_confirm_callback_handler, register_retry_callback_handler,
    upload_start_handler, upload_project_search_handler, upload_project_callback_handler,
    upload_file_handler, upload_comments_handler, upload_skip_comments_callback,
    upload_another_callback_handler, upload_done_callback_handler,
    UPLOAD_PROJECT, UPLOAD_FILE, UPLOAD_COMMENTS, UPLOAD_ANOTHER,
    hod_update_start, hod_update_project_search, hod_update_project_callback,
    hod_update_progress_handler, hod_update_comments_handler,
    HOD_UPDATE_PROJECT, HOD_UPDATE_PROGRESS, HOD_UPDATE_COMMENTS,
    ask_start_handler, ask_query_handler, RAG_ASK,
    agent_start_handler,
    email_start_handler, email_keyword_handler, EMAIL_KEYWORD,
    cancel_handler, hod_projects_handler, hod_summarize_handler,
    hod_issues_handler, dynamic_employee_lookup_handler,
    management_project_list_handler, management_project_callback_handler,
    management_department_callback_handler, management_back_project_callback_handler,
    text_message_handler,
    all_commands_handler, new_session_handler, learn_handler, agent_profile_handler,
    delete_index_callback_handler, menu_callback_handler,
    hod_users_list_handler, hod_view_emp_callback_handler,
    admin_start_handler, admin_password_handler,
    admin_active_users_handler, admin_db_stats_handler, admin_traffic_handler,
    ADMIN_PASSWORD,
    management_start_handler, management_password_handler, MGMT_PASSWORD
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

async def post_init(application):
    """
    Registers command auto-suggestions on Telegram servers.
    """
    from telegram import BotCommand
    commands = [
        BotCommand("login", "Re-login & verify identity again"),
        BotCommand("start", "Start onboarding & verify identity"),
        BotCommand("upload", "Upload documents to NAS & database"),
        BotCommand("ask", "Search and query documents using RAG"),
        BotCommand("email", "Scrape & summarize department emails"),
        BotCommand("projectupdate", "Update progress/comments (HOD only)"),
        BotCommand("projects", "List active projects (HOD only)"),
        BotCommand("summarize", "Summarize department RFQ status (HOD only)"),
        BotCommand("issues", "List active issues (HOD only)"),
        BotCommand("users", "List department employees & activity table (HOD only)"),
        BotCommand("projectlist", "Management dashboard (Management only)"),
        BotCommand("admin", "Admin Control Command Center (Admin only)"),
        BotCommand("management", "Verify management rights with password"),
        BotCommand("all", "Show all commands authorized for your role"),
        BotCommand("new", "Reset conversation session state"),
        BotCommand("agent", "Query the Atlas Hermes Agent"),
        BotCommand("learn", "Trigger self-learning agent profiling"),
        BotCommand("agentprofile", "View agent's learned user profile"),
    ]
    try:
        await application.bot.set_my_commands(commands)
        logger.info("Successfully registered Telegram bot command suggestions.")
    except Exception as e:
        logger.error(f"Failed to set bot commands: {e}")

def build_application():
    token = settings.telegram_bot_token
    if not token or token == "YOUR_TELEGRAM_BOT_TOKEN_HERE":
        logger.error("TELEGRAM_BOT_TOKEN is not set in environment or .env file.")
        raise ValueError("TELEGRAM_BOT_TOKEN must be configured.")

    application = ApplicationBuilder().token(token).post_init(post_init).build()

    # --- Conversation Handlers ---

    # 1. Registration
    onboarding_conv = ConversationHandler(
        entry_points=[CommandHandler("start", start_handler)],
        states={
            REG_NAME: [
                CallbackQueryHandler(register_confirm_callback_handler, pattern="^reg_confirm:"),
                CallbackQueryHandler(register_retry_callback_handler, pattern="^reg_retry$"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, register_name_handler)
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel_handler)],
        name="onboarding_flow",
        persistent=False
    )

    login_conv = ConversationHandler(
        entry_points=[CommandHandler("login", login_handler)],
        states={
            REG_NAME: [
                CallbackQueryHandler(register_confirm_callback_handler, pattern="^reg_confirm:"),
                CallbackQueryHandler(register_retry_callback_handler, pattern="^reg_retry$"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, register_name_handler)
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel_handler)],
        name="login_flow",
        persistent=False
    )

    # 2. Document Upload
    upload_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^📤 Upload Document$"), upload_start_handler),
            CommandHandler("upload", upload_start_handler),
            CallbackQueryHandler(upload_start_handler, pattern="^menu_upload$")
        ],
        states={
            UPLOAD_PROJECT: [
                CallbackQueryHandler(upload_project_callback_handler, pattern="^up_proj:"),
                MessageHandler(filters.TEXT, upload_project_search_handler)
            ],
            UPLOAD_FILE: [
                MessageHandler(filters.Document.ALL | filters.PHOTO | filters.ATTACHMENT, upload_file_handler)
            ],
            UPLOAD_COMMENTS: [
                CallbackQueryHandler(upload_skip_comments_callback, pattern="^skip_comments$"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, upload_comments_handler)
            ],
            UPLOAD_ANOTHER: [
                CallbackQueryHandler(upload_another_callback_handler, pattern="^upload_another$"),
                CallbackQueryHandler(upload_done_callback_handler, pattern="^upload_done$")
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel_handler)],
        name="upload_flow",
        persistent=False
    )

    # 3. HOD Status Update
    hod_update_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^📈 Update Project$"), hod_update_start),
            CommandHandler("projectupdate", hod_update_start),
            CallbackQueryHandler(hod_update_start, pattern="^menu_projectupdate$")
        ],
        states={
            HOD_UPDATE_PROJECT: [
                CallbackQueryHandler(hod_update_project_callback, pattern="^up_status:"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, hod_update_project_search)
            ],
            HOD_UPDATE_PROGRESS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, hod_update_progress_handler)
            ],
            HOD_UPDATE_COMMENTS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, hod_update_comments_handler)
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel_handler)],
        name="hod_update_flow",
        persistent=False
    )

    # 4. RAG Ask Questions
    rag_ask_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^❓ Ask RAG$"), ask_start_handler),
            MessageHandler(filters.Regex("^🔍 Search Docs$"), ask_start_handler),
            CommandHandler("ask", ask_start_handler),
            CallbackQueryHandler(ask_start_handler, pattern="^(menu_ask|menu_search)$")
        ],
        states={
            RAG_ASK: [MessageHandler(filters.TEXT & ~filters.COMMAND, ask_query_handler)]
        },
        fallbacks=[CommandHandler("cancel", cancel_handler)],
        name="rag_ask_flow",
        persistent=False
    )

    # 5. Email Scraper and Summarizer
    email_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^📧 Email Scraper$"), email_start_handler),
            CommandHandler("email", email_start_handler),
            CallbackQueryHandler(email_start_handler, pattern="^menu_email$")
        ],
        states={
            EMAIL_KEYWORD: [MessageHandler(filters.TEXT & ~filters.COMMAND, email_keyword_handler)]
        },
        fallbacks=[CommandHandler("cancel", cancel_handler)],
        name="email_flow",
        persistent=False
    )

    # 6. Admin Verification Flow
    admin_conv = ConversationHandler(
        entry_points=[CommandHandler("admin", admin_start_handler)],
        states={
            ADMIN_PASSWORD: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_password_handler)]
        },
        fallbacks=[CommandHandler("cancel", cancel_handler)],
        name="admin_flow",
        persistent=False
    )

    # 7. Management Verification Flow
    management_conv = ConversationHandler(
        entry_points=[CommandHandler("management", management_start_handler)],
        states={
            MGMT_PASSWORD: [MessageHandler(filters.TEXT & ~filters.COMMAND, management_password_handler)]
        },
        fallbacks=[CommandHandler("cancel", cancel_handler)],
        name="management_flow",
        persistent=False
    )

    # Register conversations first to ensure correct routing
    application.add_handler(onboarding_conv)
    application.add_handler(login_conv)
    application.add_handler(upload_conv)
    application.add_handler(hod_update_conv)
    application.add_handler(rag_ask_conv)
    application.add_handler(email_conv)
    application.add_handler(admin_conv)
    application.add_handler(management_conv)

    # --- Phase 2 Specific Core Commands ---
    application.add_handler(CallbackQueryHandler(menu_callback_handler, pattern="^menu_"))
    application.add_handler(CommandHandler("all", all_commands_handler))
    application.add_handler(CommandHandler("new", new_session_handler))
    application.add_handler(CommandHandler("learn", learn_handler))
    application.add_handler(CommandHandler("agentprofile", agent_profile_handler))
    application.add_handler(CallbackQueryHandler(delete_index_callback_handler, pattern="^delete_idx:"))

    # --- HOD Commands ---
    application.add_handler(CommandHandler("projects", hod_projects_handler))
    application.add_handler(CommandHandler("summarize", hod_summarize_handler))
    application.add_handler(CommandHandler("issues", hod_issues_handler))
    application.add_handler(CommandHandler("users", hod_users_list_handler))
    application.add_handler(CallbackQueryHandler(hod_view_emp_callback_handler, pattern="^hod_view_emp:"))
    # --- Admin Commands ---
    application.add_handler(CommandHandler("activeusers", admin_active_users_handler))
    application.add_handler(CommandHandler("dbstats", admin_db_stats_handler))
    application.add_handler(CommandHandler("traffic", admin_traffic_handler))

    # --- Management Commands & Callbacks ---
    application.add_handler(CommandHandler("projectlist", management_project_list_handler))
    application.add_handler(CallbackQueryHandler(management_project_callback_handler, pattern="^mgmt_proj:"))
    application.add_handler(CallbackQueryHandler(management_department_callback_handler, pattern="^mgmt_dept:"))
    application.add_handler(CallbackQueryHandler(management_back_project_callback_handler, pattern="^mgmt_back_proj$"))

    # --- Atlas Hermes Agent ---
    application.add_handler(CommandHandler("agent", agent_start_handler))
    application.add_handler(MessageHandler(filters.Regex("^🤖 Atlas Agent$"), agent_start_handler))

    # --- Dynamic Employee Lookup Handler & Fallbacks ---
    # Intercept commands starting with slash (e.g. /koustubh)
    application.add_handler(MessageHandler(filters.COMMAND, dynamic_employee_lookup_handler))
    # General menu and text messages
    application.add_handler(MessageHandler(filters.TEXT, text_message_handler))

    return application

async def run_polling():
    """
    Runs the bot in standalone polling mode, starting database connection.
    """
    logger.info("Initializing database...")
    await db.connect()
    
    # Load master tables from remote database
    from bot.excel_loader import excel_loader
    await excel_loader.load_from_db()
    
    logger.info("Building Telegram Bot application...")
    application = build_application()
    
    logger.info("Starting Telegram Bot polling...")
    async with application:
        await application.initialize()
        await application.start()
        await application.updater.start_polling()
        
        # Keep running until cancelled
        try:
            while True:
                await asyncio.sleep(1)
        except (KeyboardInterrupt, asyncio.CancelledError):
            logger.info("Stopping bot updater...")
        finally:
            await application.updater.stop()
            await application.stop()
            await application.shutdown()
            await db.disconnect()
            logger.info("Database disconnected. Bot stopped.")

if __name__ == "__main__":
    try:
        asyncio.run(run_polling())
    except Exception as e:
        logger.critical(f"Fatal error in bot launcher: {e}")
        sys.exit(1)
