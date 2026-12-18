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


def _resolve_asset(filename: str) -> str:
    candidates = [
        APP_ROOT / filename,
        APP_ROOT / "model" / filename,
        BUNDLE_ROOT / "anpr_offline" / "model" / filename,
        BUNDLE_ROOT / "model" / filename,
        BUNDLE_ROOT / filename,
        PACKAGE_DIR / "model" / filename,
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate.resolve())
    return str((PACKAGE_DIR / "model" / filename).resolve())


def _resolve_model_path() -> str:
    env_path = os.getenv("ANPR_MODEL_PATH", "").strip()
    if env_path:
        return str(Path(env_path).expanduser().resolve())
    return _resolve_asset("my_model.onnx")


class OfflineSettings:
    """Runtime configuration for standalone single-EXE offline Vehicle ANPR."""

    def __init__(self):
        self.MODEL_PATH: str = _resolve_model_path()
        self.OCR_DET_MODEL_PATH: str = _resolve_asset("ch_PP-OCRv4_det_infer.onnx")
        self.OCR_REC_MODEL_PATH: str = _resolve_asset("ch_PP-OCRv4_rec_infer.onnx")
        self.IMGSZ: int = int(os.getenv("ANPR_IMGSZ", "960"))
        self.CONF: float = float(os.getenv("ANPR_CONF", "0.20"))
        self.NMS_IOU: float = float(os.getenv("ANPR_NMS_IOU", "0.45"))
        self.SAVE_CROPS: bool = os.getenv("ANPR_SAVE_CROPS", "1").lower() in ("1", "true", "yes")
        self.CONCURRENCY: int = max(1, int(os.getenv("ANPR_CONCURRENCY", "1")))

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
    """Logs to file only so CLI / worker JSON stdout stays clean."""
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
