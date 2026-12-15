# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parent

datas = [
    (str(REPO_ROOT / "my_model" / "my_model.pt"), "my_model"),
    (str(SPEC_DIR / "ui"), "anpr_offline/ui"),
]
datas += collect_data_files("rapidocr_onnxruntime", include_py_files=True)
datas += collect_data_files("ultralytics")

binaries = []
binaries += collect_dynamic_libs("onnxruntime")

hiddenimports = [
    "anpr_offline",
    "anpr_offline.config",
    "anpr_offline.sqlite_db",
    "anpr_offline.engine",
    "anpr_offline.server",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "multipart",
    "python_multipart",
    "sqlite3",
    "cv2",
    "onnxruntime",
    "rapidocr_onnxruntime",
    "pyclipper",
    "six",
    "shapely",
    "shapely.geometry",
    "yaml",
    "PIL",
]
hiddenimports += collect_submodules("anpr_offline")
hiddenimports += collect_submodules("rapidocr_onnxruntime")

a = Analysis(
    [str(SPEC_DIR / "server.py")],
    pathex=[str(REPO_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "IPython", "jupyter"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PCS_ANPR_Service",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="PCS_ANPR_Service",
)
