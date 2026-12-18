import logging
import os
import sys
from pathlib import Path


def _get_app_root() -> Path:
    """Directory alongside the .exe (when frozen) or package directory (from source)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _get_bundle_root() -> Path:
    """Bundled assets root (_MEIPASS for --onefile frozen EXE, otherwise package root)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS).resolve()
    return _get_app_root()


APP_ROOT = _get_app_root()
BUNDLE_ROOT = _get_bundle_root()
PACKAGE_DIR = Path(__file__).resolve().parent


def _resolve_model_path() -> str:
    env_path = os.getenv("ANPR_MODEL_PATH", "").strip()
    if env_path:
        return str(Path(env_path).expanduser().resolve())

    candidates = [
        APP_ROOT / "my_model.onnx",
        APP_ROOT / "model" / "my_model.onnx",
        BUNDLE_ROOT / "anpr_offline" / "model" / "my_model.onnx",
        BUNDLE_ROOT / "model" / "my_model.onnx",
        BUNDLE_ROOT / "my_model.onnx",
        PACKAGE_DIR / "model" / "my_model.onnx",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate.resolve())
    return str((PACKAGE_DIR / "model" / "my_model.onnx").resolve())


class OfflineSettings:
    """Runtime configuration for standalone single-EXE offline Vehicle ANPR."""

    def __init__(self):
        self.MODEL_PATH: str = _resolve_model_path()
        self.IMGSZ: int = int(os.getenv("ANPR_IMGSZ", "960"))
        self.CONF: float = float(os.getenv("ANPR_CONF", "0.20"))
        self.NMS_IOU: float = float(os.getenv("ANPR_NMS_IOU", "0.45"))
        self.SAVE_CROPS: bool = os.getenv("ANPR_SAVE_CROPS", "1").lower() in ("1", "true", "yes")
        self.CONCURRENCY: int = max(1, int(os.getenv("ANPR_CONCURRENCY", "1")))

        # Optional Local Vision LLM fallback via Ollama (100% offline, zero internet)
        self.OLLAMA_URL: str = os.getenv("ANPR_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
        self.LOCAL_LLM_ENABLED: bool = os.getenv("ANPR_LOCAL_LLM", "1").lower() in ("1", "true", "yes")
        self.AUTO_SETUP_LLM: bool = os.getenv("ANPR_AUTO_SETUP_LLM", "1").lower() in ("1", "true", "yes")
        self.MIN_LLM_RAM_GB: float = float(os.getenv("ANPR_MIN_LLM_RAM_GB", "7.0"))
        self.LOCAL_LLM_MODEL: str = os.getenv("ANPR_LOCAL_LLM_MODEL", "qwen3-vl:2b").strip()
        self.LOCAL_LLM_TIMEOUT: float = float(os.getenv("ANPR_LOCAL_LLM_TIMEOUT", "15.0"))

        data_dir_env = os.getenv("ANPR_DATA_DIR", "").strip()
        if data_dir_env:
            self.DATA_DIR: Path = Path(data_dir_env).expanduser().resolve()
        else:
            preferred = APP_ROOT / "anpr_data"
            if self._is_dir_writable(APP_ROOT):
                self.DATA_DIR = preferred
            else:
                local_app = Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
                self.DATA_DIR = (local_app / "PCS_ANPR" / "anpr_data").resolve()
        self.DB_PATH: Path = Path(os.getenv("ANPR_DB_PATH", str(self.DATA_DIR / "vehicles_offline.db"))).resolve()
        self.STORAGE_DIR: Path = self.DATA_DIR / "storage"
        self.LOG_FILE: Path = self.DATA_DIR / "anpr_service.log"
        self.ensure_dirs()

    @staticmethod
    def _is_dir_writable(directory: Path) -> bool:
        try:
            directory.mkdir(parents=True, exist_ok=True)
            probe = directory / f".write_test_{os.getpid()}"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return True
        except Exception:
            return False

    def set_db_path(self, db_path: str) -> None:
        self.DB_PATH = Path(db_path).expanduser().resolve()
        self.DATA_DIR = self.DB_PATH.parent
        self.STORAGE_DIR = self.DATA_DIR / "storage"
        self.LOG_FILE = self.DATA_DIR / "anpr_service.log"
        self.ensure_dirs()

    def ensure_dirs(self) -> None:
        self.DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        for sub in ("originals", "crops", "preprocessed"):
            (self.STORAGE_DIR / sub).mkdir(parents=True, exist_ok=True)


settings = OfflineSettings()


def setup_logging() -> logging.Logger:
    """
    Logs to file (and stderr, NEVER stdout) so CLI / worker JSON stdout stays clean.
    """
    logger = logging.getLogger("anpr_offline")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")

    try:
        fh = logging.FileHandler(str(settings.LOG_FILE), encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except Exception:
        pass

    return logger


logger = setup_logging()
