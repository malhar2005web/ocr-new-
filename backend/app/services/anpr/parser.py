import re
from typing import Dict, Any, List, Optional, Tuple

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
TO_DIGIT = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "A": "4", "S": "5", "G": "6", "B": "8"}


def clean_alnum(text: str) -> str:
    """Strips whitespace, hyphens, dots, and non-alphanumeric noise."""
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def _strip_ind_prefix(cleaned: str) -> str:
    """Removes HSRP 'IND' / '1ND' / 'ND' prefix when immediately followed by a valid state code."""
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
    """
    Applies conservative, position-based OCR confusion resolution ONLY when total length
    matches standard Indian slot positions (e.g., 2 state + 2 RTO + 1-2 series + 4 number)
    and never silently mutates invalid lengths.
    """
    notes: List[str] = []
    n = len(cleaned)

    # Check BH pattern (len 9 or 10): [2 digits][B/8 H][4 digits][1-2 letters]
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

    # Check standard pattern with 2-digit RTO (len 8..11): [2 state][2 rto][0-3 series][4 number]
    if 8 <= n <= 11:
        chars = list(cleaned)
        # First 2 positions MUST be letters (State Code)
        for i in (0, 1):
            if chars[i] in TO_LETTER:
                chars[i] = TO_LETTER[chars[i]]

        state_cand = "".join(chars[:2])
        if state_cand in INDIAN_STATE_CODES:
            # Positions 2..3 are RTO digits
            for i in (2, 3):
                if chars[i] in TO_DIGIT:
                    chars[i] = TO_DIGIT[chars[i]]
            # Last 4 positions are registration digits
            for i in range(n - 4, n):
                if chars[i] in TO_DIGIT:
                    chars[i] = TO_DIGIT[chars[i]]
            # Middle positions (4 .. n-4) are series letters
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
    """
    Parses raw OCR text into an Indian registration structure while keeping
    `raw_text` and `corrected_text` explicitly separate.
    """
    raw_clean = clean_alnum(raw_text)
    stripped = _strip_ind_prefix(raw_clean)

    # 1. Exact strict match without character mutation
    strict = _match_strict(stripped)
    if strict:
        strict["raw_text"] = raw_text.strip()
        strict["corrected_text"] = strict["plate_number"]
        strict["corrections_applied"] = (
            [f"stripped_ind:{raw_clean}->{stripped}"] if stripped != raw_clean else []
        )
        return strict

    # 2. Conservative positional correction
    corrected, notes = _try_positional_correction(stripped)
    if corrected:
        if stripped != raw_clean:
            notes.insert(0, f"stripped_ind:{raw_clean}->{stripped}")
        corrected["raw_text"] = raw_text.strip()
        corrected["corrected_text"] = corrected["plate_number"]
        corrected["corrections_applied"] = notes
        return corrected

    # 3. Special / shorter plate match without forcing invalid mutations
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

    # 4. Unverified / uncertain output — preserve raw cleaned text transparently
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
