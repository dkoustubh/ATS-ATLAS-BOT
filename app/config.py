import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

# Derive project root from this file's location: app/config.py -> project root
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

class Settings(BaseSettings):
    database_url: str = Field("postgresql://localhost/atlas_rfq", validation_alias="DATABASE_URL")
    telegram_bot_token: str = Field("", validation_alias="TELEGRAM_BOT_TOKEN")
    ollama_lan_url: str = Field("http://192.168.11.165:11434", validation_alias="OLLAMA_LAN_URL")
    ollama_wan_url: str = Field("https://ollama.koustubhdeodhar.in", validation_alias="OLLAMA_WAN_URL")
    nas_username: str = Field("atlas", validation_alias="NAS_USERNAME")
    nas_password: str = Field("Atsit123*", validation_alias="NAS_PASSWORD")
    nas_lan_url: str = Field("https://192.168.11.153:5001", validation_alias="NAS_LAN_URL")
    nas_wan_url: str = Field("https://office.koustubhdeodhar.in", validation_alias="NAS_WAN_URL")
    employee_details_path: str = Field(
        os.path.join(PROJECT_ROOT, "EmpoyeeDetails.xlsx"),
        validation_alias="EMPLOYEE_DETAILS_PATH"
    )
    local_chat_cache_dir: str = Field(
        os.path.join(PROJECT_ROOT, "chat_cache"),
        validation_alias="LOCAL_CHAT_CACHE_DIR"
    )
    local_agents_dir: str = Field(
        os.path.join(PROJECT_ROOT, "Agents"),
        validation_alias="LOCAL_AGENTS_DIR"
    )

    model_config = SettingsConfigDict(
        env_file=os.path.join(PROJECT_ROOT, ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()

