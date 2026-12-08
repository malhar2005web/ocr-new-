import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
import asyncpg
from app.core.config import settings
from app.core.logging import logger

class DatabaseManager:
    def __init__(self):
        self.pool: Optional[asyncpg.Pool] = None
        self._fallback_store: Dict[str, Dict[str, Any]] = {}
        self._fallback_audit: List[Dict[str, Any]] = []
        self._fallback_chunks: List[Dict[str, Any]] = []
        self._fallback_vehicles: Dict[int, Dict[str, Any]] = {}
        self._fallback_vehicle_plates: List[Dict[str, Any]] = []
        self._fallback_vehicle_seq: int = 1000
        self.is_connected = False

    async def connect(self):
        try:
            self.pool = await asyncpg.create_pool(
                dsn=settings.DATABASE_URL,
                min_size=1,
                max_size=10,
                timeout=5.0
            )
            self.is_connected = True
            logger.info("Connected to PostgreSQL successfully.")
            await self._initialize_schema()
        except Exception as e:
            self.is_connected = False
            logger.warning(
                f"PostgreSQL connection failed ({e}). Running in resilient local memory mode. "
                "All extractions will persist during server session."
            )

    async def disconnect(self):
        if self.pool:
            await self.pool.close()
            self.is_connected = False
            logger.info("Closed PostgreSQL connection pool.")

    async def _initialize_schema(self):
        if not self.pool:
            return
        schema_path = Path(__file__).parent / "schema.sql"
        if schema_path.exists():
            try:
                schema_sql = schema_path.read_text(encoding="utf-8")
                async with self.pool.acquire() as conn:
                    await conn.execute(schema_sql)
                    # Ensure sr_no serial column and manual review columns exist on existing PostgreSQL tables
                    await conn.execute("""
                        DO $$ 
                        BEGIN 
                            IF NOT EXISTS (
                                SELECT 1 FROM information_schema.columns 
                                WHERE table_name = 'documents' AND column_name = 'sr_no'
                            ) THEN 
                                ALTER TABLE documents ADD COLUMN sr_no SERIAL;
                                CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_sr_no ON documents(sr_no);
                            END IF; 
                        END $$;
                    """)
                    await conn.execute("""
                        ALTER TABLE vehicle_plates ADD COLUMN IF NOT EXISTS state_code VARCHAR(16);
                        ALTER TABLE vehicle_plates ADD COLUMN IF NOT EXISTS rto_code VARCHAR(16);
                        ALTER TABLE vehicle_plates ADD COLUMN IF NOT EXISTS series VARCHAR(16);
                        ALTER TABLE vehicle_plates ADD COLUMN IF NOT EXISTS number VARCHAR(16);
                    """)
                logger.info("PostgreSQL schema initialized successfully.")
            except Exception as e:
                logger.error(f"Failed to execute schema.sql: {e}")

    async def save_document(self, doc_data: Dict[str, Any]) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        doc_data.setdefault("created_at", now)
        doc_data.setdefault("updated_at", now)
        doc_id = doc_data["id"]

        if self.is_connected and self.pool:
            query = """
            INSERT INTO documents (
                id, filename, file_type, file_path, file_size, document_type,
                status, page_count, raw_text, normalized_json, metadata_json,
                error_message, created_at, updated_at
            ) VALUES (
                $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14
            )
            ON CONFLICT (id) DO UPDATE SET
                document_type = EXCLUDED.document_type,
                status = EXCLUDED.status,
                page_count = EXCLUDED.page_count,
                raw_text = EXCLUDED.raw_text,
                normalized_json = EXCLUDED.normalized_json,
                metadata_json = EXCLUDED.metadata_json,
                error_message = EXCLUDED.error_message,
                updated_at = EXCLUDED.updated_at
            RETURNING *;
            """
            try:
                async with self.pool.acquire() as conn:
                    row = await conn.fetchrow(
                        query,
                        doc_data.get("id"),
                        doc_data.get("filename"),
                        doc_data.get("file_type"),
                        doc_data.get("file_path"),
                        doc_data.get("file_size"),
                        doc_data.get("document_type", "unclassified"),
                        doc_data.get("status", "pending"),
                        doc_data.get("page_count", 1),
                        doc_data.get("raw_text", ""),
                        json.dumps(doc_data.get("normalized_json") or {}),
                        json.dumps(doc_data.get("metadata_json") or {}),
                        doc_data.get("error_message"),
                        doc_data["created_at"],
                        doc_data["updated_at"]
                    )
                    return dict(row) if row else doc_data
            except Exception as e:
                logger.error(f"PostgreSQL save_document failed: {e}. Fallback to memory.")

        # In-memory storage fallback
        if "sr_no" not in doc_data:
            doc_data["sr_no"] = len(self._fallback_store) + 1
        self._fallback_store[doc_id] = doc_data
        return doc_data

    async def get_document(self, doc_id: str) -> Optional[Dict[str, Any]]:
        clean_id = str(doc_id).strip()
        if self.is_connected and self.pool:
            try:
                async with self.pool.acquire() as conn:
                    row = None
                    if clean_id.isdigit():
                        row = await conn.fetchrow("SELECT * FROM documents WHERE sr_no = $1 LIMIT 1;", int(clean_id))
                    if not row:
                        row = await conn.fetchrow("SELECT * FROM documents WHERE id = $1 LIMIT 1;", clean_id)
                    if row:
                        d = dict(row)
                        if isinstance(d.get("normalized_json"), str):
                            d["normalized_json"] = json.loads(d["normalized_json"])
                        if isinstance(d.get("metadata_json"), str):
                            d["metadata_json"] = json.loads(d["metadata_json"])
                        return d
            except Exception as e:
                logger.error(f"PostgreSQL get_document failed: {e}")

        # In-memory fallback
        if clean_id.isdigit():
            target_sr = int(clean_id)
            for d in self._fallback_store.values():
                if d.get("sr_no") == target_sr:
                    return d
        return self._fallback_store.get(clean_id)

    async def list_documents(
        self,
        document_type: Optional[str] = None,
        filename: Optional[str] = None,
        status: Optional[str] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        page: int = 1,
        limit: int = 20,
        sort_by: str = "created_at",
        sort_order: str = "DESC"
    ) -> Dict[str, Any]:
        offset = (page - 1) * limit

        if self.is_connected and self.pool:
            where_clauses = ["1=1"]
            params = []
            idx = 1

            if document_type:
                where_clauses.append(f"document_type = ${idx}")
                params.append(document_type)
                idx += 1
            if filename:
                where_clauses.append(f"filename ILIKE ${idx}")
                params.append(f"%{filename}%")
                idx += 1
            if status:
                where_clauses.append(f"status = ${idx}")
                params.append(status)
                idx += 1

            order_field = "created_at" if sort_by not in ["created_at", "filename", "status"] else sort_by
            order_dir = "ASC" if sort_order.upper() == "ASC" else "DESC"

            where_sql = " AND ".join(where_clauses)
            count_query = f"SELECT COUNT(*) FROM documents WHERE {where_sql};"
            data_query = f"""
                SELECT * FROM documents
                WHERE {where_sql}
                ORDER BY {order_field} {order_dir}
                LIMIT ${idx} OFFSET ${idx + 1};
            """

            try:
                async with self.pool.acquire() as conn:
                    total = await conn.fetchval(count_query, *params)
                    rows = await conn.fetch(data_query, *params, limit, offset)
                    docs = []
                    for r in rows:
                        d = dict(r)
                        if isinstance(d.get("normalized_json"), str):
                            d["normalized_json"] = json.loads(d["normalized_json"])
                        if isinstance(d.get("metadata_json"), str):
                            d["metadata_json"] = json.loads(d["metadata_json"])
                        docs.append(d)
                    return {"documents": docs, "total": total, "page": page, "limit": limit}
            except Exception as e:
                logger.error(f"PostgreSQL list_documents error: {e}")

        # In-memory fallback
        all_docs = list(self._fallback_store.values())
        for idx, d in enumerate(all_docs, start=1):
            if "sr_no" not in d or d["sr_no"] is None:
                d["sr_no"] = idx
        if document_type:
            all_docs = [d for d in all_docs if d.get("document_type") == document_type]
        if filename:
            all_docs = [d for d in all_docs if filename.lower() in (d.get("filename") or "").lower()]
        if status:
            all_docs = [d for d in all_docs if d.get("status") == status]

        total = len(all_docs)
        reverse = sort_order.upper() != "ASC"
        all_docs.sort(key=lambda x: str(x.get("created_at") or ""), reverse=reverse)
        paged = all_docs[offset: offset + limit]

        return {"documents": paged, "total": total, "page": page, "limit": limit}

    async def save_chunks(self, doc_id: str, chunks: List[Dict[str, Any]]):
        if not chunks:
            return
        if self.is_connected and self.pool:
            query = """
            INSERT INTO document_chunks (document_id, page_number, chunk_index, content, embedding)
            VALUES ($1, $2, $3, $4, $5);
            """
            try:
                async with self.pool.acquire() as conn:
                    for ch in chunks:
                        await conn.execute(
                            query,
                            doc_id,
                            ch.get("page_number", 1),
                            ch.get("chunk_index", 0),
                            ch.get("content", ""),
                            json.dumps(ch.get("embedding") or {})
                        )
            except Exception as e:
                logger.error(f"PostgreSQL save_chunks failed: {e}")

        for ch in chunks:
            self._fallback_chunks.append({
                "document_id": doc_id,
                "page_number": ch.get("page_number", 1),
                "chunk_index": ch.get("chunk_index", 0),
                "content": ch.get("content", "")
            })

    async def get_chunks(self, doc_id: str) -> List[Dict[str, Any]]:
        if self.is_connected and self.pool:
            query = "SELECT * FROM document_chunks WHERE document_id = $1 ORDER BY chunk_index ASC;"
            try:
                async with self.pool.acquire() as conn:
                    rows = await conn.fetch(query, doc_id)
                    return [dict(r) for r in rows]
            except Exception as e:
                logger.error(f"PostgreSQL get_chunks error: {e}")

        return [c for c in self._fallback_chunks if c["document_id"] == doc_id]

    async def save_audit(self, doc_id: str, action: str, details: Dict[str, Any]):
        now = datetime.now(timezone.utc)
        if self.is_connected and self.pool:
            query = "INSERT INTO document_audit (document_id, action, details, created_at) VALUES ($1, $2, $3, $4);"
            try:
                async with self.pool.acquire() as conn:
                    await conn.execute(query, doc_id, action, json.dumps(details), now)
            except Exception as e:
                logger.error(f"PostgreSQL save_audit error: {e}")

        self._fallback_audit.append({
            "document_id": doc_id,
            "action": action,
            "details": details,
            "created_at": now
        })

    # --- Isolated Vehicle ANPR Persistence Methods ---

    async def save_vehicle_recognition(
        self,
        rec_data: Dict[str, Any],
        plates: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Persist a vehicle ANPR recognition record and its detected plates."""
        now = datetime.now(timezone.utc)
        rec_data.setdefault("created_at", now)

        if self.is_connected and self.pool:
            rec_query = """
            INSERT INTO vehicle_recognition (
                id, filename, original_image_path, status, total_plates,
                primary_plate, processing_ms, result_json, created_at
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            RETURNING *;
            """
            plate_query = """
            INSERT INTO vehicle_plates (
                recognition_sr_no, plate_index, plate_number, formatted_plate,
                state_code, rto_code, series, number,
                raw_ocr, corrected_ocr, plate_layout, detection_confidence,
                ocr_confidence, verification_status, bbox, obb_points,
                crop_path, preprocessed_path, engine_used, created_at
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18, $19, $20);
            """
            try:
                async with self.pool.acquire() as conn:
                    async with conn.transaction():
                        row = await conn.fetchrow(
                            rec_query,
                            rec_data["id"],
                            rec_data["filename"],
                            rec_data["original_image_path"],
                            rec_data.get("status", "completed"),
                            rec_data.get("total_plates", len(plates)),
                            rec_data.get("primary_plate"),
                            rec_data.get("processing_ms", 0),
                            json.dumps(rec_data.get("result_json") or {}),
                            rec_data["created_at"],
                        )
                        rec = dict(row)
                        if isinstance(rec.get("result_json"), str):
                            rec["result_json"] = json.loads(rec["result_json"])
                        sr_no = rec["sr_no"]

                        for idx, p in enumerate(plates):
                            await conn.execute(
                                plate_query,
                                sr_no,
                                p.get("plate_index", idx),
                                p.get("plate_number"),
                                p.get("formatted_plate"),
                                p.get("state_code"),
                                p.get("rto_code"),
                                p.get("series"),
                                p.get("number"),
                                p.get("raw_ocr"),
                                p.get("corrected_ocr"),
                                p.get("plate_layout"),
                                float(p.get("detection_confidence", 0.0)),
                                float(p.get("ocr_confidence", 0.0)),
                                p.get("verification_status"),
                                json.dumps(p.get("bbox") or []),
                                json.dumps(p.get("obb_points") or []),
                                p.get("crop_path"),
                                p.get("preprocessed_path"),
                                p.get("engine_used"),
                                now,
                            )
                        rec["plates_records"] = plates
                        return rec
            except Exception as e:
                logger.error(f"PostgreSQL save_vehicle_recognition failed: {e}. Fallback to memory.")

        # In-memory fallback
        self._fallback_vehicle_seq += 1
        sr_no = self._fallback_vehicle_seq
        rec_copy = dict(rec_data)
        rec_copy["sr_no"] = sr_no
        stored_plates = []
        for idx, p in enumerate(plates):
            pc = dict(p)
            pc["recognition_sr_no"] = sr_no
            pc["plate_index"] = p.get("plate_index", idx)
            pc["created_at"] = now
            self._fallback_vehicle_plates.append(pc)
            stored_plates.append(pc)
        rec_copy["plates_records"] = stored_plates
        self._fallback_vehicles[sr_no] = rec_copy
        return rec_copy

    async def get_vehicle_by_sr_no(self, sr_no: int) -> Optional[Dict[str, Any]]:
        """Retrieve a vehicle recognition record and its detected plates by SR NO."""
        if self.is_connected and self.pool:
            try:
                async with self.pool.acquire() as conn:
                    rec_row = await conn.fetchrow(
                        "SELECT * FROM vehicle_recognition WHERE sr_no = $1;", sr_no
                    )
                    if not rec_row:
                        return None
                    rec = dict(rec_row)
                    if isinstance(rec.get("result_json"), str):
                        rec["result_json"] = json.loads(rec["result_json"])

                    plate_rows = await conn.fetch(
                        "SELECT * FROM vehicle_plates WHERE recognition_sr_no = $1 ORDER BY plate_index ASC;",
                        sr_no,
                    )
                    plates = []
                    for r in plate_rows:
                        pd = dict(r)
                        for jf in ("bbox", "obb_points"):
                            if isinstance(pd.get(jf), str):
                                pd[jf] = json.loads(pd[jf])
                        plates.append(pd)
                    rec["plates_records"] = plates
                    return rec
            except Exception as e:
                logger.error(f"PostgreSQL get_vehicle_by_sr_no failed: {e}")

        rec = self._fallback_vehicles.get(sr_no)
        if not rec:
            return None
        out = dict(rec)
        out["plates_records"] = [
            p for p in self._fallback_vehicle_plates if p.get("recognition_sr_no") == sr_no
        ]
        return out

    async def get_vehicles_by_plate(self, plate_number: str, limit: int = 25) -> List[Dict[str, Any]]:
        """Search latest-first vehicle recognition history by normalized registration number."""
        normalized = "".join(ch for ch in plate_number.upper() if ch.isalnum())
        if not normalized:
            return []

        if self.is_connected and self.pool:
            query = """
            SELECT DISTINCT vr.sr_no, vr.created_at
            FROM vehicle_recognition vr
            JOIN vehicle_plates vp ON vp.recognition_sr_no = vr.sr_no
            WHERE REPLACE(REPLACE(UPPER(COALESCE(vp.plate_number, '')), ' ', ''), '-', '') = $1
            ORDER BY vr.created_at DESC
            LIMIT $2;
            """
            try:
                async with self.pool.acquire() as conn:
                    rows = await conn.fetch(query, normalized, limit)
                    results = []
                    for r in rows:
                        full_rec = await self.get_vehicle_by_sr_no(r["sr_no"])
                        if full_rec:
                            results.append(full_rec)
                    return results
            except Exception as e:
                logger.error(f"PostgreSQL get_vehicles_by_plate failed: {e}")

        matched_srs = []
        seen = set()
        for p in self._fallback_vehicle_plates:
            pn = "".join(ch for ch in (p.get("plate_number") or "").upper() if ch.isalnum())
            sr = p.get("recognition_sr_no")
            if pn == normalized and sr not in seen:
                seen.add(sr)
                matched_srs.append(sr)

        results = []
        for sr in matched_srs:
            rec = await self.get_vehicle_by_sr_no(sr)
            if rec:
                results.append(rec)
        results.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        return results[:limit]

    async def list_vehicle_recognitions(self, page: int = 1, limit: int = 20) -> Dict[str, Any]:
        """List recent vehicle recognition records ordered latest-first."""
        offset = (page - 1) * limit
        if self.is_connected and self.pool:
            try:
                async with self.pool.acquire() as conn:
                    total = await conn.fetchval("SELECT COUNT(*) FROM vehicle_recognition;")
                    rows = await conn.fetch(
                        "SELECT sr_no FROM vehicle_recognition ORDER BY sr_no DESC LIMIT $1 OFFSET $2;",
                        limit,
                        offset,
                    )
                    recs = []
                    for r in rows:
                        full_rec = await self.get_vehicle_by_sr_no(r["sr_no"])
                        if full_rec:
                            recs.append(full_rec)
                    return {"records": recs, "total": total, "page": page, "limit": limit}
            except Exception as e:
                logger.error(f"PostgreSQL list_vehicle_recognitions error: {e}")

        all_recs = sorted(
            self._fallback_vehicles.values(),
            key=lambda x: int(x.get("sr_no") or 0),
            reverse=True,
        )
        paged = all_recs[offset : offset + limit]
        enriched = []
        for r in paged:
            full = await self.get_vehicle_by_sr_no(r["sr_no"])
            if full:
                enriched.append(full)
        return {"records": enriched, "total": len(all_recs), "page": page, "limit": limit}

    async def update_vehicle_plate_review(
        self,
        sr_no: int,
        plate_index: int,
        updates: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Persists manual review corrections for a vehicle plate and updates record status."""
        now = datetime.now(timezone.utc)
        rec_status = updates.get("record_status", "completed")

        if self.is_connected and self.pool:
            try:
                async with self.pool.acquire() as conn:
                    async with conn.transaction():
                        existing_rec = await conn.fetchrow(
                            "SELECT * FROM vehicle_recognition WHERE sr_no = $1;", sr_no
                        )
                        if not existing_rec:
                            return None

                        existing_plate = await conn.fetchrow(
                            "SELECT * FROM vehicle_plates WHERE recognition_sr_no = $1 AND plate_index = $2;",
                            sr_no,
                            plate_index,
                        )
                        if existing_plate:
                            await conn.execute(
                                """
                                UPDATE vehicle_plates SET
                                    plate_number = $1,
                                    formatted_plate = $2,
                                    state_code = $3,
                                    rto_code = $4,
                                    series = $5,
                                    number = $6,
                                    corrected_ocr = $7,
                                    plate_layout = $8,
                                    verification_status = $9,
                                    engine_used = $10
                                WHERE recognition_sr_no = $11 AND plate_index = $12;
                                """,
                                updates.get("plate_number"),
                                updates.get("formatted_plate"),
                                updates.get("state_code"),
                                updates.get("rto_code"),
                                updates.get("series"),
                                updates.get("number"),
                                updates.get("plate_number"),
                                updates.get("plate_layout"),
                                updates.get("verification_status", "manually_verified"),
                                updates.get("engine_used", "manual_review"),
                                sr_no,
                                plate_index,
                            )
                        else:
                            await conn.execute(
                                """
                                INSERT INTO vehicle_plates (
                                    recognition_sr_no, plate_index, plate_number, formatted_plate,
                                    state_code, rto_code, series, number,
                                    raw_ocr, corrected_ocr, plate_layout, detection_confidence,
                                    ocr_confidence, verification_status, bbox, obb_points,
                                    crop_path, preprocessed_path, engine_used, created_at
                                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, 0.0, 1.0, $12, '[]', '[]', '', '', $13, $14);
                                """,
                                sr_no,
                                plate_index,
                                updates.get("plate_number"),
                                updates.get("formatted_plate"),
                                updates.get("state_code"),
                                updates.get("rto_code"),
                                updates.get("series"),
                                updates.get("number"),
                                updates.get("raw_ocr", ""),
                                updates.get("plate_number"),
                                updates.get("plate_layout", "two_line"),
                                updates.get("verification_status", "manually_verified"),
                                updates.get("engine_used", "manual_review"),
                                now,
                            )

                        if plate_index == 0:
                            await conn.execute(
                                """
                                UPDATE vehicle_recognition SET
                                    status = $1,
                                    primary_plate = $2,
                                    total_plates = GREATEST(total_plates, 1)
                                WHERE sr_no = $3;
                                """,
                                rec_status,
                                updates.get("plate_number"),
                                sr_no,
                            )
                        else:
                            await conn.execute(
                                "UPDATE vehicle_recognition SET status = $1 WHERE sr_no = $2;",
                                rec_status,
                                sr_no,
                            )

                return await self.get_vehicle_by_sr_no(sr_no)
            except Exception as e:
                logger.error(f"PostgreSQL update_vehicle_plate_review failed: {e}")

        # In-memory fallback
        rec = self._fallback_vehicles.get(sr_no)
        if not rec:
            return None

        target_plate = None
        for p in self._fallback_vehicle_plates:
            if p.get("recognition_sr_no") == sr_no and int(p.get("plate_index", 0)) == plate_index:
                target_plate = p
                break

        if target_plate is None:
            target_plate = {
                "recognition_sr_no": sr_no,
                "plate_index": plate_index,
                "raw_ocr": "",
                "detection_confidence": 0.0,
                "ocr_confidence": 1.0,
                "bbox": [],
                "obb_points": [],
                "crop_path": "",
                "preprocessed_path": "",
                "created_at": now,
            }
            self._fallback_vehicle_plates.append(target_plate)

        target_plate["plate_number"] = updates.get("plate_number")
        target_plate["formatted_plate"] = updates.get("formatted_plate")
        target_plate["state_code"] = updates.get("state_code")
        target_plate["rto_code"] = updates.get("rto_code")
        target_plate["series"] = updates.get("series")
        target_plate["number"] = updates.get("number")
        target_plate["corrected_ocr"] = updates.get("plate_number")
        target_plate["plate_layout"] = updates.get("plate_layout")
        target_plate["verification_status"] = updates.get("verification_status", "manually_verified")
        target_plate["engine_used"] = updates.get("engine_used", "manual_review")

        rec["status"] = rec_status
        rec["total_plates"] = max(int(rec.get("total_plates") or 0), 1)
        if plate_index == 0:
            rec["primary_plate"] = updates.get("plate_number")

        return await self.get_vehicle_by_sr_no(sr_no)

db = DatabaseManager()

