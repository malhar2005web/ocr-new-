# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parent

datas = [
    (str(SPEC_DIR / "model" / "my_model.onnx"), "anpr_offline/model"),
    (str(SPEC_DIR / "model" / "ch_PP-OCRv4_det_infer.onnx"), "anpr_offline/model"),
    (str(SPEC_DIR / "model" / "ch_PP-OCRv4_rec_infer.onnx"), "anpr_offline/model"),
]
datas += collect_data_files("rapidocr_onnxruntime", include_py_files=True)

binaries = []
binaries += collect_dynamic_libs("onnxruntime")

hiddenimports = [
    "anpr_offline",
    "anpr_offline.config",
    "anpr_offline.sqlite_db",
    "anpr_offline.engine",
    "anpr_offline.cli",
    "sqlite3",
    "cv2",
    "numpy",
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
    [str(SPEC_DIR / "cli.py")],
    pathex=[str(REPO_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "torch",
        "torchvision",
        "torchaudio",
        "ultralytics",
        "scipy",
        "pandas",
        "matplotlib",
        "fastapi",
        "uvicorn",
        "starlette",
        "pydantic",
        "tkinter",
        "pytest",
        "IPython",
        "jupyter",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PCS_ANPR",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
)
