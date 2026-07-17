from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from werkzeug.datastructures import FileStorage

from ..core.errors import ApiError


ALLOWED_EXTENSIONS = {".xlsx", ".xlsm", ".xls"}


def save_and_validate_upload(upload: FileStorage, directory: Path, field: str, index: int, max_bytes: int) -> Path:
    """使用无用户信息的内部文件名保存并验证工作簿可读性。"""
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ApiError(415, "UNSUPPORTED_FILE_TYPE", "上传文件类型不受支持。", {"field": field, "reason": "unsupported_extension"})
    upload.stream.seek(0, 2)
    size = upload.stream.tell()
    upload.stream.seek(0)
    if size == 0:
        raise ApiError(400, "INVALID_REQUEST", "上传文件不能为空。", {"field": field, "reason": "empty_file"})
    if size > max_bytes:
        raise ApiError(413, "UPLOAD_TOO_LARGE", "上传文件超过大小限制。", {"field": field})

    path = directory / f"{field}_{index}{suffix}"
    upload.save(path)
    try:
        if suffix in {".xlsx", ".xlsm"}:
            workbook = load_workbook(path, read_only=True, keep_links=False)
            workbook.close()
        else:
            pd.read_excel(path, nrows=0)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(422, "INVALID_WORKBOOK", "Excel 文件无法读取。", {"field": field}) from exc
    return path
