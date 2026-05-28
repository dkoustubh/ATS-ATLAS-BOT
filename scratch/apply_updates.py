import os

HANDLERS_PATH = "/Users/admin/Desktop/ATS ATLAS BOT/bot/handlers.py"
RUN_PATH = "/Users/admin/Desktop/ATS ATLAS BOT/bot/run.py"

def update_files():
    # 1. Update bot/handlers.py
    print(f"Reading {HANDLERS_PATH}...")
    with open(HANDLERS_PATH, "r", encoding="utf-8") as f:
        content = f.read()

    # Replace the typo context.user.data -> context.user_data
    occurrences = content.count("context.user.data")
    print(f"Found {occurrences} occurrences of 'context.user.data' typo. Replacing...")
    content = content.replace("context.user.data", "context.user_data")

    # Define get_role_inline_keyboard and menu_callback_handler
    inline_keyboard_code = """
def get_role_inline_keyboard(role: str) -> InlineKeyboardMarkup:
    \"\"\"
    Returns a custom persistent inline keyboard based on the user's role.
    \"\"\"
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
    \"\"\"
    Redirector for menu buttons that triggers the downstream commands.
    \"\"\"
    query = update.callback_query
    await query.answer()
    
    data = query.data
    logger.info(f"Menu callback received: {data}")
    
    # Crucial trick: mock update.message using callback_query's message
    # so that reply_text and logging continue to function perfectly.
    if update.callback_query and not update.message:
        update.message = update.callback_query.message
        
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
"""

    # Inject inline_keyboard_code after def get_role_keyboard(role: str) -> ReplyKeyboardMarkup: function
    target_keyboard_func = 'def get_role_keyboard(role: str) -> ReplyKeyboardMarkup:'
    if target_keyboard_func in content:
        print("Injecting get_role_inline_keyboard and menu_callback_handler...")
        # Find where to inject - after the function body.
        # Let's find: return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
        keyboard_end = "return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)"
        idx = content.find(keyboard_end)
        if idx != -1:
            split_point = idx + len(keyboard_end)
            content = content[:split_point] + "\n" + inline_keyboard_code + content[split_point:]
            print("Successfully injected keyboard code.")
        else:
            print("ERROR: Could not find return statement of get_role_keyboard.")
    else:
        print("ERROR: Could not find get_role_keyboard function definition.")

    # Let's update the send_message markup parameters to use get_role_inline_keyboard
    # Replace: reply_markup=get_role_keyboard(role) -> reply_markup=get_role_inline_keyboard(role)
    # Replace: reply_markup=get_role_keyboard("management") -> reply_markup=get_role_inline_keyboard("management")
    # Replace: keyboard = get_role_keyboard(saved_user.get("role", "employee") if saved_user else "employee") -> keyboard = get_role_inline_keyboard(saved_user.get("role", "employee") if saved_user else "employee")
    
    content = content.replace('reply_markup=get_role_keyboard(role)', 'reply_markup=get_role_inline_keyboard(role)')
    content = content.replace('reply_markup=get_role_keyboard("management")', 'reply_markup=get_role_inline_keyboard("management")')
    content = content.replace('keyboard = get_role_keyboard(', 'keyboard = get_role_inline_keyboard(')
    
    # Save the updated handlers file
    with open(HANDLERS_PATH, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"Handlers file updated successfully!")

    # 2. Update bot/run.py
    print(f"Reading {RUN_PATH}...")
    with open(RUN_PATH, "r", encoding="utf-8") as f:
        run_content = f.read()

    # Import menu_callback_handler and get_role_inline_keyboard if needed
    if "menu_callback_handler" not in run_content:
        run_content = run_content.replace(
            "delete_index_callback_handler,",
            "delete_index_callback_handler, menu_callback_handler,"
        )

    # Replace ConversationHandler entry_points in bot/run.py
    # 1. upload_conv
    old_upload_conv = """    upload_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^📤 Upload Document$"), upload_start_handler),
            CommandHandler("upload", upload_start_handler)
        ],"""
    new_upload_conv = """    upload_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^📤 Upload Document$"), upload_start_handler),
            CommandHandler("upload", upload_start_handler),
            CallbackQueryHandler(upload_start_handler, pattern="^menu_upload$")
        ],"""
    run_content = run_content.replace(old_upload_conv, new_upload_conv)

    # 2. hod_update_conv
    old_hod_conv = """    hod_update_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^📈 Update Project$"), hod_update_start),
            CommandHandler("projectupdate", hod_update_start)
        ],"""
    new_hod_conv = """    hod_update_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^📈 Update Project$"), hod_update_start),
            CommandHandler("projectupdate", hod_update_start),
            CallbackQueryHandler(hod_update_start, pattern="^menu_projectupdate$")
        ],"""
    run_content = run_content.replace(old_hod_conv, new_hod_conv)

    # 3. rag_ask_conv
    old_rag_conv = """    rag_ask_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^❓ Ask RAG$"), ask_start_handler),
            CommandHandler("ask", ask_start_handler)
        ],"""
    new_rag_conv = """    rag_ask_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^❓ Ask RAG$"), ask_start_handler),
            MessageHandler(filters.Regex("^🔍 Search Docs$"), ask_start_handler),
            CommandHandler("ask", ask_start_handler),
            CallbackQueryHandler(ask_start_handler, pattern="^(menu_ask|menu_search)$")
        ],"""
    run_content = run_content.replace(old_rag_conv, new_rag_conv)

    # 4. email_conv
    old_email_conv = """    email_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^📧 Email Scraper$"), email_start_handler),
            CommandHandler("email", email_start_handler)
        ],"""
    new_email_conv = """    email_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^📧 Email Scraper$"), email_start_handler),
            CommandHandler("email", email_start_handler),
            CallbackQueryHandler(email_start_handler, pattern="^menu_email$")
        ],"""
    run_content = run_content.replace(old_email_conv, new_email_conv)

    # Register the general menu_callback_handler in build_application before dynamic CommandHandler
    target_handler_reg = 'application.add_handler(CommandHandler("all", all_commands_handler))'
    menu_reg_code = '    application.add_handler(CallbackQueryHandler(menu_callback_handler, pattern="^menu_"))\n'
    if menu_reg_code.strip() not in run_content:
        run_content = run_content.replace(target_handler_reg, menu_reg_code + "    " + target_handler_reg)
        print("Registered menu_callback_handler in build_application.")

    with open(RUN_PATH, "w", encoding="utf-8") as f:
        f.write(run_content)
    print(f"Run file updated successfully!")

if __name__ == "__main__":
    update_files()
