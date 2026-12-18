import json
import subprocess
import sys
import tempfile
from pathlib import Path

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


def test_offline_cli_and_worker_end_to_end():
    from anpr_offline.engine import parse_indian_plate

    parsed = parse_indian_plate("AP 29 AN 0074")
    assert parsed["plate_number"] == "AP29AN0074"
    assert parsed["verification_status"] == "format_valid"

    # Left rivet/bolt M->H artifact recovery on MH plates
    hh_fix = parse_indian_plate("HH04FD1497")
    assert hh_fix["plate_number"] == "MH04FD1497"
    assert hh_fix["formatted_plate"] == "MH 04 FD 1497"
    assert hh_fix["verification_status"] == "format_valid"

    sample_img = _find_sample_vehicle_image()
    cli_path = REPO_ROOT / "anpr_offline" / "cli.py"

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_anpr.db"

        # 1. CLI --health check
        h_proc = subprocess.run(
            [sys.executable, str(cli_path), "--health", "--db", str(db_path)],
            capture_output=True,
            text=True,
            check=True,
        )
        h_json = json.loads(h_proc.stdout.strip().splitlines()[-1])
        assert h_json["success"] is True
        assert h_json["mode"] == "offline_onnx"
        assert h_json["model_exists"] is True
        assert h_json["yolo_loaded"] is True
        assert h_json["ocr_loaded"] is True

        # 2. CLI --image + --with-crop
        d_proc = subprocess.run(
            [sys.executable, str(cli_path), "--image", str(sample_img), "--with-crop", "--db", str(db_path)],
            capture_output=True,
            text=True,
            check=True,
        )
        d_json = json.loads(d_proc.stdout.strip().splitlines()[-1])
        assert d_json["success"] is True
        sr_no = d_json["sr_no"]
        assert sr_no == 1
        assert d_json["data"]["plate_number"] == "WB29A0511"
        assert d_json["data"]["formatted_plate"] == "WB 29 A 0511"
        assert len(d_json["cropped_image_base64"]) > 100

        # 3. CLI --structured
        s_proc = subprocess.run(
            [sys.executable, str(cli_path), "--image", str(sample_img), "--structured", "--db", str(db_path)],
            capture_output=True,
            text=True,
            check=True,
        )
        s_json = json.loads(s_proc.stdout.strip().splitlines()[-1])
        assert s_json["sr_no"] == 2
        assert s_json["plate_number"] == "WB29A0511"
        assert len(s_json["cropped_image_base64"]) > 100

        # 4. Persistent --worker JSON-line protocol (used by PCS.Anpr.dll)
        worker = subprocess.Popen(
            [sys.executable, str(cli_path), "--worker", "--db", str(db_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            ready_line = worker.stdout.readline().strip()
            ready_json = json.loads(ready_line)
            assert ready_json["ready"] is True

            # Detect via worker
            worker.stdin.write(
                json.dumps(
                    {
                        "id": 1,
                        "action": "detect_file",
                        "image_path": str(sample_img),
                        "with_crop": True,
                    }
                )
                + "\n"
            )
            worker.stdin.flush()
            w_det = json.loads(worker.stdout.readline().strip())
            assert w_det["success"] is True
            assert w_det["sr_no"] == 3
            assert w_det["data"]["plate_number"] == "WB29A0511"

            # Review via worker
            worker.stdin.write(
                json.dumps(
                    {
                        "id": 2,
                        "action": "review",
                        "sr_no": 3,
                        "plate_number": "MH01EE9714",
                    }
                )
                + "\n"
            )
            worker.stdin.flush()
            w_rev = json.loads(worker.stdout.readline().strip())
            assert w_rev["data"]["plate_number"] == "MH01EE9714"
            assert w_rev["data"]["formatted_plate"] == "MH 01 EE 9714"

            # Search via worker
            worker.stdin.write(
                json.dumps({"id": 3, "action": "search", "plate_number": "MH01EE9714"}) + "\n"
            )
            worker.stdin.flush()
            w_src = json.loads(worker.stdout.readline().strip())
            assert w_src["total"] >= 1

            # List via worker
            worker.stdin.write(
                json.dumps({"id": 4, "action": "list", "page": 1, "limit": 10}) + "\n"
            )
            worker.stdin.flush()
            w_lst = json.loads(worker.stdout.readline().strip())
            assert w_lst["total"] >= 3
            assert len(w_lst["records"]) >= 3

            # Shutdown
            worker.stdin.write(json.dumps({"id": 5, "action": "shutdown"}) + "\n")
            worker.stdin.flush()
            w_bye = json.loads(worker.stdout.readline().strip())
            assert w_bye["shutdown"] is True
            worker.wait(timeout=5)
        finally:
            if worker.poll() is None:
                worker.kill()


def test_local_llm_manager_respects_existing_ollama_and_limits():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from anpr_offline.config import settings
    from anpr_offline.local_llm_setup import LocalLLMManager

    class MockOllamaTags(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path == "/api/tags":
                body = json.dumps({"models": [{"name": "qwen3-vl:2b"}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), MockOllamaTags)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    orig_url = settings.OLLAMA_URL
    orig_auto = settings.AUTO_SETUP_LLM
    orig_min_ram = settings.MIN_LLM_RAM_GB
    try:
        # 1. Existing Ollama + qwen3-vl:2b already ready -> must skip download/install and report ready
        settings.OLLAMA_URL = f"http://127.0.0.1:{port}"
        mgr = LocalLLMManager()
        st = mgr.ensure_ready_sync()
        assert st["state"] == "ready"
        assert st["model_ready"] is True
        assert st["model_name"] == "qwen3-vl:2b"

        # 2. Ollama unreachable + AUTO_SETUP_LLM=0 -> skips immediately
        settings.OLLAMA_URL = "http://127.0.0.1:1"
        settings.AUTO_SETUP_LLM = False
        mgr2 = LocalLLMManager()
        st2 = mgr2.ensure_ready_sync()
        assert st2["state"] == "skipped"

        # 3. Ollama unreachable + RAM below threshold -> skips safely
        settings.AUTO_SETUP_LLM = True
        settings.MIN_LLM_RAM_GB = 9999.0
        mgr3 = LocalLLMManager()
        st3 = mgr3.ensure_ready_sync()
        assert st3["state"] == "skipped"
    finally:
        settings.OLLAMA_URL = orig_url
        settings.AUTO_SETUP_LLM = orig_auto
        settings.MIN_LLM_RAM_GB = orig_min_ram
        server.shutdown()
        server.server_close()


def test_local_ollama_vision_fallback():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import numpy as np

    from anpr_offline.config import settings
    from anpr_offline.engine import OfflineRapidOCREngine

    class MockOllamaHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path == "/api/tags":
                body = json.dumps({"models": [{"name": "qwen3-vl:2b"}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            if self.path == "/api/chat":
                length = int(self.headers.get("Content-Length", "0"))
                req_json = json.loads(self.rfile.read(length).decode("utf-8"))
                assert req_json["model"] == "qwen3-vl:2b"
                assert len(req_json["messages"][0]["images"]) == 1
                resp_body = json.dumps(
                    {
                        "message": {
                            "content": json.dumps({"plate_text": "MH 04 FD 1497", "confidence": 0.94})
                        }
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(resp_body)
                return
            self.send_response(404)
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), MockOllamaHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    orig_url = settings.OLLAMA_URL
    try:
        settings.OLLAMA_URL = f"http://127.0.0.1:{port}"
        engine = OfflineRapidOCREngine()
        blank_crop = np.full((80, 220, 3), 255, dtype=np.uint8)
        res = engine.recognize_plate(blank_crop)
        assert res["plate_number"] == "MH04FD1497"
        assert res["formatted_plate"] == "MH 04 FD 1497"
        assert res["verification_status"] == "format_valid"
        assert res["engine"] == "ollama_qwen3-vl:2b"
    finally:
        settings.OLLAMA_URL = orig_url
        server.shutdown()
        server.server_close()
