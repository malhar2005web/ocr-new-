import argparse
import base64
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

# Ensure repository root is on sys.path when executed directly (`py anpr_offline/cli.py`)
if not getattr(sys, "frozen", False):
    _pkg_parent = str(Path(__file__).resolve().parent.parent)
    if _pkg_parent not in sys.path:
        sys.path.insert(0, _pkg_parent)

from anpr_offline.config import logger, settings
from anpr_offline.engine import OfflineANPRService, anpr_service, clean_alnum, parse_indian_plate
from anpr_offline.local_llm_setup import local_llm_manager
from anpr_offline.sqlite_db import sqlite_db

ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tiff", ".tif"}


def _apply_db_override(db_path: Optional[str]) -> None:
    if db_path and str(db_path).strip():
        settings.set_db_path(db_path)
        sqlite_db.reconfigure(settings.DB_PATH)


def _handle_detect_file(
    image_path: str,
    structured: bool = False,
    with_crop: bool = False,
    save_crops: bool = True,
) -> Dict[str, Any]:
    path = Path(image_path).expanduser().resolve()
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Vehicle image file not found: {path}")

    ext = path.suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        raise ValueError(
            f"Unsupported image format '{ext}'. Supported: {', '.join(sorted(ALLOWED_IMAGE_EXTS))}"
        )

    image_bytes = path.read_bytes()
    if not image_bytes:
        raise ValueError(f"Vehicle image file is empty: {path}")

    resp = anpr_service.process_image_sync(
        image_bytes=image_bytes,
        filename=path.name,
        save_crops=save_crops,
        include_crop_base64=with_crop and not structured,
    )
    if structured:
        rec = sqlite_db.get_by_sr_no(int(resp["sr_no"]))
        out = OfflineANPRService.format_structured_response(rec)
        out["success"] = True
        return out
    return resp


def _handle_detect_bytes(
    image_b64: str,
    filename: str = "vehicle.jpg",
    structured: bool = False,
    with_crop: bool = True,
    save_crops: bool = True,
) -> Dict[str, Any]:
    if not image_b64:
        raise ValueError("image_base64 is empty.")
    image_bytes = base64.b64decode(image_b64)
    if not image_bytes:
        raise ValueError("Decoded image bytes are empty.")

    resp = anpr_service.process_image_sync(
        image_bytes=image_bytes,
        filename=filename or "vehicle.jpg",
        save_crops=save_crops,
        include_crop_base64=with_crop and not structured,
    )
    if structured:
        rec = sqlite_db.get_by_sr_no(int(resp["sr_no"]))
        out = OfflineANPRService.format_structured_response(rec)
        out["success"] = True
        return out
    return resp


def _handle_get(sr_no: int, structured: bool = False, with_crop: bool = True) -> Dict[str, Any]:
    rec = sqlite_db.get_by_sr_no(int(sr_no))
    if not rec:
        raise KeyError(f"Vehicle record with SR NO '{sr_no}' not found.")
    if structured:
        out = OfflineANPRService.format_structured_response(rec)
        out["success"] = True
        return out
    resp = OfflineANPRService.format_api_response(rec)
    if with_crop:
        resp["cropped_image_base64"] = OfflineANPRService.extract_crop_base64(rec)
    return resp


def _handle_search(plate_number: str, limit: int = 25) -> Dict[str, Any]:
    records = sqlite_db.get_by_plate(plate_number, limit=limit)
    return {
        "success": True,
        "query_plate": (plate_number or "").upper().strip(),
        "total": len(records),
        "records": [OfflineANPRService.format_api_response(r) for r in records],
    }


def _handle_list(page: int = 1, limit: int = 25) -> Dict[str, Any]:
    res = sqlite_db.list_recognitions(page=page, limit=limit)
    return {
        "success": True,
        "total": res["total"],
        "page": res["page"],
        "limit": res["limit"],
        "records": [OfflineANPRService.format_api_response(r) for r in res["records"]],
    }


def _handle_review(
    sr_no: int,
    plate_number: str,
    plate_index: int = 0,
    formatted_plate: Optional[str] = None,
    state_code: Optional[str] = None,
    rto_code: Optional[str] = None,
    series: Optional[str] = None,
    number: Optional[str] = None,
    plate_layout: str = "two_line",
    verification_status: str = "manually_verified",
    with_crop: bool = True,
) -> Dict[str, Any]:
    existing = sqlite_db.get_by_sr_no(int(sr_no))
    if not existing:
        raise KeyError(f"Vehicle record with SR NO '{sr_no}' not found.")

    old_plate = ""
    for p in existing.get("plates_records") or []:
        if int(p.get("plate_index", 0)) == int(plate_index):
            old_plate = clean_alnum(p.get("plate_number") or "")
            break

    clean_plate = clean_alnum(plate_number)
    comp_parts = [
        clean_alnum(state_code or ""),
        clean_alnum(rto_code or ""),
        clean_alnum(series or ""),
        clean_alnum(number or ""),
    ]
    comp_joined = "".join(p for p in comp_parts if p)

    if comp_joined and comp_joined != clean_plate and (not clean_plate or clean_plate == old_plate):
        clean_plate = comp_joined
        fmt_plate = " ".join(p for p in comp_parts if p)
    else:
        fmt_plate = ""

    if not clean_plate:
        raise ValueError("plate_number cannot be empty.")

    parsed = parse_indian_plate(clean_plate)
    if not fmt_plate:
        in_fmt = (formatted_plate or "").strip().upper()
        if in_fmt and clean_alnum(in_fmt) == clean_plate and clean_alnum(in_fmt) != old_plate:
            fmt_plate = in_fmt
        else:
            fmt_plate = parsed.get("formatted_plate") or (
                " ".join(p for p in comp_parts if p) if comp_joined == clean_plate else clean_plate
            )

    ver_status = (verification_status or "manually_verified").strip()
    rec_status = "needs_review" if ver_status in ("needs_review", "uncertain") else "completed"

    updated = sqlite_db.update_plate_review(
        sr_no=int(sr_no),
        plate_index=int(plate_index),
        updates={
            "plate_number": clean_plate,
            "formatted_plate": fmt_plate,
            "state_code": clean_alnum(state_code or "") or parsed.get("state_code"),
            "rto_code": clean_alnum(rto_code or "") or parsed.get("rto_code"),
            "series": clean_alnum(series or "") or parsed.get("series"),
            "number": clean_alnum(number or "") or parsed.get("number"),
            "plate_layout": plate_layout or "two_line",
            "verification_status": ver_status,
            "engine_used": "manual_review",
            "record_status": rec_status,
        },
    )
    resp = OfflineANPRService.format_api_response(updated)
    if with_crop:
        resp["cropped_image_base64"] = OfflineANPRService.extract_crop_base64(updated)
    return resp


def _handle_health() -> Dict[str, Any]:
    anpr_service.warm_up()
    local_llm = anpr_service.ocr_engine.get_available_ollama_model()
    return {
        "success": True,
        "status": "ok",
        "mode": "offline_onnx",
        "model_path": settings.MODEL_PATH,
        "model_exists": os.path.exists(settings.MODEL_PATH),
        "yolo_loaded": anpr_service.detector.is_loaded(),
        "ocr_loaded": anpr_service.ocr_engine.is_loaded(),
        "local_llm_available": bool(local_llm),
        "local_llm_model": local_llm or settings.LOCAL_LLM_MODEL,
        "db_path": str(sqlite_db.db_path),
    }


def _dispatch_worker_request(req: Dict[str, Any]) -> Dict[str, Any]:
    action = str(req.get("action") or "").strip().lower()
    if action == "health":
        return _handle_health()
    if action == "detect_file":
        return _handle_detect_file(
            image_path=str(req.get("image_path") or ""),
            structured=bool(req.get("structured", False)),
            with_crop=bool(req.get("with_crop", True)),
            save_crops=bool(req.get("save_crops", True)),
        )
    if action == "detect_base64":
        return _handle_detect_bytes(
            image_b64=str(req.get("image_base64") or ""),
            filename=str(req.get("filename") or "vehicle.jpg"),
            structured=bool(req.get("structured", False)),
            with_crop=bool(req.get("with_crop", True)),
            save_crops=bool(req.get("save_crops", True)),
        )
    if action == "get":
        return _handle_get(
            sr_no=int(req["sr_no"]),
            structured=bool(req.get("structured", False)),
            with_crop=bool(req.get("with_crop", True)),
        )
    if action == "search":
        return _handle_search(
            plate_number=str(req.get("plate_number") or ""),
            limit=int(req.get("limit", 25)),
        )
    if action == "list":
        return _handle_list(
            page=int(req.get("page", 1)),
            limit=int(req.get("limit", 25)),
        )
    if action == "llm_status":
        res = local_llm_manager.get_status()
        res["success"] = True
        return res
    if action == "setup_llm":
        force = bool(req.get("force", False))
        background = bool(req.get("background", True))
        if background:
            started = local_llm_manager.start_background_setup(force=force)
            res = local_llm_manager.get_status()
            res["success"] = True
            res["started"] = started
            return res
        res = local_llm_manager.ensure_ready_sync(force=force)
        res["success"] = True
        return res
    if action == "review":
        return _handle_review(
            sr_no=int(req["sr_no"]),
            plate_number=str(req.get("plate_number") or ""),
            plate_index=int(req.get("plate_index", 0)),
            formatted_plate=req.get("formatted_plate"),
            state_code=req.get("state_code"),
            rto_code=req.get("rto_code"),
            series=req.get("series"),
            number=req.get("number"),
            plate_layout=str(req.get("plate_layout") or "two_line"),
            verification_status=str(req.get("verification_status") or "manually_verified"),
            with_crop=bool(req.get("with_crop", True)),
        )
    raise ValueError(f"Unknown worker action: '{action}'")


def run_worker_loop(auto_setup_llm: bool = True) -> int:
    """
    Persistent stdin/stdout JSON-line worker used silently by PCS.Anpr.dll.
    Loads ONNX + RapidOCR once at startup so each photo processes in <1s.
    Optionally checks/sets up local Ollama + qwen3-vl:2b in a non-blocking background thread.
    """
    try:
        ready_payload = _handle_health()
        ready_payload["ready"] = True
        sys.stdout.write(json.dumps(ready_payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    except Exception as e:
        logger.error(f"Worker warm-up failed: {e}", exc_info=True)
        sys.stdout.write(json.dumps({"ready": False, "success": False, "error": str(e)}) + "\n")
        sys.stdout.flush()
        return 1

    if auto_setup_llm and settings.AUTO_SETUP_LLM and "pytest" not in sys.modules:
        local_llm_manager.start_background_setup(force=False)

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req_id = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            action = str(req.get("action") or "").strip().lower()
            if action == "shutdown":
                sys.stdout.write(json.dumps({"id": req_id, "success": True, "shutdown": True}) + "\n")
                sys.stdout.flush()
                return 0
            res = _dispatch_worker_request(req)
            res["id"] = req_id
            sys.stdout.write(json.dumps(res, ensure_ascii=False) + "\n")
            sys.stdout.flush()
        except Exception as e:
            logger.error(f"Worker request error: {e}", exc_info=True)
            err_payload = {"id": req_id, "success": False, "error": str(e)}
            sys.stdout.write(json.dumps(err_payload, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="PCS_ANPR.exe",
        description="PCS Vehicle ANPR — 100% Offline Single-EXE CLI & C# Worker",
    )
    p.add_argument("positional_image", nargs="?", help="Path to vehicle image (shortcut for --image)")
    p.add_argument("--image", dest="image_path", help="Detect vehicle number plate from image file")
    p.add_argument("--structured", action="store_true", help="Return minimal structured JSON + base64 crop")
    p.add_argument("--with-crop", action="store_true", help="Include cropped_image_base64 in full JSON")
    p.add_argument("--no-save-crops", action="store_true", help="Skip saving cropped PNG images to disk")
    p.add_argument("--db", dest="db_path", help="Custom local SQLite DB path")
    p.add_argument("--get", type=int, dest="get_sr_no", help="Fetch saved record by SR NO")
    p.add_argument("--search", dest="search_plate", help="Search saved records by plate number")
    p.add_argument("--list", action="store_true", dest="list_recent", help="List recent saved records from SQLite")
    p.add_argument("--page", type=int, default=1, help="Page number for --list (default 1)")
    p.add_argument("--limit", type=int, default=25, help="Max results for --search/--list (default 25)")
    p.add_argument("--review", type=int, dest="review_sr_no", help="Manually verify/correct record by SR NO")
    p.add_argument("--plate", dest="review_plate", help="Corrected plate number for --review")
    p.add_argument("--plate-index", type=int, default=0, help="Plate index for --review (default 0)")
    p.add_argument("--formatted", dest="review_formatted", help="Formatted plate for --review")
    p.add_argument("--state", dest="review_state", help="State code for --review")
    p.add_argument("--rto", dest="review_rto", help="RTO code for --review")
    p.add_argument("--series", dest="review_series", help="Series letters for --review")
    p.add_argument("--number", dest="review_number", help="4-digit number for --review")
    p.add_argument("--layout", dest="review_layout", default="two_line", help="Plate layout (two_line/single_line)")
    p.add_argument("--status", dest="review_status", default="manually_verified", help="Verification status")
    p.add_argument("--health", action="store_true", help="Verify ONNX & RapidOCR models and print health JSON")
    p.add_argument("--setup-llm", action="store_true", help="Check/install local Ollama + qwen3-vl:2b for offline AI fallback")
    p.add_argument("--force", action="store_true", help="Force local LLM setup even on <8GB RAM")
    p.add_argument("--no-auto-llm", action="store_true", help="Disable background Ollama auto-setup in --worker mode")
    p.add_argument("--worker", action="store_true", help="Run persistent silent stdin/stdout JSON worker mode")
    return p


def main(argv=None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    _apply_db_override(args.db_path)

    if args.no_auto_llm:
        settings.AUTO_SETUP_LLM = False

    if args.worker:
        return run_worker_loop(auto_setup_llm=not args.no_auto_llm)

    try:
        if args.health:
            res = _handle_health()
        elif args.setup_llm:
            res = local_llm_manager.ensure_ready_sync(force=args.force)
            res["success"] = True
        elif args.get_sr_no is not None:
            res = _handle_get(args.get_sr_no, structured=args.structured, with_crop=args.with_crop)
        elif args.search_plate:
            res = _handle_search(args.search_plate, limit=args.limit)
        elif args.list_recent:
            res = _handle_list(page=args.page, limit=args.limit)
        elif args.review_sr_no is not None:
            if not args.review_plate:
                raise ValueError("--plate is required when using --review.")
            res = _handle_review(
                sr_no=args.review_sr_no,
                plate_number=args.review_plate,
                plate_index=args.plate_index,
                formatted_plate=args.review_formatted,
                state_code=args.review_state,
                rto_code=args.review_rto,
                series=args.review_series,
                number=args.review_number,
                plate_layout=args.review_layout,
                verification_status=args.review_status,
                with_crop=args.with_crop,
            )
        else:
            target_image = args.image_path or args.positional_image
            if not target_image:
                parser.print_help(sys.stderr)
                sys.stdout.write(
                    json.dumps({"success": False, "error": "No command or image path supplied. Pass --image <path>."}) + "\n"
                )
                return 2
            res = _handle_detect_file(
                image_path=target_image,
                structured=args.structured,
                with_crop=args.with_crop,
                save_crops=not args.no_save_crops,
            )

        sys.stdout.write(json.dumps(res, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        return 0
    except Exception as e:
        logger.error(f"CLI command failed: {e}", exc_info=True)
        sys.stdout.write(json.dumps({"success": False, "error": str(e)}, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
