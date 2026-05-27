import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from db.connection import db
from bot.run import build_application
from rag.search import scrape_and_summarize_emails
from rag.ollama import get_available_models

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

class ScrapeRequest(BaseModel):
    keyword: str
    email_server: str = ""
    email_user: str = ""
    email_password: str = ""

@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- Startup ---
    logger.info("Starting up ATLAS BOT System...")
    
    # 1. Connect to PostgreSQL
    logger.info("Initializing database connection pool...")
    await db.connect()
    
    # Load master tables from remote database
    from bot.excel_loader import excel_loader
    await excel_loader.load_from_db()
    
    # 2. Build and start Telegram Bot
    logger.info("Building Telegram Bot application...")
    bot_app = build_application()
    
    logger.info("Initializing Telegram Bot...")
    await bot_app.initialize()
    await bot_app.start()
    
    logger.info("Starting Telegram Bot polling updater...")
    await bot_app.updater.start_polling()
    
    # Save bot application on app state for access inside endpoints if needed
    app.state.bot_app = bot_app
    
    yield
    
    # --- Shutdown ---
    logger.info("Shutting down ATLAS BOT System...")
    
    logger.info("Stopping Telegram Bot updater...")
    await bot_app.updater.stop()
    await bot_app.stop()
    await bot_app.shutdown()
    
    logger.info("Closing database connection pool...")
    await db.disconnect()
    
    logger.info("Shutdown complete.")

app = FastAPI(
    title="ATLAS ATS BOT API",
    description="Centralized API and Management Dashboard engine for ATS ATLAS BOT",
    version="1.0.0",
    lifespan=lifespan
)

@app.get("/")
async def root():
    """
    Returns system status and configuration check.
    """
    db_status = "Connected" if db.pool else "Disconnected"
    
    ollama_models = []
    try:
        ollama_models = await get_available_models()
        ollama_status = "Online"
    except Exception:
        ollama_status = "Offline"
        
    return {
        "status": "online",
        "system": "ATLAS ATS BOT Engine",
        "database": db_status,
        "ollama_server": ollama_status,
        "ollama_models_loaded": ollama_models
    }

@app.get("/health")
async def health():
    return {"status": "healthy"}

@app.post("/api/emails/scrape")
async def api_scrape_emails(request: ScrapeRequest):
    """
    Endpoint to trigger manual email scraping and summarization.
    """
    logger.info(f"Received API email scrape request for: {request.keyword}")
    
    imap_settings = None
    if request.email_server and request.email_user:
        imap_settings = {
            "server": request.email_server,
            "user": request.email_user,
            "password": request.email_password
        }
        
    try:
        summary = await scrape_and_summarize_emails(request.keyword, imap_settings)
        return {
            "keyword": request.keyword,
            "summary": summary
        }
    except Exception as e:
        logger.error(f"Error during API email scraping: {e}")
        raise HTTPException(status_code=500, detail=str(e))
