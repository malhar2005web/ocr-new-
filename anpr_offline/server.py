import base64
import multiprocessing
import os
import sys
import threading
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

# Ensure repository root is on sys.path when executed directly (`python anpr_offline/server.py`)
if not getattr(sys, "frozen", False):
    _pkg_parent = str(Path(__file__).resolve().parent.parent)
    if _pkg_parent not in sys.path:
        sys.path.insert(0, _pkg_parent)

from anpr_offline.config import logger, settings
from anpr_offline.engine import OfflineANPRService, anpr_service, clean_alnum, parse_indian_plate
from anpr_offline.sqlite_db import sqlite_db

ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tiff", ".tif"}


class VehicleReviewRequest(BaseModel):
    plate_index: int = 0
    plate_number: str
    formatted_plate: Optional[str] = None
    state_code: Optional[str] = None
    rto_code: Optional[str] = None
    series: Optional[str] = None
    number: Optional[str] = None
    plate_layout: Optional[str] = "two_line"
    verification_status: Optional[str] = "manually_verified"


def _open_browser_later(url: str) -> None:
    def _worker():
        import time

        time.sleep(1.0)
        try:
            webbrowser.open(url)
        except Exception as e:
            logger.warning(f"Could not auto-open browser: {e}")

    threading.Thread(target=_worker, daemon=True).start()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        anpr_service.warm_up()
        logger.info(f"PCS Vehicle ANPR Offline Service listening at http://{settings.HOST}:{settings.PORT}")
        if settings.AUTO_OPEN_BROWSER and "pytest" not in sys.modules:
            ui_host = "127.0.0.1" if settings.HOST in ("0.0.0.0", "::") else settings.HOST
            _open_browser_later(f"http://{ui_host}:{settings.PORT}")
    except Exception as e:
        logger.error(f"Startup model warm-up warning: {e}", exc_info=True)
    yield


app = FastAPI(
    title="PCS Vehicle ANPR Offline Service",
    version="1.0.0",
    description="Standalone 100% offline Vehicle Number Plate Recognition API with local SQLite persistence.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

router = APIRouter(prefix="/api/v1/vehicles", tags=["Vehicle ANPR Offline"])


@app.get("/", include_in_schema=False)
async def serve_offline_ui():
    index_path = settings.UI_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Offline UI bundle not found.")
    return FileResponse(path=str(index_path), media_type="text/html")


@app.get("/health", summary="Offline ANPR service health check")
async def health_check():
    return {
        "status": "ok",
        "mode": "offline",
        "model_path": settings.MODEL_PATH,
        "model_exists": os.path.exists(settings.MODEL_PATH),
        "yolo_loaded": anpr_service.detector.is_loaded(),
        "ocr_loaded": anpr_service.ocr_engine.is_loaded(),
        "db_path": str(sqlite_db.db_path),
    }


async def _handle_upload(file: UploadFile, debug: Optional[bool]) -> dict:
    ext = Path(file.filename or "image.jpg").suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported image format '{ext}'. Supported: {', '.join(sorted(ALLOWED_IMAGE_EXTS))}",
        )
    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Uploaded image file is empty.")
    try:
        return await anpr_service.process_image(
            image_bytes=image_bytes,
            filename=file.filename or "vehicle.jpg",
            save_crops=debug,
        )
    except FileNotFoundError as e:
        logger.error(f"Offline ANPR model missing: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Offline ANPR failed for {file.filename}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"ANPR detection failed: {str(e)}")


@router.post("/detect", summary="Upload vehicle photo and detect number plates")
async def detect_vehicle_plates(
    file: UploadFile = File(...),
    debug: Optional[bool] = Form(None),
):
    return await _handle_upload(file, debug)


@router.post("/upload", summary="Alias for /detect — upload vehicle photo and detect number plates")
async def upload_vehicle_photo(
    file: UploadFile = File(...),
    debug: Optional[bool] = Form(None),
):
    return await _handle_upload(file, debug)


@router.get("/plate/{plate_number}", summary="Search scan history by plate number")
async def get_vehicle_by_plate(
    plate_number: str,
    limit: int = Query(25, ge=1, le=100),
):
    records = sqlite_db.get_by_plate(plate_number, limit=limit)
    return {
        "success": True,
        "query_plate": plate_number.upper().strip(),
        "total": len(records),
        "records": [OfflineANPRService.format_api_response(r) for r in records],
    }


@router.get("", summary="List recent offline vehicle ANPR records")
async def list_vehicles(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
):
    res = sqlite_db.list_recognitions(page=page, limit=limit)
    return {
        "success": True,
        "total": res["total"],
        "page": res["page"],
        "limit": res["limit"],
        "records": [OfflineANPRService.format_api_response(r) for r in res["records"]],
    }


@router.get("/{sr_no}", summary="Get saved vehicle ANPR record by SR NO")
async def get_vehicle_by_sr_no(sr_no: int):
    rec = sqlite_db.get_by_sr_no(sr_no)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Vehicle record with SR NO '{sr_no}' not found.")
    return OfflineANPRService.format_api_response(rec)


@router.get("/{sr_no}/structured", summary="Get clean structured plate JSON + Base64 crop")
async def get_vehicle_structured_by_sr_no(sr_no: int):
    rec = sqlite_db.get_by_sr_no(sr_no)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Vehicle record with SR NO '{sr_no}' not found.")
    return OfflineANPRService.format_structured_response(rec)


@router.get("/{sr_no}/crop", summary="Preview cropped/preprocessed plate image")
async def get_vehicle_plate_crop(
    sr_no: int,
    plate_index: int = Query(0, ge=0),
    variant: str = Query("preprocessed", pattern="^(preprocessed|raw_crop)$"),
    format: str = Query("png", pattern="^(png|base64)$"),
):
    rec = sqlite_db.get_by_sr_no(sr_no)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Vehicle record with SR NO '{sr_no}' not found.")

    matched = next(
        (p for p in (rec.get("plates_records") or []) if int(p.get("plate_index", 0)) == plate_index),
        None,
    )
    if not matched:
        raise HTTPException(
            status_code=404,
            detail=f"Plate index {plate_index} not found for vehicle SR NO '{sr_no}'.",
        )

    img_path = matched.get("preprocessed_path") if variant == "preprocessed" else matched.get("crop_path")
    if not img_path or not os.path.exists(img_path):
        raise HTTPException(
            status_code=404,
            detail=f"Cropped plate image ({variant}) not saved or missing on disk.",
        )

    if format == "base64":
        with open(img_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        return {"sr_no": sr_no, "plate_index": plate_index, "variant": variant, "image_base64": b64}

    return FileResponse(path=img_path, media_type="image/png")


@router.get("/{sr_no}/original", summary="Preview original uploaded vehicle photo")
async def get_vehicle_original_image(sr_no: int):
    rec = sqlite_db.get_by_sr_no(sr_no)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Vehicle record with SR NO '{sr_no}' not found.")
    img_path = rec.get("original_image_path")
    if not img_path or not os.path.exists(img_path):
        raise HTTPException(status_code=404, detail="Original vehicle image not found on disk.")
    return FileResponse(path=img_path)


@router.post("/{sr_no}/review", summary="Manually review and update plate fields")
async def submit_vehicle_review(sr_no: int, payload: VehicleReviewRequest):
    existing = sqlite_db.get_by_sr_no(sr_no)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Vehicle record with SR NO '{sr_no}' not found.")

    old_plate = ""
    for p in existing.get("plates_records") or []:
        if int(p.get("plate_index", 0)) == payload.plate_index:
            old_plate = clean_alnum(p.get("plate_number") or "")
            break

    clean_plate = clean_alnum(payload.plate_number)
    comp_parts = [
        clean_alnum(payload.state_code or ""),
        clean_alnum(payload.rto_code or ""),
        clean_alnum(payload.series or ""),
        clean_alnum(payload.number or ""),
    ]
    comp_joined = "".join(p for p in comp_parts if p)

    if comp_joined and comp_joined != clean_plate and (not clean_plate or clean_plate == old_plate):
        clean_plate = comp_joined
        fmt_plate = " ".join(p for p in comp_parts if p)
    else:
        fmt_plate = ""

    if not clean_plate:
        raise HTTPException(status_code=400, detail="plate_number cannot be empty.")

    parsed = parse_indian_plate(clean_plate)
    if not fmt_plate:
        in_fmt = (payload.formatted_plate or "").strip().upper()
        if in_fmt and clean_alnum(in_fmt) == clean_plate and clean_alnum(in_fmt) != old_plate:
            fmt_plate = in_fmt
        else:
            fmt_plate = parsed.get("formatted_plate") or (
                " ".join(p for p in comp_parts if p) if comp_joined == clean_plate else clean_plate
            )

    ver_status = (payload.verification_status or "manually_verified").strip()
    rec_status = "needs_review" if ver_status in ("needs_review", "uncertain") else "completed"

    updated = sqlite_db.update_plate_review(
        sr_no=sr_no,
        plate_index=payload.plate_index,
        updates={
            "plate_number": clean_plate,
            "formatted_plate": fmt_plate,
            "state_code": clean_alnum(payload.state_code or "") or parsed.get("state_code"),
            "rto_code": clean_alnum(payload.rto_code or "") or parsed.get("rto_code"),
            "series": clean_alnum(payload.series or "") or parsed.get("series"),
            "number": clean_alnum(payload.number or "") or parsed.get("number"),
            "plate_layout": payload.plate_layout or "two_line",
            "verification_status": ver_status,
            "engine_used": "manual_review",
            "record_status": rec_status,
        },
    )
    return OfflineANPRService.format_api_response(updated)


app.include_router(router)


def main() -> None:
    import uvicorn

    # `log_config=None` avoids uvicorn's DefaultFormatter calling sys.stdout.isatty() in frozen EXEs
    uvicorn.run(
        app,
        host=settings.HOST,
        port=settings.PORT,
        workers=1,
        log_config=None,
    )


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
