import ctypes
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

from anpr_offline.config import logger, settings


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def get_system_ram_gb() -> float:
    """Returns physical system RAM in GiB on Windows (0.0 on failure)."""
    try:
        stat = _MemoryStatusEx()
        stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return round(float(stat.ullTotalPhys) / (1024.0 ** 3), 2)
    except Exception:
        pass
    return 0.0


def _no_proxy_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def find_ollama_exe() -> Optional[str]:
    """Finds an existing Ollama installation without triggering any install."""
    in_path = shutil.which("ollama")
    if in_path:
        return in_path

    local_app = Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    prog_files = Path(os.getenv("ProgramFiles", r"C:\Program Files"))
    candidates = [
        local_app / "Programs" / "Ollama" / "ollama.exe",
        prog_files / "Ollama" / "ollama.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def find_ollama_app_exe() -> Optional[str]:
    local_app = Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    app_exe = local_app / "Programs" / "Ollama" / "ollama app.exe"
    return str(app_exe) if app_exe.exists() else None


def is_ollama_responding(timeout: float = 0.5) -> bool:
    try:
        opener = _no_proxy_opener()
        req = urllib.request.Request(f"{settings.OLLAMA_URL}/api/tags", method="GET")
        with opener.open(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def ensure_ollama_running(ollama_exe: Optional[str] = None) -> bool:
    """Starts existing Ollama server if installed on disk but not running yet."""
    if is_ollama_responding():
        return True

    app_exe = find_ollama_app_exe()
    exe = ollama_exe or find_ollama_exe()
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    try:
        if app_exe:
            subprocess.Popen([app_exe], creationflags=creationflags)
        elif exe:
            subprocess.Popen([exe, "serve"], creationflags=creationflags)
        else:
            return False
    except Exception as e:
        logger.warning(f"Failed to launch existing Ollama binary: {e}")
        return False

    for _ in range(16):
        time.sleep(0.5)
        if is_ollama_responding(timeout=0.5):
            return True
    return False


class LocalLLMManager:
    """
    Non-blocking, RAM-aware manager for local Ollama + Qwen3-VL-2B fallback.
    Handles already-installed Ollama cleanly without re-downloading.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._running = False
        self._state: Dict[str, Any] = {
            "state": "idle",  # idle | checking | installing_ollama | pulling_model | ready | skipped | error
            "message": "Not checked yet",
            "ollama_installed": False,
            "ollama_running": False,
            "model_ready": False,
            "model_name": settings.LOCAL_LLM_MODEL,
            "ram_gb": get_system_ram_gb(),
        }

    def get_status(self) -> Dict[str, Any]:
        from anpr_offline.engine import OfflineRapidOCREngine

        with self._lock:
            snap = dict(self._state)
        installed_exe = find_ollama_exe()
        running = is_ollama_responding(timeout=0.35)
        avail_model = OfflineRapidOCREngine.get_available_ollama_model() if running else None
        snap["ollama_installed"] = bool(installed_exe or running)
        snap["ollama_running"] = running
        snap["model_ready"] = bool(avail_model)
        if avail_model:
            snap["model_name"] = avail_model
            snap["state"] = "ready"
            snap["message"] = f"Offline AI ready ({avail_model})"
        return snap

    def _set_state(self, state: str, message: str, **extra: Any) -> None:
        with self._lock:
            self._state["state"] = state
            self._state["message"] = message
            for k, v in extra.items():
                self._state[k] = v

    @staticmethod
    def _has_internet(timeout: float = 2.5) -> bool:
        try:
            opener = _no_proxy_opener()
            req = urllib.request.Request("https://ollama.com", method="HEAD")
            with opener.open(req, timeout=timeout) as resp:
                return resp.status < 500
        except Exception:
            return False

    def _pull_model_via_api(self, model_name: str) -> bool:
        self._set_state("pulling_model", f"Downloading {model_name} (one-time)...")
        payload = json.dumps({"model": model_name, "stream": False}).encode("utf-8")
        opener = _no_proxy_opener()
        req = urllib.request.Request(
            f"{settings.OLLAMA_URL}/api/pull",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req, timeout=1800) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
        return "success" in raw.lower() or is_ollama_responding()

    def _install_ollama_silent(self) -> Optional[str]:
        self._set_state("installing_ollama", "Downloading Ollama installer...")
        installer_path = Path(tempfile.gettempdir()) / "OllamaSetup.exe"
        try:
            opener = _no_proxy_opener()
            with opener.open("https://ollama.com/download/OllamaSetup.exe", timeout=120) as resp:
                with open(installer_path, "wb") as f:
                    shutil.copyfileobj(resp, f)
            self._set_state("installing_ollama", "Installing Ollama silently...")
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            subprocess.run(
                [str(installer_path), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"],
                check=True,
                creationflags=creationflags,
                timeout=300,
            )
        finally:
            try:
                if installer_path.exists():
                    installer_path.unlink()
            except Exception:
                pass
        return find_ollama_exe()

    def ensure_ready_sync(self, force: bool = False) -> Dict[str, Any]:
        """
        Ensures Ollama + local Vision LLM are ready if system meets RAM & network requirements.
        Safe when Ollama is already installed or when internet is off.
        """
        from anpr_offline.engine import OfflineRapidOCREngine

        with self._lock:
            if self._running:
                return dict(self._state)
            self._running = True

        try:
            self._set_state("checking", "Checking local Ollama & AI model...")
            ram_gb = get_system_ram_gb()

            if not settings.LOCAL_LLM_ENABLED and not force:
                self._set_state("skipped", "Local AI disabled (ANPR_LOCAL_LLM=0)", ram_gb=ram_gb)
                return self.get_status()

            if not settings.AUTO_SETUP_LLM and not force:
                # Still attach if user already has Ollama + model running
                status = self.get_status()
                if not status["model_ready"]:
                    self._set_state("skipped", "Auto-setup disabled (ANPR_AUTO_SETUP_LLM=0)", ram_gb=ram_gb)
                return self.get_status()

            # 1. Check if Ollama is ALREADY installed / running
            ollama_exe = find_ollama_exe()
            if is_ollama_responding() or ollama_exe:
                ensure_ollama_running(ollama_exe)
                existing_model = OfflineRapidOCREngine.get_available_ollama_model()
                if existing_model:
                    self._set_state(
                        "ready",
                        f"Offline AI ready ({existing_model})",
                        ollama_installed=True,
                        ollama_running=True,
                        model_ready=True,
                        model_name=existing_model,
                    )
                    return self.get_status()

            # 2. Check RAM before downloading large VLM weights (skip low-RAM 4GB PCs unless forced)
            if not force and ram_gb > 0 and ram_gb < settings.MIN_LLM_RAM_GB:
                self._set_state(
                    "skipped",
                    f"Fast OCR active (PC RAM {ram_gb} GB < {settings.MIN_LLM_RAM_GB} GB for local VLM)",
                    ram_gb=ram_gb,
                )
                return self.get_status()

            # 3. Need internet ONLY if installing Ollama or pulling missing model
            if not self._has_internet():
                self._set_state(
                    "skipped",
                    "Offline mode: Ollama/model not cached yet (Fast OCR active)",
                    ram_gb=ram_gb,
                )
                return self.get_status()

            # 4. Install Ollama ONLY if not already installed
            if not ollama_exe and not is_ollama_responding():
                ollama_exe = self._install_ollama_silent()

            if not ensure_ollama_running(ollama_exe):
                self._set_state("error", "Could not start Ollama local server.")
                return self.get_status()

            # 5. Pull ONLY if model is not already present
            if not OfflineRapidOCREngine.get_available_ollama_model():
                self._pull_model_via_api(settings.LOCAL_LLM_MODEL)

            final_model = OfflineRapidOCREngine.get_available_ollama_model()
            if final_model:
                self._set_state(
                    "ready",
                    f"Offline AI ready ({final_model})",
                    ollama_installed=True,
                    ollama_running=True,
                    model_ready=True,
                    model_name=final_model,
                )
            else:
                self._set_state("error", f"Model {settings.LOCAL_LLM_MODEL} did not finish pulling.")
            return self.get_status()
        except Exception as e:
            logger.warning(f"Local LLM auto-setup notice: {e}")
            self._set_state("error", f"Setup skipped: {e}")
            return self.get_status()
        finally:
            with self._lock:
                self._running = False

    def start_background_setup(self, force: bool = False) -> bool:
        with self._lock:
            if self._running:
                return False
        threading.Thread(target=self.ensure_ready_sync, args=(force,), daemon=True).start()
        return True


local_llm_manager = LocalLLMManager()
