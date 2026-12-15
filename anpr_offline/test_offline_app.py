import os
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _find_sample_vehicle_image() -> Path:
    candidates = [
        REPO_ROOT / "storage" / "vehicles" / "originals" / "5a058030-be94-4135-bb01-4b5f4e008f2c_distant_truck_WB29A0511.jpg",
        REPO_ROOT / "storage" / "vehicles" / "originals" / "5b540f5c-6368-4673-8d95-371b3169ca50_closeup_car_MH02BM5048.jpg",
        REPO_ROOT / "storage" / "vehicles" / "originals" / "12e36a9e-6b29-4c16-9386-a948de5f240b_distant_test.jpg",
    ]
    for p in candidates:
        if p.exists():
            return p
    originals_dir = REPO_ROOT / "storage" / "vehicles" / "originals"
    if originals_dir.exists():
        for f in sorted(originals_dir.glob("*WB29A0511*.jpg")):
            return f
    raise FileNotFoundError("No sample vehicle image found for offline ANPR test.")


def test_offline_anpr_end_to_end():
    from anpr_offline.config import settings
    from anpr_offline.engine import parse_indian_plate
    from anpr_offline.server import app
    from anpr_offline.sqlite_db import sqlite_db

    # Unit check on Indian RTO parser
    parsed = parse_indian_plate("AP 29 AN 0074")
    assert parsed["plate_number"] == "AP29AN0074"
    assert parsed["verification_status"] == "format_valid"

    sample_img = _find_sample_vehicle_image()

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        orig_data_dir = settings.DATA_DIR
        orig_db_path = settings.DB_PATH
        orig_storage_dir = settings.STORAGE_DIR
        orig_yolo_dir = settings.YOLO_CONFIG_DIR

        try:
            settings.DATA_DIR = tmp_path / "anpr_data"
            settings.DB_PATH = settings.DATA_DIR / "test_anpr.db"
            settings.STORAGE_DIR = settings.DATA_DIR / "storage"
            settings.YOLO_CONFIG_DIR = settings.DATA_DIR / ".ultralytics"
            settings.ensure_dirs()
            os.environ["YOLO_CONFIG_DIR"] = str(settings.YOLO_CONFIG_DIR)
            sqlite_db.reconfigure(settings.DB_PATH)

            with TestClient(app) as client:
                # 0. Offline UI root check
                ui_res = client.get("/")
                assert ui_res.status_code == 200
                assert "PCS Vehicle ANPR" in ui_res.text

                # 1. Health check
                h_res = client.get("/health")
                assert h_res.status_code == 200
                h_json = h_res.json()
                assert h_json["mode"] == "offline"
                assert h_json["model_exists"] is True
                assert h_json["yolo_loaded"] is True
                assert h_json["ocr_loaded"] is True

                # 2. Detect & upload
                with open(sample_img, "rb") as f:
                    d_res = client.post(
                        "/api/v1/vehicles/detect",
                        files={"file": (sample_img.name, f, "image/jpeg")},
                    )
                assert d_res.status_code == 200
                d_json = d_res.json()
                assert d_json["success"] is True
                sr_no = d_json["sr_no"]
                assert sr_no >= 1
                assert d_json["total_plates"] >= 1
                assert len(d_json["data"]["plate_number"]) >= 4

                # 3. Alias /upload endpoint check
                with open(sample_img, "rb") as f:
                    u_res = client.post(
                        "/api/v1/vehicles/upload",
                        files={"file": (sample_img.name, f, "image/jpeg")},
                    )
                assert u_res.status_code == 200
                assert u_res.json()["sr_no"] == sr_no + 1

                # 4. Structured endpoint (clean number + base64 crop)
                s_res = client.get(f"/api/v1/vehicles/{sr_no}/structured")
                assert s_res.status_code == 200
                s_json = s_res.json()
                assert s_json["sr_no"] == sr_no
                assert s_json["plate_number"] == d_json["data"]["plate_number"]
                assert len(s_json["cropped_image_base64"]) > 100

                # 5. Crop PNG + Original endpoints
                c_res = client.get(f"/api/v1/vehicles/{sr_no}/crop")
                assert c_res.status_code == 200
                assert c_res.headers["content-type"].startswith("image/png")

                o_res = client.get(f"/api/v1/vehicles/{sr_no}/original")
                assert o_res.status_code == 200

                # 6. Manual review sync check
                r_res = client.post(
                    f"/api/v1/vehicles/{sr_no}/review",
                    json={"plate_index": 0, "plate_number": "MH01EE9714"},
                )
                assert r_res.status_code == 200
                assert r_res.json()["data"]["plate_number"] == "MH01EE9714"
                assert r_res.json()["data"]["formatted_plate"] == "MH 01 EE 9714"

                # 7. Search by plate number after review
                p_res = client.get("/api/v1/vehicles/plate/MH01EE9714")
                assert p_res.status_code == 200
                assert p_res.json()["total"] >= 1
        finally:
            settings.DATA_DIR = orig_data_dir
            settings.DB_PATH = orig_db_path
            settings.STORAGE_DIR = orig_storage_dir
            settings.YOLO_CONFIG_DIR = orig_yolo_dir
            sqlite_db.reconfigure(orig_db_path)
