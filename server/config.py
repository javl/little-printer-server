import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./data-dev.sqlite")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "dev-secret-change-in-production")
    EMAIL_PEPPER: str = os.getenv("EMAIL_PEPPER", "dev-pepper-change-in-production")
    PRINTER_OFFLINE_CUTOFF_SECONDS: int = 60
    DEBUG: bool = os.getenv("DEBUG", "false").lower() == "true"


settings = Settings()
