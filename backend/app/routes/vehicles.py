import os
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.core.logging import logger
from app.db.database import db
from app.services.anpr.parser import clean_alnum, parse_indian_plate
from app.services.anpr.service import ANPRService, anpr_service

router = APIRouter(prefix="/vehicles", tags=["Vehicle ANPR"])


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

ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tiff", ".tif"}


@router.post("/detect", summary="Detect and recognize vehicle number plates from photo")
async def detect_vehicle_plates(
    file: UploadFile = File(...),
    debug: Optional[bool] = Form(None),
):
    """
    Runs isolated ANPR pipeline:
    Vehicle Image -> YOLO26n-OBB (imgsz=960, conf=0.20) -> OBB Crop & Deskew ->
    OpenCV Crisp Zoom -> RapidOCR (+ Gemini fallback) -> PostgreSQL -> Clean JSON.
    """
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
            save_debug_images=debug,
        )
    except FileNotFoundError as e:
        logger.error(f"ANPR model configuration error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"ANPR detection failed for {file.filename}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"ANPR detection failed: {str(e)}")


@router.get("/plate/{plate_number}", summary="Search latest-first scan history by registration number")
async def get_vehicle_by_plate(
    plate_number: str,
    limit: int = Query(25, ge=1, le=100),
):
    """Returns latest-first recognition history matching the given registration number."""
    records = await db.get_vehicles_by_plate(plate_number, limit=limit)
    formatted = [ANPRService.format_api_response(r) for r in records]
    return {
        "success": True,
        "query_plate": plate_number.upper().strip(),
        "total": len(formatted),
        "records": formatted,
    }


@router.get("", summary="List recent vehicle ANPR recognition records")
async def list_vehicles(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
):
    res = await db.list_vehicle_recognitions(page=page, limit=limit)
    return {
        "success": True,
        "total": res["total"],
        "page": res["page"],
        "limit": res["limit"],
        "records": [ANPRService.format_api_response(r) for r in res["records"]],
    }


@router.get("/{sr_no}", summary="Get saved vehicle ANPR recognition record by SR NO")
async def get_vehicle_by_sr_no(sr_no: int):
    rec = await db.get_vehicle_by_sr_no(sr_no)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Vehicle record with SR NO '{sr_no}' not found.")
    return ANPRService.format_api_response(rec)


@router.get("/{sr_no}/structured", summary="Get clean structured vehicle number JSON only by SR NO")
async def get_vehicle_structured_by_sr_no(sr_no: int):
    """Returns minimal JSON containing solely plate_number and formatted_plate."""
    rec = await db.get_vehicle_by_sr_no(sr_no)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Vehicle record with SR NO '{sr_no}' not found.")
    return ANPRService.format_structured_response(rec)


@router.get("/{sr_no}/crop", summary="Preview cropped or preprocessed plate image for SR NO")
async def get_vehicle_plate_crop(
    sr_no: int,
    plate_index: int = Query(0, ge=0),
    variant: str = Query("preprocessed", pattern="^(preprocessed|raw_crop)$"),
    format: str = Query("png", pattern="^(png|base64)$"),
):
    """Serves the saved zoomed/preprocessed or raw OBB crop image as PNG or Base64 JSON."""
    import base64

    rec = await db.get_vehicle_by_sr_no(sr_no)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Vehicle record with SR NO '{sr_no}' not found.")

    plates = rec.get("plates_records") or []
    matched = None
    for p in plates:
        if int(p.get("plate_index", 0)) == plate_index:
            matched = p
            break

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


@router.get("/{sr_no}/original", summary="Preview original uploaded vehicle image for SR NO")
async def get_vehicle_original_image(sr_no: int):
    """Serves the original uploaded vehicle photograph for UI inspection."""
    rec = await db.get_vehicle_by_sr_no(sr_no)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Vehicle record with SR NO '{sr_no}' not found.")

    img_path = rec.get("original_image_path")
    if not img_path or not os.path.exists(img_path):
        raise HTTPException(status_code=404, detail="Original vehicle image not found on disk.")

    return FileResponse(path=img_path)


@router.post("/{sr_no}/review", summary="Manually review and update vehicle plate fields")
async def submit_vehicle_review(sr_no: int, payload: VehicleReviewRequest):
    """
    Allows manual correction and approval of extracted vehicle registration fields
    when a record is flagged for Review Needed. Supports editing either top Plate Number
    or individual component boxes (State/RTO/Series/Number).
    """
    existing = await db.get_vehicle_by_sr_no(sr_no)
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

    # If user edited component boxes while leaving plate_number unchanged, rebuild plate_number from components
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
            fmt_plate = parsed.get("formatted_plate") or (" ".join(p for p in comp_parts if p) if comp_joined == clean_plate else clean_plate)

    st_code = clean_alnum(payload.state_code or "") or parsed.get("state_code")
    rto_code = clean_alnum(payload.rto_code or "") or parsed.get("rto_code")
    series = clean_alnum(payload.series or "") or parsed.get("series")
    number = clean_alnum(payload.number or "") or parsed.get("number")
    ver_status = (payload.verification_status or "manually_verified").strip()
    rec_status = "needs_review" if ver_status in ("needs_review", "uncertain") else "completed"

    updated = await db.update_vehicle_plate_review(
        sr_no=sr_no,
        plate_index=payload.plate_index,
        updates={
            "plate_number": clean_plate,
            "formatted_plate": fmt_plate,
            "state_code": st_code,
            "rto_code": rto_code,
            "series": series,
            "number": number,
            "plate_layout": payload.plate_layout or "two_line",
            "verification_status": ver_status,
            "engine_used": "manual_review",
            "record_status": rec_status,
        },
    )
    return ANPRService.format_api_response(updated)
