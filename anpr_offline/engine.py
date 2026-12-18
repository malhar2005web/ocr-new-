import asyncio
import base64
import json
import math
import os
import re
import threading
import time
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import onnxruntime as ort

from anpr_offline.config import logger, settings
from anpr_offline.sqlite_db import SqliteANPRDatabase, sqlite_db

INDIAN_STATE_CODES = {
    "AN", "AP", "AR", "AS", "BR", "CG", "CH", "DD", "DL", "DN", "GA", "GJ",
    "HP", "HR", "JH", "JK", "KA", "KL", "LA", "LD", "MH", "ML", "MN", "MP",
    "MZ", "NL", "OD", "OR", "PB", "PY", "RJ", "SK", "TN", "TR", "TS", "UK",
    "UP", "WB", "TG",
}

STANDARD_PLATE_RE = re.compile(r"^([A-Z]{2})([0-9]{1,2})([A-Z]{0,3})([0-9]{4})$")
BH_PLATE_RE = re.compile(r"^([0-9]{2})(BH)([0-9]{4})([A-Z]{1,2})$")
FALLBACK_PLATE_RE = re.compile(r"^([A-Z]{2})([0-9]{2})([A-Z]{1,3})([0-9]{1,4})$")

TO_LETTER = {"0": "O", "1": "I", "2": "Z", "4": "A", "5": "S", "6": "G", "8": "B"}
TO_DIGIT = {
    "O": "0", "Q": "0", "D": "0", "I": "1", "L": "1",
    "Z": "2", "A": "4", "S": "5", "G": "6", "B": "8",
}
# Unambiguous invalid 2-letter OCR artifacts caused by left bolt/rivet/border glare on MH plates
STATE_OCR_FIXES = {"HH": "MH", "NH": "MH"}


def clean_alnum(text: str) -> str:
    """Strips whitespace, hyphens, dots, and non-alphanumeric noise."""
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def _strip_ind_prefix(cleaned: str) -> str:
    for prefix in ("IND", "1ND", "INO", "IIND"):
        if cleaned.startswith(prefix) and len(cleaned) - len(prefix) >= 8:
            candidate = cleaned[len(prefix) :]
            if candidate[:2] in INDIAN_STATE_CODES:
                return candidate
    if cleaned.startswith("ND") and len(cleaned) >= 10 and cleaned[2:4] in INDIAN_STATE_CODES:
        return cleaned[2:]
    return cleaned


def _format_plate_parts(parts: Tuple[str, ...]) -> str:
    return " ".join(p for p in parts if p)


def _match_strict(cleaned: str) -> Optional[Dict[str, Any]]:
    m_bh = BH_PLATE_RE.match(cleaned)
    if m_bh:
        yr, bh, num, ser = m_bh.groups()
        return {
            "plate_number": cleaned,
            "formatted_plate": f"{yr} {bh} {num} {ser}",
            "state_code": "BH",
            "rto_code": yr,
            "series": ser,
            "number": num,
            "verification_status": "format_valid",
        }

    m_std = STANDARD_PLATE_RE.match(cleaned)
    if m_std:
        st, rto, ser, num = m_std.groups()
        if st in INDIAN_STATE_CODES:
            return {
                "plate_number": cleaned,
                "formatted_plate": _format_plate_parts((st, rto, ser, num)),
                "state_code": st,
                "rto_code": rto,
                "series": ser,
                "number": num,
                "verification_status": "format_valid",
            }
    return None


def _try_positional_correction(cleaned: str) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    notes: List[str] = []
    n = len(cleaned)

    if n in (9, 10) and cleaned[2:4] in ("BH", "8H", "B4"):
        chars = list(cleaned)
        for i in (0, 1, 4, 5, 6, 7):
            if chars[i] in TO_DIGIT:
                chars[i] = TO_DIGIT[chars[i]]
        chars[2], chars[3] = "B", "H"
        for i in range(8, n):
            if chars[i] in TO_LETTER:
                chars[i] = TO_LETTER[chars[i]]
        cand = "".join(chars)
        matched = _match_strict(cand)
        if matched:
            if cand != cleaned:
                notes.append(f"bh_positional:{cleaned}->{cand}")
            return matched, notes

    if 8 <= n <= 11:
        chars = list(cleaned)
        for i in (0, 1):
            if chars[i] in TO_LETTER:
                chars[i] = TO_LETTER[chars[i]]

        state_cand = "".join(chars[:2])
        if state_cand not in INDIAN_STATE_CODES and state_cand in STATE_OCR_FIXES:
            fixed_state = STATE_OCR_FIXES[state_cand]
            notes.append(f"state_ocr_fix:{state_cand}->{fixed_state}")
            chars[0], chars[1] = fixed_state[0], fixed_state[1]
            state_cand = fixed_state

        if state_cand in INDIAN_STATE_CODES:
            for i in (2, 3):
                if chars[i] in TO_DIGIT:
                    chars[i] = TO_DIGIT[chars[i]]
            for i in range(n - 4, n):
                if chars[i] in TO_DIGIT:
                    chars[i] = TO_DIGIT[chars[i]]
            for i in range(4, n - 4):
                if chars[i] in TO_LETTER:
                    chars[i] = TO_LETTER[chars[i]]

            cand = "".join(chars)
            matched = _match_strict(cand)
            if matched:
                if cand != cleaned:
                    notes.append(f"std_positional:{cleaned}->{cand}")
                return matched, notes

    return None, notes


def parse_indian_plate(raw_text: str) -> Dict[str, Any]:
    """Parses raw OCR text into Indian RTO components without fabricating characters."""
    raw_clean = clean_alnum(raw_text)
    stripped = _strip_ind_prefix(raw_clean)

    strict = _match_strict(stripped)
    if strict:
        strict["raw_text"] = raw_text.strip()
        strict["corrected_text"] = strict["plate_number"]
        strict["corrections_applied"] = (
            [f"stripped_ind:{raw_clean}->{stripped}"] if stripped != raw_clean else []
        )
        return strict

    corrected, notes = _try_positional_correction(stripped)
    if corrected:
        if stripped != raw_clean:
            notes.insert(0, f"stripped_ind:{raw_clean}->{stripped}")
        corrected["raw_text"] = raw_text.strip()
        corrected["corrected_text"] = corrected["plate_number"]
        corrected["corrections_applied"] = notes
        return corrected

    m_fb = FALLBACK_PLATE_RE.match(stripped)
    if m_fb and m_fb.group(1) in INDIAN_STATE_CODES:
        st, rto, ser, num = m_fb.groups()
        return {
            "plate_number": stripped,
            "formatted_plate": _format_plate_parts((st, rto, ser, num)),
            "state_code": st,
            "rto_code": rto,
            "series": ser,
            "number": num,
            "verification_status": "needs_review",
            "raw_text": raw_text.strip(),
            "corrected_text": stripped,
            "corrections_applied": [],
        }

    return {
        "plate_number": stripped or raw_clean,
        "formatted_plate": stripped or raw_clean,
        "state_code": stripped[:2] if len(stripped) >= 2 and stripped[:2] in INDIAN_STATE_CODES else None,
        "rto_code": None,
        "series": None,
        "number": None,
        "verification_status": "uncertain" if len(stripped) < 4 else "needs_review",
        "raw_text": (raw_text or "").strip(),
        "corrected_text": stripped or raw_clean,
        "corrections_applied": [],
    }


def order_obb_corners(pts: np.ndarray) -> np.ndarray:
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    centroid = pts.mean(axis=0)
    angles = np.arctan2(pts[:, 1] - centroid[1], pts[:, 0] - centroid[0])
    cw = pts[np.argsort(angles)]
    tl_idx = int(np.argmin(cw[:, 0] + cw[:, 1]))
    return np.roll(cw, -tl_idx, axis=0).astype(np.float32)


def expand_obb_corners(
    ordered_pts: np.ndarray, img_w: int, img_h: int, pad_ratio: float = 0.065
) -> np.ndarray:
    tl, tr, br, bl = ordered_pts
    top_vec = tr - tl
    bot_vec = br - bl
    left_vec = bl - tl
    right_vec = br - tr

    expanded = np.stack(
        [
            tl - pad_ratio * top_vec - pad_ratio * left_vec,
            tr + pad_ratio * top_vec - pad_ratio * right_vec,
            br + pad_ratio * bot_vec + pad_ratio * right_vec,
            bl - pad_ratio * bot_vec + pad_ratio * left_vec,
        ],
        axis=0,
    )
    expanded[:, 0] = np.clip(expanded[:, 0], 0, max(0, img_w - 1))
    expanded[:, 1] = np.clip(expanded[:, 1], 0, max(0, img_h - 1))
    return expanded.astype(np.float32)


def crop_and_deskew_plate(
    image_bgr: np.ndarray,
    obb_points: List[List[float]],
    pad_ratio: float = 0.065,
    tilt_threshold_deg: float = 1.5,
) -> Tuple[np.ndarray, float, bool]:
    img_h, img_w = image_bgr.shape[:2]
    ordered = order_obb_corners(np.asarray(obb_points, dtype=np.float32))
    expanded = expand_obb_corners(ordered, img_w, img_h, pad_ratio=pad_ratio)
    tl, tr, br, bl = expanded

    angle_deg = float(np.degrees(np.arctan2(float(tr[1] - tl[1]), float(tr[0] - tl[0]))))
    target_w = max(16, int(round(max(float(np.linalg.norm(tr - tl)), float(np.linalg.norm(br - bl))))))
    target_h = max(12, int(round(max(float(np.linalg.norm(bl - tl)), float(np.linalg.norm(br - tr))))))

    if abs(angle_deg) > tilt_threshold_deg or abs(float(tl[0] - bl[0])) > 3.0:
        dst = np.array(
            [[0, 0], [target_w - 1, 0], [target_w - 1, target_h - 1], [0, target_h - 1]],
            dtype=np.float32,
        )
        matrix = cv2.getPerspectiveTransform(expanded, dst)
        warped = cv2.warpPerspective(
            image_bgr, matrix, (target_w, target_h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
        )
        return warped, round(angle_deg, 2), True

    xmin = max(0, int(np.floor(expanded[:, 0].min())))
    ymin = max(0, int(np.floor(expanded[:, 1].min())))
    xmax = min(img_w, int(np.ceil(expanded[:, 0].max())))
    ymax = min(img_h, int(np.ceil(expanded[:, 1].max())))
    if xmax <= xmin or ymax <= ymin:
        return image_bgr.copy(), round(angle_deg, 2), False
    return image_bgr[ymin:ymax, xmin:xmax].copy(), round(angle_deg, 2), False


def trim_hsrp_ind_strip(plate_bgr: np.ndarray) -> np.ndarray:
    if plate_bgr is None or plate_bgr.size == 0:
        return plate_bgr
    h, w = plate_bgr.shape[:2]
    if w < 60:
        return plate_bgr

    strip_w = max(8, int(w * 0.13))
    hsv = cv2.cvtColor(plate_bgr[:, :strip_w], cv2.COLOR_BGR2HSV)
    blue_mask = cv2.inRange(hsv, np.array([95, 70, 50]), np.array([135, 255, 255]))
    if float(np.count_nonzero(blue_mask)) / float(blue_mask.size) > 0.28:
        trim_x = max(4, int(strip_w * 0.85))
        if w - trim_x > 30:
            return plate_bgr[:, trim_x:].copy()
    return plate_bgr


def preprocess_plate_image(crop_bgr: np.ndarray) -> np.ndarray:
    """Smart Zoom (<140px -> ~160px), bilateral denoise, LAB CLAHE, and subtle unsharp mask."""
    if crop_bgr is None or crop_bgr.size == 0:
        return crop_bgr

    h, w = crop_bgr.shape[:2]
    img = crop_bgr
    if h < 140:
        scale = min(3.5, max(2.2, 160.0 / max(1, h))) if h < 54 else (160.0 / float(h))
        img = cv2.resize(
            img,
            (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
            interpolation=cv2.INTER_LANCZOS4,
        )

    denoised = cv2.bilateralFilter(img, d=5, sigmaColor=40, sigmaSpace=40)
    lab = cv2.cvtColor(denoised, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    l_enhanced = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l_ch)
    contrast_bgr = cv2.cvtColor(cv2.merge((l_enhanced, a_ch, b_ch)), cv2.COLOR_LAB2BGR)
    blurred = cv2.GaussianBlur(contrast_bgr, (0, 0), sigmaX=1.2)
    return cv2.addWeighted(contrast_bgr, 1.35, blurred, -0.35, 0)


def preprocess_plate_threshold_retry(enhanced_bgr: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(enhanced_bgr, cv2.COLOR_BGR2GRAY)
    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return cv2.cvtColor(otsu, cv2.COLOR_GRAY2BGR)


def split_two_line_plate(plate_bgr: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    h, _ = plate_bgr.shape[:2]
    edges = cv2.Canny(cv2.cvtColor(plate_bgr, cv2.COLOR_BGR2GRAY), 50, 150)
    row_energy = edges.sum(axis=1).astype(np.float32)
    y_start, y_end = int(h * 0.35), int(h * 0.65)
    split_y = (y_start + int(np.argmin(row_energy[y_start:y_end]))) if y_end > y_start + 4 else (h // 2)
    pad = max(2, int(h * 0.04))
    return plate_bgr[: min(h, split_y + pad), :].copy(), plate_bgr[max(0, split_y - pad) :, :].copy()


@dataclass
class PlateDetection:
    obb_points: List[List[float]]
    bbox: List[int]
    confidence: float
    class_id: int
    class_name: str
    area: float


class OfflineYOLOOBBDetector:
    """
    Pure ONNXRuntime YOLO26n-OBB detector running 100% locally offline (zero PyTorch/Ultralytics).
    Reads ONNX output tensor (1, 6, N) -> [cx, cy, w, h, conf, angle_rad] + OpenCV rotated NMS.
    """

    def __init__(self):
        self.model_path = settings.MODEL_PATH
        self.imgsz = settings.IMGSZ
        self.conf = settings.CONF
        self.nms_iou = settings.NMS_IOU
        self._session: Optional[ort.InferenceSession] = None
        self._input_name: str = "images"
        self._lock = threading.Lock()

    def is_loaded(self) -> bool:
        return self._session is not None

    def warm_up(self) -> None:
        session = self._ensure_model()
        try:
            dummy = np.zeros((1, 3, self.imgsz, self.imgsz), dtype=np.float32)
            session.run(None, {self._input_name: dummy})
        except Exception:
            pass

    def _ensure_model(self) -> ort.InferenceSession:
        if self._session is not None:
            return self._session
        with self._lock:
            if self._session is not None:
                return self._session
            if not os.path.exists(self.model_path):
                raise FileNotFoundError(
                    f"ANPR YOLO26n-OBB ONNX model not found at: {self.model_path}"
                )

            logger.info(f"Loading ONNX YOLO26n-OBB model from {self.model_path}...")
            sess_opts = ort.SessionOptions()
            sess_opts.inter_op_num_threads = 1
            sess_opts.intra_op_num_threads = max(1, min(4, os.cpu_count() or 2))
            self._session = ort.InferenceSession(
                self.model_path,
                sess_options=sess_opts,
                providers=["CPUExecutionProvider"],
            )
            self._input_name = self._session.get_inputs()[0].name
            logger.info("ONNX YOLO26n-OBB loaded successfully.")
            return self._session

    @staticmethod
    def _letterbox(
        img: np.ndarray, new_shape: Tuple[int, int] = (960, 960), color: Tuple[int, int, int] = (114, 114, 114)
    ) -> Tuple[np.ndarray, float, Tuple[float, float]]:
        h, w = img.shape[:2]
        r = min(new_shape[0] / h, new_shape[1] / w)
        nw, nh = int(round(w * r)), int(round(h * r))
        dw, dh = (new_shape[1] - nw) / 2.0, (new_shape[0] - nh) / 2.0
        if (w, h) != (nw, nh):
            img = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
        top, bottom = int(round(dh - 0.1)), int(round(dh + 0.1))
        left, right = int(round(dw - 0.1)), int(round(dw + 0.1))
        img = cv2.copyMakeBorder(img, top, bottom, left, right, cv2.BORDER_CONSTANT, value=color)
        return img, r, (dw, dh)

    @staticmethod
    def _xywhr_to_corners(cx: float, cy: float, w: float, h: float, angle_rad: float) -> List[List[float]]:
        cos_a, sin_a = math.cos(angle_rad), math.sin(angle_rad)
        dx1, dy1 = (w / 2.0) * cos_a, (w / 2.0) * sin_a
        dx2, dy2 = -(h / 2.0) * sin_a, (h / 2.0) * cos_a
        return [
            [cx + dx1 + dx2, cy + dy1 + dy2],
            [cx + dx1 - dx2, cy + dy1 - dy2],
            [cx - dx1 - dx2, cy - dy1 - dy2],
            [cx - dx1 + dx2, cy - dy1 + dy2],
        ]

    def detect(self, image_bgr: np.ndarray) -> List[PlateDetection]:
        if image_bgr is None or image_bgr.size == 0:
            return []

        session = self._ensure_model()
        img_h, img_w = image_bgr.shape[:2]
        lb, ratio, (dw, dh) = self._letterbox(image_bgr, (self.imgsz, self.imgsz))
        inp = cv2.cvtColor(lb, cv2.COLOR_BGR2RGB).transpose(2, 0, 1)[None].astype(np.float32) / 255.0

        raw_out = session.run(None, {self._input_name: inp})[0]
        preds = raw_out[0].T  # (18900, 6): cx, cy, w, h, conf, angle_rad
        cand = preds[preds[:, 4] >= self.conf]
        if len(cand) == 0:
            return []

        boxes_rot = [
            ((float(c[0]), float(c[1])), (float(c[2]), float(c[3])), float(c[5] * 180.0 / math.pi))
            for c in cand
        ]
        scores = [float(c[4]) for c in cand]
        keep = cv2.dnn.NMSBoxesRotated(boxes_rot, scores, self.conf, self.nms_iou)
        if len(keep) == 0:
            return []

        detections: List[PlateDetection] = []
        for idx in np.array(keep).flatten():
            cx, cy, w, h, conf, ang = cand[int(idx)]
            corners_lb = self._xywhr_to_corners(float(cx), float(cy), float(w), float(h), float(ang))
            pts = np.array(
                [
                    [
                        max(0.0, min(float(img_w), (px - dw) / ratio)),
                        max(0.0, min(float(img_h), (py - dh) / ratio)),
                    ]
                    for px, py in corners_lb
                ],
                dtype=float,
            )
            xmin = max(0, int(np.floor(pts[:, 0].min())))
            ymin = max(0, int(np.floor(pts[:, 1].min())))
            xmax = min(img_w, int(np.ceil(pts[:, 0].max())))
            ymax = min(img_h, int(np.ceil(pts[:, 1].max())))
            detections.append(
                PlateDetection(
                    obb_points=[[round(float(x), 2), round(float(y), 2)] for x, y in pts],
                    bbox=[xmin, ymin, xmax, ymax],
                    confidence=round(float(conf), 4),
                    class_id=0,
                    class_name="number plate",
                    area=float(max(1, xmax - xmin) * max(1, ymax - ymin)),
                )
            )

        detections.sort(key=lambda d: (d.confidence, d.area), reverse=True)
        return detections


class OfflineRapidOCREngine:
    """100% offline RapidOCR ONNX engine for cropped license plates (no external LLM calls)."""

    def __init__(self):
        self._ocr = None
        self._lock = threading.Lock()

    def is_loaded(self) -> bool:
        return self._ocr is not None

    def warm_up(self) -> None:
        ocr = self._ensure_ocr()
        try:
            dummy = np.full((64, 180, 3), 240, dtype=np.uint8)
            ocr(dummy)
        except Exception:
            pass

    def _ensure_ocr(self):
        if self._ocr is not None:
            return self._ocr
        with self._lock:
            if self._ocr is not None:
                return self._ocr
            from rapidocr_onnxruntime import RapidOCR

            logger.info("Initializing offline RapidOCR ONNX engine...")
            self._ocr = RapidOCR(use_angle_cls=False)
            logger.info("Offline RapidOCR ONNX engine ready.")
            return self._ocr

    @staticmethod
    def _sort_boxes_reading_order(ocr_items: List[Any]) -> Tuple[str, float, str]:
        if not ocr_items:
            return "", 0.0, "unknown"
        boxes_info = []
        for item in ocr_items:
            if len(item) < 3:
                continue
            pts, text, conf = item[0], str(item[1]).strip(), float(item[2])
            if not text:
                continue
            ys = [p[1] for p in pts]
            xs = [p[0] for p in pts]
            boxes_info.append(
                {
                    "text": text,
                    "conf": conf,
                    "cx": sum(xs) / len(xs),
                    "cy": sum(ys) / len(ys),
                    "xmin": min(xs),
                    "h": max(1.0, max(ys) - min(ys)),
                }
            )
        if not boxes_info:
            return "", 0.0, "unknown"

        boxes_info.sort(key=lambda b: b["cy"])
        median_h = float(np.median([b["h"] for b in boxes_info]))
        line_thresh = max(8.0, median_h * 0.55)

        lines: List[List[Dict[str, Any]]] = []
        for box in boxes_info:
            if not lines or abs(box["cy"] - lines[-1][0]["cy"]) > line_thresh:
                lines.append([box])
            else:
                lines[-1].append(box)

        ordered_parts: List[str] = []
        for line in lines:
            line.sort(key=lambda b: b["xmin"])
            ordered_parts.append(" ".join(b["text"] for b in line))

        avg_conf = sum(b["conf"] for b in boxes_info) / len(boxes_info)
        return " ".join(ordered_parts).strip(), round(float(avg_conf), 4), (
            "two_line" if len(lines) >= 2 else "single_line"
        )

    def _run_rapidocr(self, img_bgr: np.ndarray) -> Tuple[str, float, str]:
        ocr = self._ensure_ocr()
        result, _ = ocr(img_bgr)
        if not result:
            return "", 0.0, "unknown"
        return self._sort_boxes_reading_order(result)

    @staticmethod
    def _no_proxy_opener():
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @classmethod
    def get_available_ollama_model(cls) -> Optional[str]:
        """Checks local Ollama (127.0.0.1:11434) quickly (<400ms) for a Vision LLM."""
        if not settings.LOCAL_LLM_ENABLED:
            return None
        try:
            opener = cls._no_proxy_opener()
            req = urllib.request.Request(f"{settings.OLLAMA_URL}/api/tags", method="GET")
            with opener.open(req, timeout=0.4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            installed = [str(m.get("name") or "") for m in (data.get("models") or []) if m.get("name")]
            if not installed:
                return None

            prefs = [
                settings.LOCAL_LLM_MODEL,
                "qwen3-vl:2b",
                "qwen3-vl:2b-instruct",
                "qwen2.5vl:3b",
                "qwen3-vl",
                "qwen2.5vl",
            ]
            for pref in prefs:
                if not pref:
                    continue
                for name in installed:
                    if name == pref or name.startswith(pref + ":"):
                        return name
        except Exception:
            return None
        return None

    @classmethod
    def _local_llm_vision_fallback(cls, plate_bgr: np.ndarray) -> Optional[Tuple[str, float, str]]:
        """
        Runs local Vision LLM (Qwen3-VL-2B via Ollama) ONLY on the tightly cropped
        plate image when RapidOCR is uncertain/low-confidence. 100% offline.
        """
        model_name = cls.get_available_ollama_model()
        if not model_name:
            return None

        ok, encoded = cv2.imencode(".png", plate_bgr)
        if not ok:
            return None

        img_b64 = base64.b64encode(encoded.tobytes()).decode("ascii")
        prompt = (
            "Read the exact Indian vehicle license plate number visible in this cropped plate image. "
            "If it has two lines (e.g. MH 04 F on top and D 1497 below), join them in reading order without hyphens. "
            "Do NOT invent characters if unreadable. Return strict JSON: "
            '{"plate_text": "<alphanumeric text>", "confidence": <0.0-1.0>}'
        )
        payload = json.dumps(
            {
                "model": model_name,
                "stream": False,
                "format": "json",
                "options": {"temperature": 0},
                "messages": [{"role": "user", "content": prompt, "images": [img_b64]}],
            }
        ).encode("utf-8")

        try:
            opener = cls._no_proxy_opener()
            req = urllib.request.Request(
                f"{settings.OLLAMA_URL}/api/chat",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with opener.open(req, timeout=settings.LOCAL_LLM_TIMEOUT) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            content = str(((body.get("message") or {}).get("content")) or "").strip()
            if not content:
                return None
            cleaned = re.sub(r"^```(?:json)?\s*", "", content)
            cleaned = re.sub(r"\s*```$", "", cleaned)
            parsed_json = json.loads(cleaned)
            text = str(parsed_json.get("plate_text") or "").strip()
            conf = float(parsed_json.get("confidence", 0.80))
            if text:
                return text, min(1.0, max(0.0, conf)), f"ollama_{model_name}"
        except Exception as e:
            logger.warning(f"Local Ollama Vision LLM fallback failed ({model_name}): {e}")
        return None

    @staticmethod
    def _candidate_score(parsed: Dict[str, Any], ocr_conf: float) -> Tuple[int, int, float]:
        status_rank = {"format_valid": 3, "needs_review": 2, "uncertain": 1}.get(
            parsed.get("verification_status", "uncertain"), 0
        )
        alnum_len = len(clean_alnum(parsed.get("corrected_text", "")))
        return (status_rank, 1 if 8 <= alnum_len <= 11 else 0, ocr_conf)

    def recognize_plate(self, preprocessed_bgr: np.ndarray) -> Dict[str, Any]:
        candidates: List[Dict[str, Any]] = []
        raw_txt, ocr_conf, layout = self._run_rapidocr(preprocessed_bgr)
        if raw_txt:
            candidates.append(
                {
                    "raw": raw_txt,
                    "conf": ocr_conf,
                    "layout": layout,
                    "engine": "rapidocr_onnx",
                    "parsed": parse_indian_plate(raw_txt),
                }
            )

        h, w = preprocessed_bgr.shape[:2]
        aspect_ratio = float(w) / max(1.0, float(h))
        primary_valid = (
            bool(candidates)
            and candidates[0]["parsed"]["verification_status"] == "format_valid"
            and candidates[0]["conf"] >= 0.78
        )
        primary_invalid = not candidates or candidates[0]["parsed"]["verification_status"] != "format_valid"

        # Fast-path: skip expensive extra OCR passes when Pass 1 already got a high-confidence valid plate
        if not primary_valid and (aspect_ratio < 2.6 or (candidates and candidates[0]["layout"] == "two_line")):
            top_img, bot_img = split_two_line_plate(preprocessed_bgr)
            top_txt, top_c, _ = self._run_rapidocr(top_img)
            bot_txt, bot_c, _ = self._run_rapidocr(bot_img)
            if top_txt or bot_txt:
                split_joined = f"{top_txt} {bot_txt}".strip()
                confs = [c for c, t in ((top_c, top_txt), (bot_c, bot_txt)) if t]
                candidates.append(
                    {
                        "raw": split_joined,
                        "conf": round(sum(confs) / len(confs), 4) if confs else 0.0,
                        "layout": "two_line",
                        "engine": "rapidocr_onnx",
                        "parsed": parse_indian_plate(split_joined),
                    }
                )

        if primary_invalid:
            trimmed = trim_hsrp_ind_strip(preprocessed_bgr)
            if trimmed.shape[1] < w:
                t_txt, t_conf, t_layout = self._run_rapidocr(trimmed)
                if t_txt:
                    candidates.append(
                        {
                            "raw": t_txt,
                            "conf": t_conf,
                            "layout": t_layout,
                            "engine": "rapidocr_onnx",
                            "parsed": parse_indian_plate(t_txt),
                        }
                    )

            # Shave outer black bumper/frame & left rivet border if still not strictly valid
            best_so_far = max(candidates, key=lambda c: self._candidate_score(c["parsed"], c["conf"])) if candidates else None
            if not best_so_far or best_so_far["parsed"]["verification_status"] != "format_valid":
                x1, x2 = int(w * 0.07), int(w * 0.96)
                y1, y2 = int(h * 0.05), int(h * 0.95)
                if x2 - x1 > 40 and y2 - y1 > 20:
                    shaved = preprocessed_bgr[y1:y2, x1:x2]
                    s_txt, s_conf, s_layout = self._run_rapidocr(shaved)
                    if s_txt:
                        candidates.append(
                            {
                                "raw": s_txt,
                                "conf": s_conf,
                                "layout": s_layout,
                                "engine": "rapidocr_onnx_border_trim",
                                "parsed": parse_indian_plate(s_txt),
                            }
                        )

        if not candidates:
            retry_img = preprocess_plate_threshold_retry(preprocessed_bgr)
            r_txt, r_conf, r_layout = self._run_rapidocr(retry_img)
            if r_txt:
                candidates.append(
                    {
                        "raw": r_txt,
                        "conf": r_conf,
                        "layout": r_layout,
                        "engine": "rapidocr_onnx_otsu_retry",
                        "parsed": parse_indian_plate(r_txt),
                    }
                )

        best = max(candidates, key=lambda c: self._candidate_score(c["parsed"], c["conf"])) if candidates else None

        # Local Vision LLM fallback (Ollama qwen3-vl:2b) ONLY on uncertain/low-confidence or state-artifact plates
        used_state_fix = bool(
            best and any(n.startswith("state_ocr_fix:") for n in (best["parsed"].get("corrections_applied") or []))
        )
        needs_local_llm = (
            best is None
            or best["parsed"]["verification_status"] != "format_valid"
            or best["conf"] < 0.70
            or len(clean_alnum(best["parsed"].get("corrected_text", ""))) < 4
            or used_state_fix
        )
        if needs_local_llm:
            llm_res = self._local_llm_vision_fallback(preprocessed_bgr)
            if llm_res:
                l_txt, l_conf, l_engine = llm_res
                l_parsed = parse_indian_plate(l_txt)
                # Prefer direct visual LLM read when RapidOCR only passed via state_ocr_fix
                if l_parsed["verification_status"] == "format_valid" or best is None:
                    candidates.append(
                        {
                            "raw": l_txt,
                            "conf": round(l_conf, 4),
                            "layout": best["layout"] if best else ("two_line" if aspect_ratio < 2.3 else "single_line"),
                            "engine": l_engine,
                            "parsed": l_parsed,
                        }
                    )
                    if used_state_fix and not any(
                        n.startswith("state_ocr_fix:") for n in (l_parsed.get("corrections_applied") or [])
                    ):
                        best = candidates[-1]
                    else:
                        best = max(candidates, key=lambda c: self._candidate_score(c["parsed"], c["conf"]))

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


class OfflineANPRService:
    """Orchestrates local Vehicle ANPR + SQLite persistence with zero external dependencies."""

    def __init__(self, database: Optional[SqliteANPRDatabase] = None):
        self.db = database or sqlite_db
        self.detector = OfflineYOLOOBBDetector()
        self.ocr_engine = OfflineRapidOCREngine()
        self._semaphore = asyncio.Semaphore(settings.CONCURRENCY)

    def warm_up(self) -> None:
        self.detector.warm_up()
        self.ocr_engine.warm_up()

    def _run_pipeline_sync(
        self, image_path: str, rec_uuid: str, save_crops: bool = True
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        image_bgr = cv2.imread(image_path)
        if image_bgr is None:
            raise ValueError(f"Could not decode vehicle image: {image_path}")

        detections = self.detector.detect(image_bgr)
        if not detections:
            return {
                "plates": [],
                "processing_ms": int((time.perf_counter() - t0) * 1000),
                "status": "no_plate_detected",
            }

        plates_output: List[Dict[str, Any]] = []
        for idx, det in enumerate(detections):
            crop_bgr, angle_deg, warp_applied = crop_and_deskew_plate(
                image_bgr, det.obb_points, pad_ratio=0.065
            )
            preprocessed_bgr = preprocess_plate_image(crop_bgr)

            crop_path = ""
            preprocessed_path = ""
            if save_crops:
                crop_path = str((settings.STORAGE_DIR / "crops" / f"{rec_uuid}_plate_{idx}.png").resolve())
                preprocessed_path = str(
                    (settings.STORAGE_DIR / "preprocessed" / f"{rec_uuid}_plate_{idx}_crisp.png").resolve()
                )
                cv2.imwrite(crop_path, crop_bgr)
                cv2.imwrite(preprocessed_path, preprocessed_bgr)

            ocr_res = self.ocr_engine.recognize_plate(preprocessed_bgr)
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
                    "engine_used": ocr_res["engine"],
                    "bbox": det.bbox,
                    "obb_points": det.obb_points,
                    "tilt_angle_deg": angle_deg,
                    "perspective_warped": warp_applied,
                    "crop_path": crop_path,
                    "preprocessed_path": preprocessed_path,
                }
            )

        any_valid = any(p["verification_status"] == "format_valid" for p in plates_output)
        return {
            "plates": plates_output,
            "processing_ms": int((time.perf_counter() - t0) * 1000),
            "status": "completed" if any_valid else "needs_review",
        }

    @staticmethod
    def format_api_response(rec_record: Dict[str, Any]) -> Dict[str, Any]:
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
                "ocr": {"raw_text": "", "corrected_text": "", "engine": "none"},
                "detection": {"plate_detected": False, "bbox": [], "obb_points": [], "needs_review": True},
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
    def extract_crop_base64(rec_record: Dict[str, Any]) -> str:
        plates_raw = rec_record.get("plates_records") or []
        if not plates_raw:
            return ""
        primary_rec = plates_raw[0]
        img_path = primary_rec.get("preprocessed_path") or primary_rec.get("crop_path")
        if img_path and os.path.exists(img_path):
            try:
                with open(img_path, "rb") as f:
                    return base64.b64encode(f.read()).decode("ascii")
            except Exception as e:
                logger.warning(f"Failed to base64-encode cropped plate image {img_path}: {e}")
        return ""

    @staticmethod
    def format_structured_response(rec_record: Dict[str, Any]) -> Dict[str, Any]:
        full = OfflineANPRService.format_api_response(rec_record)
        data = full.get("data") or {}
        return {
            "sr_no": rec_record["sr_no"],
            "plate_number": data.get("plate_number") or "",
            "formatted_plate": data.get("formatted_plate") or "",
            "cropped_image_base64": OfflineANPRService.extract_crop_base64(rec_record),
        }

    def process_image_sync(
        self,
        image_bytes: bytes,
        filename: str,
        save_crops: Optional[bool] = None,
        include_crop_base64: bool = False,
    ) -> Dict[str, Any]:
        settings.ensure_dirs()
        rec_uuid = str(uuid.uuid4())
        safe_name = f"{rec_uuid}_{os.path.basename(filename or 'vehicle.jpg')}"
        orig_path = str((settings.STORAGE_DIR / "originals" / safe_name).resolve())
        with open(orig_path, "wb") as f:
            f.write(image_bytes)

        keep_crops = settings.SAVE_CROPS if save_crops is None else save_crops
        pipeline_res = self._run_pipeline_sync(orig_path, rec_uuid, keep_crops)

        plates = pipeline_res["plates"]
        rec_data = {
            "id": rec_uuid,
            "filename": filename or "vehicle.jpg",
            "original_image_path": orig_path,
            "status": pipeline_res["status"],
            "total_plates": len(plates),
            "primary_plate": plates[0]["plate_number"] if plates else None,
            "processing_ms": pipeline_res["processing_ms"],
            "result_json": {"plates": plates},
        }
        saved_rec = self.db.save_recognition(rec_data, plates)
        resp = self.format_api_response(saved_rec)
        if include_crop_base64:
            resp["cropped_image_base64"] = self.extract_crop_base64(saved_rec)
        return resp

    async def process_image(
        self, image_bytes: bytes, filename: str, save_crops: Optional[bool] = None
    ) -> Dict[str, Any]:
        async with self._semaphore:
            return await asyncio.to_thread(
                self.process_image_sync, image_bytes, filename, save_crops, False
            )


anpr_service = OfflineANPRService()
