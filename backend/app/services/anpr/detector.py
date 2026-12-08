import os
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional
import numpy as np

from app.core.config import settings
from app.core.logging import logger


@dataclass
class PlateDetection:
    """Single detected number plate in rotated OBB and axis-aligned coordinates."""
    obb_points: List[List[float]]
    bbox: List[int]
    confidence: float
    class_id: int
    class_name: str
    area: float


class BasePlateDetector(ABC):
    """Abstract detector interface so ONNXRuntime or YOLO backends can swap seamlessly."""

    @abstractmethod
    def detect(self, image_bgr: np.ndarray) -> List[PlateDetection]:
        """Detect license plates in a BGR image sorted by confidence and area."""
        raise NotImplementedError


class YOLOOBBDetector(BasePlateDetector):
    """
    YOLO26n-OBB detector wrapper (`my_model/my_model.pt`).
    Reads `result.obb` (xyxyxyxy, conf, cls) and never assumes `result.boxes`.
    """

    def __init__(
        self,
        model_path: Optional[str] = None,
        imgsz: Optional[int] = None,
        conf: Optional[float] = None,
    ):
        self.model_path = model_path or settings.ANPR_MODEL_PATH
        self.imgsz = imgsz or settings.ANPR_IMGSZ
        self.conf = conf if conf is not None else settings.ANPR_CONF
        self._model = None
        self._lock = threading.Lock()

    def _ensure_model(self):
        if self._model is not None:
            return self._model

        with self._lock:
            if self._model is not None:
                return self._model

            if not os.path.exists(self.model_path):
                raise FileNotFoundError(
                    f"ANPR YOLO26n-OBB model weights not found at: {self.model_path}"
                )

            # Ensure Ultralytics writes config to a writable project directory
            os.makedirs(settings.YOLO_CONFIG_DIR, exist_ok=True)
            os.environ["YOLO_CONFIG_DIR"] = settings.YOLO_CONFIG_DIR

            from ultralytics import YOLO

            logger.info(f"Loading YOLO26n-OBB ANPR model from {self.model_path}...")
            self._model = YOLO(self.model_path)
            logger.info("YOLO26n-OBB ANPR model loaded successfully.")
            return self._model

    def detect(self, image_bgr: np.ndarray) -> List[PlateDetection]:
        if image_bgr is None or image_bgr.size == 0:
            return []

        model = self._ensure_model()
        results = model.predict(
            source=image_bgr,
            imgsz=self.imgsz,
            conf=self.conf,
            verbose=False,
        )
        if not results:
            return []

        result = results[0]
        obb = getattr(result, "obb", None)
        if obb is None or len(obb) == 0:
            return []

        corners_batch = obb.xyxyxyxy.cpu().numpy()
        confs = obb.conf.cpu().numpy()
        cls_ids = obb.cls.cpu().numpy()
        names = getattr(result, "names", None) or {0: "number plate"}

        img_h, img_w = image_bgr.shape[:2]
        detections: List[PlateDetection] = []

        for pts, score, cid in zip(corners_batch, confs, cls_ids):
            pts_arr = np.asarray(pts, dtype=np.float32).reshape(4, 2)
            x1 = max(0, int(np.floor(pts_arr[:, 0].min())))
            y1 = max(0, int(np.floor(pts_arr[:, 1].min())))
            x2 = min(img_w, int(np.ceil(pts_arr[:, 0].max())))
            y2 = min(img_h, int(np.ceil(pts_arr[:, 1].max())))

            # Shoelace area of OBB polygon
            x = pts_arr[:, 0]
            y = pts_arr[:, 1]
            area = float(0.5 * abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))))

            cid_int = int(cid)
            cname = names.get(cid_int, "number plate") if isinstance(names, dict) else "number plate"

            detections.append(
                PlateDetection(
                    obb_points=[[round(float(px), 2), round(float(py), 2)] for px, py in pts_arr],
                    bbox=[x1, y1, x2, y2],
                    confidence=round(float(score), 4),
                    class_id=cid_int,
                    class_name=str(cname),
                    area=round(area, 2),
                )
            )

        # Sort primary plate first: highest detection confidence, tie-break by largest area
        detections.sort(key=lambda d: (d.confidence, d.area), reverse=True)
        return detections
