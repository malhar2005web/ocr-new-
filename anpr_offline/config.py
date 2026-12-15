import logging
import os
import sys
from pathlib import Path


def _get_app_root() -> Path:
    """Writable directory alongside the .exe (when frozen) or package directory (from source)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _get_bundle_root() -> Path:
    """Read-only bundled assets root (_MEIPASS when frozen, otherwise app root)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS).resolve()
    return _get_app_root()


APP_ROOT = _get_app_root()
BUNDLE_ROOT = _get_bundle_root()
REPO_ROOT = Path(__file__).resolve().parent.parent


def _resolve_model_path() -> str:
    env_path = os.getenv("ANPR_MODEL_PATH", "").strip()
    if env_path:
        return str(Path(env_path).expanduser().resolve())

    candidates = [
        APP_ROOT / "my_model" / "my_model.pt",
        APP_ROOT / "my_model.pt",
        BUNDLE_ROOT / "my_model" / "my_model.pt",
        BUNDLE_ROOT / "my_model.pt",
        REPO_ROOT / "my_model" / "my_model.pt",
        REPO_ROOT / "my_model.pt",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate.resolve())
    return str((APP_ROOT / "my_model" / "my_model.pt").resolve())


def _resolve_ui_dir() -> Path:
    candidates = [
        APP_ROOT / "ui",
        BUNDLE_ROOT / "anpr_offline" / "ui",
        BUNDLE_ROOT / "ui",
        Path(__file__).resolve().parent / "ui",
    ]
    for candidate in candidates:
        if (candidate / "index.html").exists():
            return candidate.resolve()
    return (Path(__file__).resolve().parent / "ui").resolve()


class OfflineSettings:
    """Runtime configuration for the standalone offline Vehicle ANPR service."""

    def __init__(self):
        self.HOST: str = os.getenv("ANPR_HOST", "127.0.0.1")
        self.PORT: int = int(os.getenv("ANPR_PORT", "8050"))
        self.MODEL_PATH: str = _resolve_model_path()
        self.UI_DIR: Path = _resolve_ui_dir()
        self.AUTO_OPEN_BROWSER: bool = (
            os.getenv("ANPR_NO_BROWSER", "0").lower() not in ("1", "true", "yes")
            and "--no-browser" not in sys.argv
        )
        self.IMGSZ: int = int(os.getenv("ANPR_IMGSZ", "960"))
        self.CONF: float = float(os.getenv("ANPR_CONF", "0.20"))
        self.SAVE_CROPS: bool = os.getenv("ANPR_SAVE_CROPS", "1").lower() in ("1", "true", "yes")
        self.CONCURRENCY: int = max(1, int(os.getenv("ANPR_CONCURRENCY", "1")))

        data_dir_env = os.getenv("ANPR_DATA_DIR", "").strip()
        self.DATA_DIR: Path = Path(data_dir_env).expanduser().resolve() if data_dir_env else (APP_ROOT / "anpr_data")
        self.DB_PATH: Path = Path(os.getenv("ANPR_DB_PATH", str(self.DATA_DIR / "vehicles_offline.db"))).resolve()
        self.STORAGE_DIR: Path = self.DATA_DIR / "storage"
        self.YOLO_CONFIG_DIR: Path = self.DATA_DIR / ".ultralytics"
        self.LOG_FILE: Path = self.DATA_DIR / "anpr_service.log"

        self.ensure_dirs()
        # Force Ultralytics offline mode and local config cache before ultralytics is imported
        os.environ["YOLO_CONFIG_DIR"] = str(self.YOLO_CONFIG_DIR)
        os.environ["YOLO_OFFLINE"] = "true"
        os.environ["ULTRALYTICS_OFFLINE"] = "true"

    def ensure_dirs(self) -> None:
        self.DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        for sub in ("originals", "crops", "preprocessed"):
            (self.STORAGE_DIR / sub).mkdir(parents=True, exist_ok=True)
        self.YOLO_CONFIG_DIR.mkdir(parents=True, exist_ok=True)


settings = OfflineSettings()


def setup_logging() -> logging.Logger:
    """Configures file + console logging safely even under PyInstaller."""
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

    if sys.stdout is not None:
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        logger.addHandler(sh)

    return logger


logger = setup_logging()
