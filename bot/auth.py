import logging
from functools import wraps
from db.connection import db
from bot.excel_loader import excel_loader

logger = logging.getLogger(__name__)

async def get_user_record(telegram_id: int) -> dict:
    """
    Retrieves the user record from the database.
    """
    sql = "SELECT telegram_id, employee_id, employee_name, department_name, role FROM users WHERE telegram_id = $1;"
    row = await db.fetchrow(sql, telegram_id)
    return dict(row) if row else None

async def register_user_by_name(telegram_id: int, raw_name: str) -> dict:
    """
    Verifies user's name in Excel, registers them in database with their role, and returns user details.
    """
    # 1. Search employee in Excel
    emp = excel_loader.find_employee(raw_name)
    if not emp:
        # Check if the name is an HOD directly
        hod_dept = excel_loader.find_hod_dept(raw_name)
        if hod_dept:
            emp = {
                "id": "HOD_" + raw_name[:10].replace(" ", "_").upper(),
                "name": raw_name,
                "dept": hod_dept
            }
        else:
            logger.warning(f"Registration failed: '{raw_name}' not found in Excel directory.")
            return None

    # 2. Determine Role
    name_lower = emp["name"].lower()
    
    # Check if they are an HOD in the department sheet
    if excel_loader.find_hod_dept(emp["name"]):
        role = "hod"
    else:
        role = "employee"

    # 3. Save to Database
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
        logger.info(f"Registered user: {emp['name']} as {role} (Dept: {emp['dept']})")
        return dict(row) if row else None
    except Exception as e:
        logger.error(f"Error inserting user into database: {e}")
        return None

def check_role(allowed_roles: list):
    """
    Decorator for Telegram update handlers to enforce RBAC.
    """
    def decorator(func):
        @wraps(func)
        async def wrapper(update, context, *args, **kwargs):
            if not update.effective_user:
                return
            
            telegram_id = update.effective_user.id
            user = await get_user_record(telegram_id)
            
            # If user is not registered, guide them to /start
            if not user:
                if update.message:
                    await update.message.reply_text(
                        "🔒 You are not registered. Please type `/start` to verify your identity.",
                        parse_mode="Markdown"
                    )
                elif update.callback_query:
                    await update.callback_query.answer("🔒 Please register by typing /start.", show_alert=True)
                return
            
            # If user does not have required permissions
            if user["role"] not in allowed_roles:
                msg = f"🚫 Access Denied. This command requires one of the following roles: {', '.join(allowed_roles)}."
                if update.message:
                    await update.message.reply_text(msg)
                elif update.callback_query:
                    await update.callback_query.answer(msg, show_alert=True)
                return
            
            # Pass user record to context.user_data for easy access in handlers
            context.user_data["user"] = user
            return await func(update, context, *args, **kwargs)
        return wrapper
    return decorator
