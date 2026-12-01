from __future__ import annotations

import re
import unicodedata


def clean_text(value: object) -> str:
    if value is None:
        return ""
    text = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", text).strip()


def normalize_name(value: object) -> str:
    text = clean_text(value).upper()
    text = re.sub(r"\b(LIMITED|LTD|PRIVATE|PVT|LLP|AND)\b", " ", text)
    return re.sub(r"[^A-Z0-9]", "", text)


def normalize_reference(value: object) -> str:
    text = clean_text(value).upper()
    normalized = re.sub(r"[^A-Z0-9]", "", text)
    # Bank descriptions sometimes abbreviate NGP-0087 as NGP87.
    match = re.fullmatch(r"NGP(\d{2,4})", normalized)
    if match:
        return "NGP" + match.group(1).zfill(4)
    return normalized


def extract_invoice_references(value: object) -> list[str]:
    text = clean_text(value).upper()
    patterns = [r"INV[\s\-/]*\d{3,}", r"NGP[\s\-/]*\d{2,4}"]
    found: list[str] = []
    for pattern in patterns:
        for item in re.findall(pattern, text):
            ref = normalize_reference(item)
            if ref and ref not in found:
                found.append(ref)
    return found


def to_float(value: object, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        if str(value).strip() == "" or str(value).lower() == "nan":
            return default
        return float(str(value).replace(",", "").replace("₹", "").strip())
    except (TypeError, ValueError):
        return default
