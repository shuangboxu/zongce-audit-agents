from __future__ import annotations

import re
from uuid import uuid4


REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def get_or_create_request_id(provided: str | None) -> str:
    """仅接受受限字符请求 ID，避免日志注入。"""
    if provided and REQUEST_ID_PATTERN.fullmatch(provided):
        return provided
    return f"req_{uuid4().hex}"
