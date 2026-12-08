import os
import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.services.anpr.parser import parse_indian_plate
from app.services.anpr.preprocessor import (
    crop_and_deskew_plate,
    expand_obb_corners,
    order_obb_corners,
    preprocess_plate_image,
)
from app.services.anpr.service import anpr_service

client = TestClient(app)


def _create_synthetic_vehicle_image(
    plate_lines,
    bg_size=(720, 1280),
    plate_center=(640, 440),
    plate_size=(260, 72),
    angle_deg=0.0,
    plate_color=(245, 245, 245),
    text_color=(15, 15, 15),
):
    """Creates a realistic vehicle scene containing a plate (tilted/distant/2-line)."""
    h, w = bg_size
    canvas = np.full((h, w, 3), (85, 92, 98), dtype=np.uint8)
    # Draw vehicle body / bumper
    cx, cy = plate_center
    pw, ph = plate_size
    cv2.rectangle(canvas, (cx - pw * 2, cy - ph * 3), (cx + pw * 2, cy + ph * 2), (55, 62, 70), -1)

    # Render crisp plate patch first
    patch_w, patch_h = max(320, pw * 2), max(140, ph * 2)
    patch = np.full((patch_h, patch_w, 3), plate_color, dtype=np.uint8)
    cv2.rectangle(patch, (2, 2), (patch_w - 3, patch_h - 3), (30, 30, 30), 3)

    if len(plate_lines) == 1:
        font_scale = 1.65
        thickness = 4
        (tw, th), _ = cv2.getTextSize(plate_lines[0], cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)
        tx = max(12, (patch_w - tw) // 2)
        ty = (patch_h + th) // 2
        cv2.putText(patch, plate_lines[0], (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, font_scale, text_color, thickness, cv2.LINE_AA)
    else:
        for li, line_txt in enumerate(plate_lines[:2]):
            font_scale = 1.25
            thickness = 3
            (tw, th), _ = cv2.getTextSize(line_txt, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)
            tx = max(12, (patch_w - tw) // 2)
            ty = int(patch_h * (0.38 if li == 0 else 0.80))
            cv2.putText(patch, line_txt, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, font_scale, text_color, thickness, cv2.LINE_AA)

    resized_patch = cv2.resize(patch, (pw, ph), interpolation=cv2.INTER_AREA)

    # Place rotated patch onto canvas
    M_rot = cv2.getRotationMatrix2D((pw / 2, ph / 2), angle_deg, 1.0)
    pts_local = np.array([[0, 0], [pw, 0], [pw, ph], [0, ph]], dtype=np.float32)
    pts_rot = cv2.transform(pts_local.reshape(1, -1, 2), M_rot).reshape(4, 2)
    pts_dst = pts_rot + np.array([cx - pw / 2, cy - ph / 2], dtype=np.float32)

    H_mat = cv2.getPerspectiveTransform(pts_local, pts_dst)
    cv2.warpPerspective(
        resized_patch,
        H_mat,
        (w, h),
        dst=canvas,
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_TRANSPARENT,
    )
    return canvas, pts_dst.tolist()


def test_indian_plate_parser_formats():
    p1 = parse_indian_plate("MH 02 BM 5048")
    assert p1["plate_number"] == "MH02BM5048"
    assert p1["formatted_plate"] == "MH 02 BM 5048"
    assert p1["verification_status"] == "format_valid"

    p2 = parse_indian_plate("WB 29\nA 0511")
    assert p2["plate_number"] == "WB29A0511"
    assert p2["state_code"] == "WB"
    assert p2["verification_status"] == "format_valid"

    p3 = parse_indian_plate("IND MH12AB1234")
    assert p3["plate_number"] == "MH12AB1234"
    assert p3["verification_status"] == "format_valid"

    p4 = parse_indian_plate("22 BH 1234 AA")
    assert p4["plate_number"] == "22BH1234AA"
    assert p4["state_code"] == "BH"
    assert p4["verification_status"] == "format_valid"


def test_obb_crop_padding_deskew_and_smart_zoom():
    img, obb_pts = _create_synthetic_vehicle_image(
        ["WB 29", "A 0511"],
        bg_size=(720, 1280),
        plate_center=(640, 420),
        plate_size=(110, 52),
        angle_deg=12.0,
        plate_color=(35, 200, 245),
    )

    ordered = order_obb_corners(np.array(obb_pts))
    expanded = expand_obb_corners(ordered, 1280, 720, pad_ratio=0.065)
    assert expanded.shape == (4, 2)
    assert (expanded[:, 0] >= 0).all() and (expanded[:, 0] < 1280).all()

    crop_bgr, angle_deg, warp_applied = crop_and_deskew_plate(img, obb_pts, pad_ratio=0.065)
    assert warp_applied is True
    assert abs(angle_deg) > 1.5
    assert crop_bgr.shape[0] < 140

    crisp = preprocess_plate_image(crop_bgr)
    # Smart zoom should upscale tiny crop height to >= 140px
    assert crisp.shape[0] >= 140
    assert crisp.shape[2] == 3


def test_vehicle_anpr_endpoints_e2e():
    assert os.path.exists(settings.ANPR_MODEL_PATH), f"Model not found: {settings.ANPR_MODEL_PATH}"

    # 1. Close-up vehicle plate image
    closeup_img, _ = _create_synthetic_vehicle_image(
        ["MH 12 AB 1234"],
        bg_size=(640, 960),
        plate_center=(480, 340),
        plate_size=(340, 88),
        angle_deg=-6.0,
        plate_color=(245, 245, 245),
    )
    ok1, buf1 = cv2.imencode(".jpg", closeup_img)
    assert ok1

    res1 = client.post(
        "/api/v1/vehicles/detect",
        files={"file": ("closeup_test.jpg", buf1.tobytes(), "image/jpeg")},
        data={"debug": "true"},
    )
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["success"] is True
    assert "sr_no" in body1
    sr1 = body1["sr_no"]

    # Retrieve by SR NO
    get_sr = client.get(f"/api/v1/vehicles/{sr1}")
    assert get_sr.status_code == 200
    assert get_sr.json()["sr_no"] == sr1

    # If plate detected, verify crop endpoint & plate search
    if body1["total_plates"] > 0:
        crop_res = client.get(f"/api/v1/vehicles/{sr1}/crop")
        assert crop_res.status_code == 200
        assert crop_res.headers["content-type"] == "image/png"

        plate_num = body1["data"]["plate_number"]
        if plate_num:
            search_res = client.get(f"/api/v1/vehicles/plate/{plate_num}")
            assert search_res.status_code == 200
            assert search_res.json()["total"] >= 1

        struct_res = client.get(f"/api/v1/vehicles/{sr1}/structured")
        assert struct_res.status_code == 200
        s_json = struct_res.json()
        assert set(s_json.keys()) == {"plate_number", "formatted_plate", "cropped_image_base64"}
        assert s_json["plate_number"] == plate_num
        import base64
        decoded = base64.b64decode(s_json["cropped_image_base64"])
        assert decoded.startswith(b"\x89PNG")

        crop_b64_res = client.get(f"/api/v1/vehicles/{sr1}/crop?format=base64")
        assert crop_b64_res.status_code == 200
        assert base64.b64decode(crop_b64_res.json()["image_base64"]).startswith(b"\x89PNG")

        # Manual review correction test
        rev_res = client.post(
            f"/api/v1/vehicles/{sr1}/review",
            json={
                "plate_index": 0,
                "plate_number": "MH01EE9714",
                "formatted_plate": "MH 01 EE 9714",
                "state_code": "MH",
                "rto_code": "01",
                "series": "EE",
                "number": "9714",
                "plate_layout": "two_line",
                "verification_status": "manually_verified",
            },
        )
        assert rev_res.status_code == 200
        rev_body = rev_res.json()
        assert rev_body["status"] == "completed"
        assert rev_body["data"]["plate_number"] == "MH01EE9714"
        assert rev_body["data"]["formatted_plate"] == "MH 01 EE 9714"
        assert rev_body["data"]["state_code"] == "MH"
        assert rev_body["data"]["verification_status"] == "manually_verified"
        assert rev_body["detection"]["needs_review"] is False

        struct_after = client.get(f"/api/v1/vehicles/{sr1}/structured")
        assert struct_after.status_code == 200
        assert struct_after.json()["plate_number"] == "MH01EE9714"

        # Component-only edit fallback test (plate_number unchanged while components updated)
        rev_comp = client.post(
            f"/api/v1/vehicles/{sr1}/review",
            json={
                "plate_index": 0,
                "plate_number": "MH01EE9714",
                "formatted_plate": "MH 01 EE 9714",
                "state_code": "DL",
                "rto_code": "04",
                "series": "AB",
                "number": "1111",
                "plate_layout": "single_line",
                "verification_status": "manually_verified",
            },
        )
        assert rev_comp.status_code == 200
        assert rev_comp.json()["data"]["plate_number"] == "DL04AB1111"
        assert rev_comp.json()["data"]["formatted_plate"] == "DL 04 AB 1111"

    # 2. Distant small 2-line commercial vehicle plate image
    distant_img, _ = _create_synthetic_vehicle_image(
        ["WB 29", "A 0511"],
        bg_size=(960, 1280),
        plate_center=(640, 520),
        plate_size=(110, 58),
        angle_deg=5.0,
        plate_color=(30, 200, 245),
    )
    ok2, buf2 = cv2.imencode(".jpg", distant_img)
    assert ok2

    res2 = client.post(
        "/api/v1/vehicles/detect",
        files={"file": ("distant_test.jpg", buf2.tobytes(), "image/jpeg")},
        data={"debug": "true"},
    )
    assert res2.status_code == 200
    assert res2.json()["success"] is True
