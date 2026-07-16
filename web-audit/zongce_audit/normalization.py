from __future__ import annotations

import math
import re
import unicodedata
from typing import Any


ITEM_SPLIT_PATTERN = re.compile(r"\s*\d+\s*[、\.\)]\s*")


def _is_nan(value: Any) -> bool:
    try:
        return isinstance(value, float) and math.isnan(value)
    except TypeError:
        return False


def is_blank(value: Any) -> bool:
    if value is None:
        return True
    if _is_nan(value):
        return True
    if isinstance(value, str):
        return normalize_text(value) == ""
    return False


def normalize_text(value: Any) -> str:
    if value is None or _is_nan(value):
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    if text == "":
        return ""
    return unicodedata.normalize("NFKC", text)


def normalize_student_id(value: Any) -> str:
    text = normalize_text(value)
    if text == "":
        return ""
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".", maxsplit=1)[0]
    return text


def to_number(value: Any) -> float | None:
    if value is None or _is_nan(value):
        return None
    if isinstance(value, (int, float)) and not _is_nan(value):
        return float(value)

    text = normalize_text(value)
    if text == "":
        return None
    text = text.replace(",", "")

    try:
        return float(text)
    except ValueError:
        return None


def comparable_text(value: Any) -> str:
    text = normalize_text(value).lower()
    if text == "":
        return ""
    text = text.replace("（", "(").replace("）", ")")
    text = re.sub(r"\s+", "", text)
    return text


def comparable_item_name(value: Any) -> str:
    text = comparable_text(value)
    text = text.replace("“", "").replace("”", "").replace('"', "")
    text = re.sub(r"[，,。;；:：·\-_/()\[\]{}<>《》]+", "", text)
    return text


def extract_numbered_items(text: Any) -> list[str]:
    raw = normalize_text(text)
    if raw == "":
        return []

    if re.search(r"\d+\s*[、\.\)]", raw):
        chunks = ITEM_SPLIT_PATTERN.split(raw)
        items = [c.strip() for c in chunks if c.strip()]
    else:
        items = [raw]
    return items


def extract_item_title(detail_text: str) -> str:
    head = re.split(r"[，,；;。:\n]", detail_text, maxsplit=1)[0]
    return normalize_text(head)


def equivalent_text(left: Any, right: Any) -> bool:
    return comparable_text(left) == comparable_text(right)


def equivalent_number(left: float | None, right: float | None, tolerance: float = 1e-6) -> bool:
    if left is None and right is None:
        return True
    if left is None or right is None:
        return False
    return abs(left - right) <= tolerance
