import json
import re
import threading
from typing import Dict, Any, List, Optional, Tuple
import cv2
import numpy as np

from app.core.config import settings
from app.core.logging import logger
from app.services.anpr.parser import clean_alnum, parse_indian_plate
from app.services.anpr.preprocessor import (
    preprocess_plate_threshold_retry,
    split_two_line_plate,
    trim_hsrp_ind_strip,
)
from app.services.llm_verifier import llm_verifier


class PlateOCREngine:
    """
    Primary RapidOCR ONNX engine for cropped & preprocessed license plates,
    with 2-line Indian plate layout handling and Gemini Vision fallback.
    """

    def __init__(self):
        self._ocr = None
        self._lock = threading.Lock()

    def _ensure_ocr(self):
        if self._ocr is not None:
            return self._ocr

        with self._lock:
            if self._ocr is not None:
                return self._ocr

            from rapidocr_onnxruntime import RapidOCR

            logger.info("Initializing RapidOCR ONNX engine for ANPR...")
            self._ocr = RapidOCR()
            logger.info("RapidOCR ONNX engine ready.")
            return self._ocr

    @staticmethod
    def _sort_boxes_reading_order(ocr_items: List[Any]) -> Tuple[str, float, str]:
        """
        Sorts RapidOCR boxes top-to-bottom, then left-to-right within each line.
        Properly joins 2-line Indian commercial plates (e.g. 'WB 29' / 'A 0511').
        Returns (joined_text, avg_confidence, detected_layout).
        """
        if not ocr_items:
            return "", 0.0, "unknown"

        boxes_info = []
        for item in ocr_items:
            if len(item) < 3:
                continue
            pts, text, conf = item[0], str(item[1]).strip(), float(item[2])
            if not text:
                continue
            pts_arr = np.asarray(pts, dtype=np.float32)
            cy = float(pts_arr[:, 1].mean())
            cx = float(pts_arr[:, 0].mean())
            bh = float(pts_arr[:, 1].max() - pts_arr[:, 1].min())
            boxes_info.append({"cx": cx, "cy": cy, "h": max(1.0, bh), "text": text, "conf": conf})

        if not boxes_info:
            return "", 0.0, "unknown"

        boxes_info.sort(key=lambda b: b["cy"])
        median_h = float(np.median([b["h"] for b in boxes_info]))

        lines: List[List[Dict[str, Any]]] = []
        for b in boxes_info:
            if not lines:
                lines.append([b])
                continue
            prev_line_cy = float(np.mean([x["cy"] for x in lines[-1]]))
            if abs(b["cy"] - prev_line_cy) <= 0.55 * median_h:
                lines[-1].append(b)
            else:
                lines.append([b])

        line_texts = []
        for line in lines:
            line.sort(key=lambda x: x["cx"])
            line_texts.append(" ".join(x["text"] for x in line))

        joined = " ".join(line_texts).strip()
        avg_conf = sum(b["conf"] for b in boxes_info) / len(boxes_info)
        layout = "two_line" if len(lines) >= 2 else "single_line"
        return joined, round(float(avg_conf), 4), layout

    def _run_rapidocr(self, img_bgr: np.ndarray) -> Tuple[str, float, str]:
        ocr = self._ensure_ocr()
        result, _ = ocr(img_bgr)
        if not result:
            return "", 0.0, "unknown"
        return self._sort_boxes_reading_order(result)

    def _gemini_vision_fallback(self, plate_bgr: np.ndarray) -> Optional[Tuple[str, float]]:
        """
        Invokes existing Gemini (`gemini-3.5-flash-lite`) ONLY on the tightly cropped
        preprocessed plate image when RapidOCR returns empty, low confidence, or noise.
        """
        if not llm_verifier.is_available() or llm_verifier.provider != "gemini":
            return None

        ok, encoded = cv2.imencode(".png", plate_bgr)
        if not ok:
            return None

        try:
            from google.genai import types

            prompt = (
                "Read the exact vehicle license plate number visible in this cropped plate image. "
                "If it has two lines (e.g. WB 29 on top and A 0511 below), join them in reading order without hyphens. "
                "Do NOT invent characters if unreadable. Return strict JSON: "
                '{"plate_text": "<alphanumeric text>", "confidence": <0.0-1.0>}'
            )
            models_to_try = [settings.LLM_MODEL]
            for fb in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
                if fb not in models_to_try:
                    models_to_try.append(fb)

            for model_name in models_to_try:
                try:
                    response = llm_verifier.client.models.generate_content(
                        model=model_name,
                        contents=[
                            types.Part.from_bytes(data=encoded.tobytes(), mime_type="image/png"),
                            prompt,
                        ],
                        config={"response_mime_type": "application/json"},
                    )
                    if response and response.text:
                        cleaned = re.sub(r"^```(?:json)?\s*", "", response.text.strip())
                        cleaned = re.sub(r"\s*```$", "", cleaned)
                        payload = json.loads(cleaned)
                        text = str(payload.get("plate_text", "")).strip()
                        conf = float(payload.get("confidence", 0.75))
                        if text:
                            return text, min(1.0, max(0.0, conf))
                except Exception as inner_e:
                    logger.warning(f"Gemini ANPR fallback failed on {model_name}: {inner_e}")
                    continue
        except Exception as e:
            logger.warning(f"Gemini Vision ANPR fallback error: {e}")

        return None

    @staticmethod
    def _candidate_score(parsed: Dict[str, Any], ocr_conf: float) -> Tuple[int, int, float]:
        status_rank = {"format_valid": 3, "needs_review": 2, "uncertain": 1}.get(
            parsed.get("verification_status", "uncertain"), 0
        )
        alnum_len = len(clean_alnum(parsed.get("corrected_text", "")))
        len_ok = 1 if 8 <= alnum_len <= 11 else 0
        return (status_rank, len_ok, ocr_conf)

    def recognize_plate(self, preprocessed_bgr: np.ndarray, raw_crop_bgr: Optional[np.ndarray] = None) -> Dict[str, Any]:
        """
        Runs RapidOCR on the preprocessed plate crop (plus 2-line split comparison & HSRP trim if helpful),
        optional Otsu retry on empty, and Gemini Vision fallback for uncertain results.
        """
        candidates: List[Dict[str, Any]] = []

        # Pass 1: Full preprocessed BGR crop
        raw_txt, ocr_conf, layout = self._run_rapidocr(preprocessed_bgr)
        if raw_txt:
            candidates.append({
                "raw": raw_txt,
                "conf": ocr_conf,
                "layout": layout,
                "engine": "rapidocr_onnx",
                "parsed": parse_indian_plate(raw_txt),
            })

        # Pass 2: Dual-pass top/bottom split if aspect ratio suggests stacked 2-line plate
        h, w = preprocessed_bgr.shape[:2]
        aspect_ratio = float(w) / max(1.0, float(h))
        primary_invalid = not candidates or candidates[0]["parsed"]["verification_status"] != "format_valid"

        if aspect_ratio < 2.6 or (candidates and candidates[0]["layout"] == "two_line"):
            top_img, bot_img = split_two_line_plate(preprocessed_bgr)
            top_txt, top_c, _ = self._run_rapidocr(top_img)
            bot_txt, bot_c, _ = self._run_rapidocr(bot_img)
            if top_txt or bot_txt:
                split_joined = f"{top_txt} {bot_txt}".strip()
                confs = [c for c, t in ((top_c, top_txt), (bot_c, bot_txt)) if t]
                split_conf = round(sum(confs) / len(confs), 4) if confs else 0.0
                candidates.append({
                    "raw": split_joined,
                    "conf": split_conf,
                    "layout": "two_line",
                    "engine": "rapidocr_onnx",
                    "parsed": parse_indian_plate(split_joined),
                })

        # Pass 3: Trim HSRP left blue strip & retry if still not format_valid
        if primary_invalid:
            trimmed = trim_hsrp_ind_strip(preprocessed_bgr)
            if trimmed.shape[1] < preprocessed_bgr.shape[1]:
                t_txt, t_conf, t_layout = self._run_rapidocr(trimmed)
                if t_txt:
                    candidates.append({
                        "raw": t_txt,
                        "conf": t_conf,
                        "layout": t_layout,
                        "engine": "rapidocr_onnx",
                        "parsed": parse_indian_plate(t_txt),
                    })

        # Pass 4: Secondary Otsu grayscale retry ONLY if RapidOCR returned empty
        if not candidates:
            retry_img = preprocess_plate_threshold_retry(preprocessed_bgr)
            r_txt, r_conf, r_layout = self._run_rapidocr(retry_img)
            if r_txt:
                candidates.append({
                    "raw": r_txt,
                    "conf": r_conf,
                    "layout": r_layout,
                    "engine": "rapidocr_onnx_otsu_retry",
                    "parsed": parse_indian_plate(r_txt),
                })

        best = max(candidates, key=lambda c: self._candidate_score(c["parsed"], c["conf"])) if candidates else None

        # Pass 5: Gemini Vision fallback ONLY on empty, low confidence (< 0.65), or invalid sanity
        needs_gemini = (
            best is None
            or best["conf"] < 0.65
            or len(clean_alnum(best["parsed"].get("corrected_text", ""))) < 4
            or best["parsed"].get("verification_status") == "uncertain"
        )
        if needs_gemini:
            gemini_res = self._gemini_vision_fallback(preprocessed_bgr)
            if gemini_res:
                g_txt, g_conf = gemini_res
                g_parsed = parse_indian_plate(g_txt)
                g_cand = {
                    "raw": g_txt,
                    "conf": round(g_conf, 4),
                    "layout": "two_line" if aspect_ratio < 2.3 else "single_line",
                    "engine": "gemini_vision_fallback",
                    "parsed": g_parsed,
                }
                if best is None or self._candidate_score(g_parsed, g_conf) >= self._candidate_score(best["parsed"], best["conf"]):
                    best = g_cand

        if best is None:
            return {
                "plate_number": "",
                "formatted_plate": "",
                "state_code": None,
                "rto_code": None,
                "series": None,
                "number": None,
                "plate_layout": "two_line" if aspect_ratio < 2.3 else "single_line",
                "ocr_confidence": 0.0,
                "raw_text": "",
                "corrected_text": "",
                "verification_status": "uncertain",
                "corrections_applied": [],
                "engine": "rapidocr_onnx",
            }

        parsed = best["parsed"]
        return {
            "plate_number": parsed["plate_number"],
            "formatted_plate": parsed["formatted_plate"],
            "state_code": parsed.get("state_code"),
            "rto_code": parsed.get("rto_code"),
            "series": parsed.get("series"),
            "number": parsed.get("number"),
            "plate_layout": best["layout"],
            "ocr_confidence": best["conf"],
            "raw_text": parsed["raw_text"],
            "corrected_text": parsed["corrected_text"],
            "verification_status": parsed["verification_status"],
            "corrections_applied": parsed.get("corrections_applied", []),
            "engine": best["engine"],
        }
