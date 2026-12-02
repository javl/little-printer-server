import os
from dotenv import load_dotenv

load_dotenv()

VERSION = "1.3.4"

DEFAULT_SECRET_KEY = "dev-secret-change-in-production"


class Settings:
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./data-dev.sqlite")
    SECRET_KEY: str = os.getenv("SECRET_KEY", DEFAULT_SECRET_KEY)
    PRINTER_OFFLINE_CUTOFF_SECONDS: int = 60
    DEBUG: bool = os.getenv("DEBUG", "false").lower() == "true"
    ESP_FIRMWARE_MANIFEST_URL: str = os.getenv("ESP_FIRMWARE_MANIFEST_URL", "")


settings = Settings()
