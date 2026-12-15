import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from anpr_offline.config import logger, settings


class SqliteANPRDatabase:
    """
    Thread-safe local SQLite persistence for the standalone offline Vehicle ANPR service.
    Requires zero external database server installation on client PCs.
    """

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path or settings.DB_PATH).resolve()
        self._lock = threading.RLock()
        self._init_schema()

    def reconfigure(self, db_path: Path) -> None:
        """Points this DB instance to a new SQLite file (used by automated tests)."""
        with self._lock:
            self.db_path = Path(db_path).resolve()
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA journal_mode = WAL;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS vehicle_recognition (
                        sr_no INTEGER PRIMARY KEY AUTOINCREMENT,
                        id TEXT UNIQUE NOT NULL,
                        filename TEXT NOT NULL,
                        original_image_path TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'completed',
                        total_plates INTEGER NOT NULL DEFAULT 0,
                        primary_plate TEXT,
                        processing_ms INTEGER DEFAULT 0,
                        result_json TEXT DEFAULT '{}',
                        created_at TEXT NOT NULL
                    );
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS vehicle_plates (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        recognition_sr_no INTEGER NOT NULL
                            REFERENCES vehicle_recognition(sr_no) ON DELETE CASCADE,
                        plate_index INTEGER NOT NULL DEFAULT 0,
                        plate_number TEXT,
                        formatted_plate TEXT,
                        state_code TEXT,
                        rto_code TEXT,
                        series TEXT,
                        number TEXT,
                        plate_layout TEXT,
                        confidence REAL DEFAULT 0.0,
                        detection_confidence REAL DEFAULT 0.0,
                        ocr_confidence REAL DEFAULT 0.0,
                        verification_status TEXT DEFAULT 'uncertain',
                        raw_ocr TEXT,
                        corrected_ocr TEXT,
                        engine_used TEXT DEFAULT 'rapidocr_onnx',
                        bbox_json TEXT DEFAULT '[]',
                        obb_points_json TEXT DEFAULT '[]',
                        crop_path TEXT,
                        preprocessed_path TEXT,
                        UNIQUE(recognition_sr_no, plate_index)
                    );
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_vp_plate_number ON vehicle_plates(plate_number);"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_vp_rec_sr ON vehicle_plates(recognition_sr_no);"
                )
                conn.commit()
        logger.info(f"Offline SQLite DB initialized at {self.db_path}")

    @staticmethod
    def _hydrate_plate(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["bbox"] = json.loads(d.pop("bbox_json", "[]") or "[]")
        d["obb_points"] = json.loads(d.pop("obb_points_json", "[]") or "[]")
        return d

    @staticmethod
    def _hydrate_record(row: sqlite3.Row, plates: List[Dict[str, Any]]) -> Dict[str, Any]:
        d = dict(row)
        d["result_json"] = json.loads(d.get("result_json") or "{}")
        d["plates_records"] = plates
        return d

    def save_recognition(self, rec_data: Dict[str, Any], plates: List[Dict[str, Any]]) -> Dict[str, Any]:
        created_at = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO vehicle_recognition (
                        id, filename, original_image_path, status, total_plates,
                        primary_plate, processing_ms, result_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        rec_data["id"],
                        rec_data.get("filename") or "vehicle.jpg",
                        rec_data.get("original_image_path") or "",
                        rec_data.get("status") or "completed",
                        int(rec_data.get("total_plates", len(plates))),
                        rec_data.get("primary_plate"),
                        int(rec_data.get("processing_ms", 0)),
                        json.dumps(rec_data.get("result_json") or {}),
                        created_at,
                    ),
                )
                sr_no = int(cur.lastrowid)

                for idx, p in enumerate(plates):
                    conn.execute(
                        """
                        INSERT INTO vehicle_plates (
                            recognition_sr_no, plate_index, plate_number, formatted_plate,
                            state_code, rto_code, series, number, plate_layout,
                            confidence, detection_confidence, ocr_confidence,
                            verification_status, raw_ocr, corrected_ocr, engine_used,
                            bbox_json, obb_points_json, crop_path, preprocessed_path
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            sr_no,
                            int(p.get("plate_index", idx)),
                            p.get("plate_number") or "",
                            p.get("formatted_plate") or "",
                            p.get("state_code"),
                            p.get("rto_code"),
                            p.get("series"),
                            p.get("number"),
                            p.get("plate_layout") or "unknown",
                            float(p.get("confidence", 0.0)),
                            float(p.get("detection_confidence", 0.0)),
                            float(p.get("ocr_confidence", 0.0)),
                            p.get("verification_status") or "uncertain",
                            p.get("raw_ocr") or "",
                            p.get("corrected_ocr") or "",
                            p.get("engine_used") or "rapidocr_onnx",
                            json.dumps(p.get("bbox") or []),
                            json.dumps(p.get("obb_points") or []),
                            p.get("crop_path") or "",
                            p.get("preprocessed_path") or "",
                        ),
                    )
                conn.commit()
        return self.get_by_sr_no(sr_no)

    def get_by_sr_no(self, sr_no: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                rec_row = conn.execute(
                    "SELECT * FROM vehicle_recognition WHERE sr_no = ?;", (sr_no,)
                ).fetchone()
                if not rec_row:
                    return None
                plate_rows = conn.execute(
                    "SELECT * FROM vehicle_plates WHERE recognition_sr_no = ? ORDER BY plate_index ASC;",
                    (sr_no,),
                ).fetchall()
                plates = [self._hydrate_plate(r) for r in plate_rows]
                return self._hydrate_record(rec_row, plates)

    def get_by_plate(self, plate_query: str, limit: int = 25) -> List[Dict[str, Any]]:
        cleaned = "".join(ch for ch in (plate_query or "").upper() if ch.isalnum())
        if not cleaned:
            return []
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT DISTINCT vr.sr_no
                    FROM vehicle_recognition vr
                    JOIN vehicle_plates vp ON vp.recognition_sr_no = vr.sr_no
                    WHERE UPPER(vp.plate_number) LIKE ?
                       OR UPPER(COALESCE(vr.primary_plate, '')) LIKE ?
                    ORDER BY vr.sr_no DESC
                    LIMIT ?;
                    """,
                    (f"%{cleaned}%", f"%{cleaned}%", limit),
                ).fetchall()
        results: List[Dict[str, Any]] = []
        for r in rows:
            rec = self.get_by_sr_no(int(r["sr_no"]))
            if rec:
                results.append(rec)
        return results

    def list_recognitions(self, page: int = 1, limit: int = 20) -> Dict[str, Any]:
        offset = max(0, (page - 1) * limit)
        with self._lock:
            with self._connect() as conn:
                total_row = conn.execute("SELECT COUNT(*) AS cnt FROM vehicle_recognition;").fetchone()
                total = int(total_row["cnt"]) if total_row else 0
                rows = conn.execute(
                    "SELECT sr_no FROM vehicle_recognition ORDER BY sr_no DESC LIMIT ? OFFSET ?;",
                    (limit, offset),
                ).fetchall()
        records: List[Dict[str, Any]] = []
        for r in rows:
            rec = self.get_by_sr_no(int(r["sr_no"]))
            if rec:
                records.append(rec)
        return {"total": total, "page": page, "limit": limit, "records": records}

    def update_plate_review(
        self, sr_no: int, plate_index: int, updates: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                rec_row = conn.execute(
                    "SELECT * FROM vehicle_recognition WHERE sr_no = ?;", (sr_no,)
                ).fetchone()
                if not rec_row:
                    return None

                existing_plate = conn.execute(
                    "SELECT * FROM vehicle_plates WHERE recognition_sr_no = ? AND plate_index = ?;",
                    (sr_no, plate_index),
                ).fetchone()

                if existing_plate:
                    conn.execute(
                        """
                        UPDATE vehicle_plates SET
                            plate_number = ?,
                            formatted_plate = ?,
                            state_code = ?,
                            rto_code = ?,
                            series = ?,
                            number = ?,
                            plate_layout = ?,
                            verification_status = ?,
                            engine_used = ?,
                            corrected_ocr = ?
                        WHERE recognition_sr_no = ? AND plate_index = ?;
                        """,
                        (
                            updates["plate_number"],
                            updates["formatted_plate"],
                            updates.get("state_code"),
                            updates.get("rto_code"),
                            updates.get("series"),
                            updates.get("number"),
                            updates.get("plate_layout") or existing_plate["plate_layout"],
                            updates.get("verification_status", "manually_verified"),
                            updates.get("engine_used", "manual_review"),
                            updates["plate_number"],
                            sr_no,
                            plate_index,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO vehicle_plates (
                            recognition_sr_no, plate_index, plate_number, formatted_plate,
                            state_code, rto_code, series, number, plate_layout,
                            confidence, detection_confidence, ocr_confidence,
                            verification_status, raw_ocr, corrected_ocr, engine_used,
                            bbox_json, obb_points_json, crop_path, preprocessed_path
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1.0, 1.0, 1.0, ?, ?, ?, ?, '[]', '[]', '', '');
                        """,
                        (
                            sr_no,
                            plate_index,
                            updates["plate_number"],
                            updates["formatted_plate"],
                            updates.get("state_code"),
                            updates.get("rto_code"),
                            updates.get("series"),
                            updates.get("number"),
                            updates.get("plate_layout") or "unknown",
                            updates.get("verification_status", "manually_verified"),
                            updates["plate_number"],
                            updates["plate_number"],
                            updates.get("engine_used", "manual_review"),
                        ),
                    )

                rec_status = updates.get("record_status", "completed")
                if plate_index == 0 or not rec_row["primary_plate"]:
                    conn.execute(
                        "UPDATE vehicle_recognition SET primary_plate = ?, status = ? WHERE sr_no = ?;",
                        (updates["plate_number"], rec_status, sr_no),
                    )
                else:
                    conn.execute(
                        "UPDATE vehicle_recognition SET status = ? WHERE sr_no = ?;",
                        (rec_status, sr_no),
                    )
                conn.commit()
        return self.get_by_sr_no(sr_no)


sqlite_db = SqliteANPRDatabase()
