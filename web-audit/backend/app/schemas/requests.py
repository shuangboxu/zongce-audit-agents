from __future__ import annotations

from ..core.errors import ApiError


def parse_boolean(value: str | None, field: str, default: bool = False) -> bool:
    """将 multipart 字段限制为显式布尔值，避免静默接受拼写错误。"""
    if value is None or value == "":
        return default
    normalized = value.lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    raise ApiError(400, "INVALID_REQUEST", "请求字段值无效。", {"field": field, "reason": "invalid_boolean"})
