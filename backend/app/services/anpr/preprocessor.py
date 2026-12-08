from typing import List, Tuple
import cv2
import numpy as np


def order_obb_corners(pts: np.ndarray) -> np.ndarray:
    """
    Orders 4 OBB corner points consistently into [TL, TR, BR, BL].
    Sorts clockwise around centroid, then rotates so top-left comes first.
    """
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    centroid = pts.mean(axis=0)
    angles = np.arctan2(pts[:, 1] - centroid[1], pts[:, 0] - centroid[0])
    cw = pts[np.argsort(angles)]  # In image coords (y-down), ascending atan2 is clockwise

    # Top-left corner minimizes (x + y) among upright/tilted plates
    tl_idx = int(np.argmin(cw[:, 0] + cw[:, 1]))
    ordered = np.roll(cw, -tl_idx, axis=0)
    return ordered.astype(np.float32)


def expand_obb_corners(
    ordered_pts: np.ndarray,
    img_w: int,
    img_h: int,
    pad_ratio: float = 0.065,
) -> np.ndarray:
    """
    Expands the 4 ordered OBB corners outward by `pad_ratio` (default 6.5%)
    along the OBB's own local axes and clamps to image bounds.
    """
    tl, tr, br, bl = ordered_pts

    top_vec = tr - tl
    bot_vec = br - bl
    left_vec = bl - tl
    right_vec = br - tr

    exp_tl = tl - pad_ratio * top_vec - pad_ratio * left_vec
    exp_tr = tr + pad_ratio * top_vec - pad_ratio * right_vec
    exp_br = br + pad_ratio * bot_vec + pad_ratio * right_vec
    exp_bl = bl - pad_ratio * bot_vec + pad_ratio * left_vec

    expanded = np.stack([exp_tl, exp_tr, exp_br, exp_bl], axis=0)
    expanded[:, 0] = np.clip(expanded[:, 0], 0, max(0, img_w - 1))
    expanded[:, 1] = np.clip(expanded[:, 1], 0, max(0, img_h - 1))
    return expanded.astype(np.float32)


def crop_and_deskew_plate(
    image_bgr: np.ndarray,
    obb_points: List[List[float]],
    pad_ratio: float = 0.065,
    tilt_threshold_deg: float = 1.5,
) -> Tuple[np.ndarray, float, bool]:
    """
    Extracts the plate region tightly using OBB corners + 5-8% padding.
    Applies 4-point perspective warp when tilted, or padded axis-aligned crop otherwise.
    Returns (crop_bgr, tilt_angle_deg, warp_applied).
    """
    img_h, img_w = image_bgr.shape[:2]
    ordered = order_obb_corners(np.asarray(obb_points, dtype=np.float32))
    expanded = expand_obb_corners(ordered, img_w, img_h, pad_ratio=pad_ratio)
    tl, tr, br, bl = expanded

    top_dx = float(tr[0] - tl[0])
    top_dy = float(tr[1] - tl[1])
    angle_deg = float(np.degrees(np.arctan2(top_dy, top_dx)))

    width_top = float(np.linalg.norm(tr - tl))
    width_bot = float(np.linalg.norm(br - bl))
    height_left = float(np.linalg.norm(bl - tl))
    height_right = float(np.linalg.norm(br - tr))

    target_w = max(16, int(round(max(width_top, width_bot))))
    target_h = max(12, int(round(max(height_left, height_right))))

    if abs(angle_deg) > tilt_threshold_deg or abs(float(tl[0] - bl[0])) > 3.0:
        dst = np.array(
            [
                [0, 0],
                [target_w - 1, 0],
                [target_w - 1, target_h - 1],
                [0, target_h - 1],
            ],
            dtype=np.float32,
        )
        matrix = cv2.getPerspectiveTransform(expanded, dst)
        warped = cv2.warpPerspective(
            image_bgr,
            matrix,
            (target_w, target_h),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REPLICATE,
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
    """
    Optionally trims the leftmost blue HSRP 'IND' band if strongly detected via HSV,
    preventing 'IND' hologram noise from polluting the state code.
    """
    if plate_bgr is None or plate_bgr.size == 0:
        return plate_bgr

    h, w = plate_bgr.shape[:2]
    if w < 60:
        return plate_bgr

    strip_w = max(8, int(w * 0.13))
    left_strip = plate_bgr[:, :strip_w]
    hsv = cv2.cvtColor(left_strip, cv2.COLOR_BGR2HSV)
    blue_mask = cv2.inRange(hsv, np.array([95, 70, 50]), np.array([135, 255, 255]))
    blue_ratio = float(np.count_nonzero(blue_mask)) / float(blue_mask.size)

    if blue_ratio > 0.28:
        trim_x = max(4, int(strip_w * 0.85))
        if w - trim_x > 30:
            return plate_bgr[:, trim_x:].copy()

    return plate_bgr


def preprocess_plate_image(crop_bgr: np.ndarray) -> np.ndarray:
    """
    Makes distant, shadowed, or blurry cropped plates crisp for neural OCR:
    1. Smart Zoom / Upscale (if height < 140px -> target ~160-180px via INTER_LANCZOS4)
    2. Mild edge-preserving denoise (bilateralFilter)
    3. LAB Contrast Enhancement (CLAHE on L-channel only)
    4. Subtle unsharp mask (GaussianBlur + addWeighted)
    Keeps enhanced BGR image without hard thresholding.
    """
    if crop_bgr is None or crop_bgr.size == 0:
        return crop_bgr

    h, w = crop_bgr.shape[:2]
    img = crop_bgr

    # 1. Smart Zoom / Upscale preserving aspect ratio
    if h < 140:
        if h < 54:
            scale = min(3.5, max(2.2, 160.0 / max(1, h)))
        else:
            scale = 160.0 / float(h)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        img = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_LANCZOS4)

    # 2. Edge-preserving denoise
    denoised = cv2.bilateralFilter(img, d=5, sigmaColor=40, sigmaSpace=40)

    # 3. Gentle CLAHE on L channel in LAB color space
    lab = cv2.cvtColor(denoised, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    l_enhanced = clahe.apply(l_ch)
    lab_merged = cv2.merge((l_enhanced, a_ch, b_ch))
    contrast_bgr = cv2.cvtColor(lab_merged, cv2.COLOR_LAB2BGR)

    # 4. Subtle unsharp mask for crisp character edges
    blurred = cv2.GaussianBlur(contrast_bgr, (0, 0), sigmaX=1.2)
    sharpened = cv2.addWeighted(contrast_bgr, 1.35, blurred, -0.35, 0)

    return sharpened


def preprocess_plate_threshold_retry(enhanced_bgr: np.ndarray) -> np.ndarray:
    """Secondary grayscale Otsu retry input used ONLY if primary OCR returns empty."""
    gray = cv2.cvtColor(enhanced_bgr, cv2.COLOR_BGR2GRAY)
    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return cv2.cvtColor(otsu, cv2.COLOR_GRAY2BGR)


def split_two_line_plate(plate_bgr: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """
    Splits a stacked 2-line Indian plate crop into top and bottom halves using
    the horizontal edge/intensity valley near the vertical middle.
    """
    h, w = plate_bgr.shape[:2]
    gray = cv2.cvtColor(plate_bgr, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150)

    row_energy = edges.sum(axis=1).astype(np.float32)
    y_start = int(h * 0.35)
    y_end = int(h * 0.65)
    if y_end > y_start + 4:
        mid_rel = int(np.argmin(row_energy[y_start:y_end]))
        split_y = y_start + mid_rel
    else:
        split_y = h // 2

    pad = max(2, int(h * 0.04))
    top_crop = plate_bgr[: min(h, split_y + pad), :].copy()
    bot_crop = plate_bgr[max(0, split_y - pad) :, :].copy()
    return top_crop, bot_crop
