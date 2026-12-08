import os
from pathlib import Path
from typing import Optional
from pydantic_settings import BaseSettings

BASE_DIR = Path(__file__).resolve().parent.parent.parent
PROJECT_ROOT = BASE_DIR.parent
DEFAULT_STORAGE = str((BASE_DIR / "storage" / "uploads").resolve())
DEFAULT_ANPR_STORAGE = str((PROJECT_ROOT / "storage" / "vehicles").resolve())
DEFAULT_YOLO_CONFIG_DIR = str((PROJECT_ROOT / "storage" / ".ultralytics").resolve())

def _resolve_default_model_path() -> str:
    candidates = [
        PROJECT_ROOT / "my_model" / "my_model.pt",
        PROJECT_ROOT / "my_model.pt",
        BASE_DIR / "my_model" / "my_model.pt",
        BASE_DIR / "my_model.pt",
    ]
    for c in candidates:
        if c.exists():
            return str(c.resolve())
    return str((PROJECT_ROOT / "my_model" / "my_model.pt").resolve())

class Settings(BaseSettings):
    APP_NAME: str = "PCS Universal Document Intelligence"
    APP_VERSION: str = "2.0.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # Storage: Absolute path within workspace
    STORAGE_DIR: str = DEFAULT_STORAGE

    # Vehicle ANPR Configuration (isolated from invoice pipeline)
    ANPR_STORAGE_DIR: str = DEFAULT_ANPR_STORAGE
    ANPR_MODEL_PATH: str = _resolve_default_model_path()
    ANPR_IMGSZ: int = 960
    ANPR_CONF: float = 0.20
    ANPR_DEBUG_SAVE: bool = True
    ANPR_CONCURRENCY: int = 1
    YOLO_CONFIG_DIR: str = DEFAULT_YOLO_CONFIG_DIR

    # Database
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/ocr_db"

    # OCR configuration
    TESSERACT_CMD: Optional[str] = None

    # LLM configuration (free tier: Google Gemini 3.5 Flash Lite / 3.8 Flash)
    LLM_PROVIDER: str = "gemini"
    LLM_MODEL: str = "gemini-3.5-flash-lite"
    LLM_API_KEY: Optional[str] = None

    # Verification threshold
    MAX_RECOVERY_ATTEMPTS: int = 2

    class Config:
        env_file = str(BASE_DIR / ".env")
        env_file_encoding = "utf-8"
        extra = "allow"

settings = Settings()

# Ensure absolute storage and ultralytics config directories exist safely
try:
    os.makedirs(settings.STORAGE_DIR, exist_ok=True)
    os.makedirs(settings.ANPR_STORAGE_DIR, exist_ok=True)
    os.makedirs(settings.YOLO_CONFIG_DIR, exist_ok=True)
    os.environ.setdefault("YOLO_CONFIG_DIR", settings.YOLO_CONFIG_DIR)
except Exception:
    pass
