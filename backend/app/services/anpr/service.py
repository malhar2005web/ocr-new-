import asyncio
import base64
import os
import time
import uuid
from typing import Dict, Any, List, Optional
import cv2
import numpy as np

from app.core.config import settings
from app.core.logging import logger
from app.db.database import db
from app.services.anpr.detector import BasePlateDetector, YOLOOBBDetector
from app.services.anpr.ocr import PlateOCREngine
from app.services.anpr.parser import parse_indian_plate
from app.services.anpr.preprocessor import crop_and_deskew_plate, preprocess_plate_image


class ANPRService:
    """
    Orchestrates the isolated Vehicle ANPR pipeline:
    Vehicle Image -> YOLO26n-OBB -> OBB Crop & Deskew -> OpenCV Crisp Zoom -> RapidOCR / Gemini -> PostgreSQL
    """

    def __init__(self, detector: Optional[BasePlateDetector] = None):
        self.detector = detector or YOLOOBBDetector()
        self.ocr_engine = PlateOCREngine()
        self._semaphore = asyncio.Semaphore(settings.ANPR_CONCURRENCY)

        for sub in ("originals", "crops", "preprocessed"):
            os.makedirs(os.path.join(settings.ANPR_STORAGE_DIR, sub), exist_ok=True)

    def _run_pipeline_sync(
        self,
        image_path: str,
        rec_uuid: str,
        save_debug_images: bool = True,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        image_bgr = cv2.imread(image_path)
        if image_bgr is None:
            raise ValueError(f"Could not decode vehicle image: {image_path}")

        detections = self.detector.detect(image_bgr)
        plates_output: List[Dict[str, Any]] = []

        # Clean fallback if 0 OBB detections found
        if not detections:
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            return {
                "plates": [],
                "processing_ms": elapsed_ms,
                "status": "no_plate_detected",
            }

        for idx, det in enumerate(detections):
            crop_bgr, angle_deg, warp_applied = crop_and_deskew_plate(
                image_bgr, det.obb_points, pad_ratio=0.065
            )
            preprocessed_bgr = preprocess_plate_image(crop_bgr)

            crop_path = ""
            preprocessed_path = ""
            if save_debug_images:
                crop_path = os.path.join(
                    settings.ANPR_STORAGE_DIR, "crops", f"{rec_uuid}_plate_{idx}.png"
                )
                preprocessed_path = os.path.join(
                    settings.ANPR_STORAGE_DIR, "preprocessed", f"{rec_uuid}_plate_{idx}_crisp.png"
                )
                cv2.imwrite(crop_path, crop_bgr)
                cv2.imwrite(preprocessed_path, preprocessed_bgr)

            ocr_res = self.ocr_engine.recognize_plate(preprocessed_bgr, raw_crop_bgr=crop_bgr)
            combined_conf = round(
                (det.confidence * 0.35 + ocr_res["ocr_confidence"] * 0.65)
                if ocr_res["ocr_confidence"] > 0
                else det.confidence * 0.35,
                4,
            )

            plates_output.append(
                {
                    "plate_index": idx,
                    "plate_number": ocr_res["plate_number"],
                    "formatted_plate": ocr_res["formatted_plate"],
                    "state_code": ocr_res["state_code"],
                    "rto_code": ocr_res["rto_code"],
                    "series": ocr_res["series"],
                    "number": ocr_res["number"],
                    "plate_layout": ocr_res["plate_layout"],
                    "confidence": combined_conf,
                    "detection_confidence": det.confidence,
                    "ocr_confidence": ocr_res["ocr_confidence"],
                    "verification_status": ocr_res["verification_status"],
                    "raw_ocr": ocr_res["raw_text"],
                    "corrected_ocr": ocr_res["corrected_text"],
                    "corrections_applied": ocr_res["corrections_applied"],
                    "engine_used": ocr_res["engine"],
                    "bbox": det.bbox,
                    "obb_points": det.obb_points,
                    "tilt_angle_deg": angle_deg,
                    "perspective_warped": warp_applied,
                    "crop_path": crop_path,
                    "preprocessed_path": preprocessed_path,
                }
            )

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        any_valid = any(p["verification_status"] == "format_valid" for p in plates_output)
        return {
            "plates": plates_output,
            "processing_ms": elapsed_ms,
            "status": "completed" if any_valid else "needs_review",
        }

    @staticmethod
    def format_api_response(rec_record: Dict[str, Any]) -> Dict[str, Any]:
        """Builds the agreed clean JSON API contract from a persisted recognition record."""
        sr_no = rec_record["sr_no"]
        plates_raw = rec_record.get("plates_records") or []

        formatted_plates = []
        for idx, p in enumerate(plates_raw):
            p_idx = p.get("plate_index", idx)
            det_c = float(p.get("detection_confidence", 0.0))
            ocr_c = float(p.get("ocr_confidence", 0.0))
            conf = float(
                p.get("confidence")
                if p.get("confidence") is not None
                else round((det_c * 0.35 + ocr_c * 0.65) if ocr_c > 0 else det_c * 0.35, 4)
            )
            plate_num = p.get("plate_number") or ""
            fmt_plate = p.get("formatted_plate") or ""
            st_code = p.get("state_code")
            rto_code = p.get("rto_code")
            ser = p.get("series")
            num = p.get("number")
            if plate_num and (st_code is None or rto_code is None):
                reparsed = parse_indian_plate(plate_num)
                st_code = st_code or reparsed.get("state_code")
                rto_code = rto_code or reparsed.get("rto_code")
                ser = ser if ser is not None else reparsed.get("series")
                num = num if num is not None else reparsed.get("number")
                if not fmt_plate:
                    fmt_plate = reparsed.get("formatted_plate") or plate_num

            formatted_plates.append(
                {
                    "plate_index": p_idx,
                    "plate_number": plate_num,
                    "formatted_plate": fmt_plate,
                    "state_code": st_code,
                    "rto_code": rto_code,
                    "series": ser,
                    "number": num,
                    "plate_layout": p.get("plate_layout") or "unknown",
                    "verification_status": p.get("verification_status") or "uncertain",
                    "confidence": conf,
                    "detection_confidence": det_c,
                    "ocr_confidence": ocr_c,
                    "raw_text": p.get("raw_ocr") or "",
                    "corrected_text": p.get("corrected_ocr") or "",
                    "engine": p.get("engine_used") or "rapidocr_onnx",
                    "bbox": p.get("bbox") or [],
                    "obb_points": p.get("obb_points") or [],
                    "crop_url": f"/api/v1/vehicles/{sr_no}/crop?plate_index={p_idx}",
                }
            )

        if not formatted_plates:
            return {
                "success": True,
                "sr_no": sr_no,
                "filename": rec_record.get("filename"),
                "status": rec_record.get("status", "no_plate_detected"),
                "total_plates": 0,
                "processing_ms": rec_record.get("processing_ms", 0),
                "created_at": rec_record.get("created_at"),
                "data": None,
                "ocr": {
                    "raw_text": "",
                    "corrected_text": "",
                    "engine": "none",
                },
                "detection": {
                    "plate_detected": False,
                    "bbox": [],
                    "obb_points": [],
                    "needs_review": True,
                },
                "plates": [],
            }

        primary = formatted_plates[0]
        return {
            "success": True,
            "sr_no": sr_no,
            "filename": rec_record.get("filename"),
            "status": rec_record.get("status", "completed"),
            "total_plates": len(formatted_plates),
            "processing_ms": rec_record.get("processing_ms", 0),
            "created_at": rec_record.get("created_at"),
            "data": {
                "plate_number": primary["plate_number"],
                "formatted_plate": primary["formatted_plate"],
                "state_code": primary["state_code"],
                "rto_code": primary["rto_code"],
                "series": primary["series"],
                "number": primary["number"],
                "plate_layout": primary["plate_layout"],
                "confidence": primary["confidence"],
                "detection_confidence": primary["detection_confidence"],
                "ocr_confidence": primary["ocr_confidence"],
                "verification_status": primary["verification_status"],
                "crop_url": f"/api/v1/vehicles/{sr_no}/crop",
            },
            "ocr": {
                "raw_text": primary["raw_text"],
                "corrected_text": primary["corrected_text"],
                "engine": primary["engine"],
            },
            "detection": {
                "plate_detected": True,
                "bbox": primary["bbox"],
                "obb_points": primary["obb_points"],
                "needs_review": primary["verification_status"] not in ("format_valid", "manually_verified"),
            },
            "plates": formatted_plates,
        }

    @staticmethod
    def format_structured_response(rec_record: Dict[str, Any]) -> Dict[str, str]:
        """Minimal JSON containing only primary plate number and cropped OCR input image in Base64."""
        full = ANPRService.format_api_response(rec_record)
        data = full.get("data") or {}
        plates_raw = rec_record.get("plates_records") or []

        cropped_b64 = ""
        if plates_raw:
            primary_rec = plates_raw[0]
            img_path = primary_rec.get("preprocessed_path") or primary_rec.get("crop_path")
            if img_path and os.path.exists(img_path):
                try:
                    with open(img_path, "rb") as f:
                        cropped_b64 = base64.b64encode(f.read()).decode("ascii")
                except Exception as e:
                    logger.warning(f"Failed to base64-encode cropped plate image {img_path}: {e}")

        return {
            "plate_number": data.get("plate_number") or "",
            "formatted_plate": data.get("formatted_plate") or "",
            "cropped_image_base64": cropped_b64,
        }

    async def process_image(
        self,
        image_bytes: bytes,
        filename: str,
        save_debug_images: Optional[bool] = None,
    ) -> Dict[str, Any]:
        rec_uuid = str(uuid.uuid4())
        safe_name = f"{rec_uuid}_{os.path.basename(filename or 'vehicle.jpg')}"
        orig_path = os.path.join(settings.ANPR_STORAGE_DIR, "originals", safe_name)

        with open(orig_path, "wb") as f:
            f.write(image_bytes)

        debug_save = settings.ANPR_DEBUG_SAVE if save_debug_images is None else save_debug_images

        async with self._semaphore:
            pipeline_res = await asyncio.to_thread(
                self._run_pipeline_sync, orig_path, rec_uuid, debug_save
            )

        plates = pipeline_res["plates"]
        primary_plate = plates[0]["plate_number"] if plates else None

        rec_data = {
            "id": rec_uuid,
            "filename": filename or "vehicle.jpg",
            "original_image_path": orig_path,
            "status": pipeline_res["status"],
            "total_plates": len(plates),
            "primary_plate": primary_plate,
            "processing_ms": pipeline_res["processing_ms"],
            "result_json": {"plates": plates},
        }

        saved_rec = await db.save_vehicle_recognition(rec_data, plates)
        return self.format_api_response(saved_rec)


anpr_service = ANPRService()
