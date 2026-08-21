from __future__ import annotations

import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path

from werkzeug.datastructures import FileStorage

from zongce_fill_table2.table1_completeness import check_table1_source
from zongce_fill_table2.table1_reader import parse_table1_source
from zongce_fill_table2.table2_merger import SORT_OPTIONS, merge_table2_files
from zongce_fill_table2.template_writer import fill_template_with_records, find_default_template

from ..core.errors import ApiError
from .student_output_naming import student_output_names
from .upload_validation import save_and_validate_upload


logger = logging.getLogger(__name__)
LOCAL_TEMPLATE_DIR = Path(__file__).resolve().parents[3] / "raw"


@dataclass(frozen=True)
class WorkbookResult:
    payload: bytes
    record_count: int
    warning_count: int = 0
    download_name: str | None = None


def _warning_messages(issues_by_file: dict[str, list[str]]) -> list[str]:
    # 仅返回规则提示，不回显上传路径、工作簿单元格或原始文件名。
    return [message for messages in issues_by_file.values() for message in messages]


def _configured_template(config: dict) -> Path:
    configured = config.get("TABLE2_TEMPLATE_PATH")
    path = Path(str(configured)) if configured else find_default_template(LOCAL_TEMPLATE_DIR)
    if path is None:
        raise ApiError(422, "INVALID_WORKBOOK", "服务器未配置默认表2模板。", {"field": "template_file"})
    if not path.is_file():
        raise ApiError(500, "INTERNAL_ERROR", "服务器默认模板不可用。")
    return path


def generate_table2(*, table1_file: FileStorage, template_file: FileStorage | None, accept_warnings: bool, config: dict, request_id: str) -> WorkbookResult:
    with tempfile.TemporaryDirectory(prefix="web_audit_") as temporary:
        workspace = Path(temporary)
        table1_path = save_and_validate_upload(table1_file, workspace, "table1_file", 1, int(config["MAX_UPLOAD_BYTES"]))
        template_path = (
            save_and_validate_upload(template_file, workspace, "template_file", 1, int(config["MAX_UPLOAD_BYTES"]))
            if template_file
            else _configured_template(config)
        )
        records, logs = parse_table1_source(table1_path)
        if logs or not records:
            raise ApiError(422, "INVALID_WORKBOOK", "未识别到兼容的表1工作簿。", {"field": "table1_file"})
        issues = check_table1_source(table1_path)
        warnings = _warning_messages(issues)
        if warnings and not accept_warnings:
            raise ApiError(
                409,
                "TABLE1_WARNINGS_REQUIRE_CONFIRMATION",
                "表1存在需要确认的完整性提示。",
                {"warnings": warnings, "can_continue": True},
            )
        output = workspace / "generated.xlsx"
        fill_template_with_records(template_path=template_path, output_path=output, records=records)
        payload = output.read_bytes()
        logger.info("table2_generated request_id=%s record_count=%d warning_count=%d", request_id, len(records), len(warnings))
        return WorkbookResult(
            payload=payload,
            record_count=len(records),
            warning_count=len(warnings),
            download_name=student_output_names(records[0]).table2,
        )


def merge_table2(*, table2_files: list[FileStorage], sort_by: str, config: dict, request_id: str) -> WorkbookResult:
    if not table2_files:
        raise ApiError(400, "INVALID_REQUEST", "请至少上传一份表2文件。", {"field": "table2_files"})
    if len(table2_files) > int(config["MAX_TABLE2_FILES"]):
        raise ApiError(400, "INVALID_REQUEST", "上传表2文件数量超过限制。", {"field": "table2_files"})
    normalized_sort = (sort_by or "keep").strip()
    if normalized_sort not in SORT_OPTIONS:
        raise ApiError(400, "INVALID_REQUEST", "排序方式无效。", {"field": "sort_by", "reason": "unsupported_value"})
    with tempfile.TemporaryDirectory(prefix="web_audit_") as temporary:
        workspace = Path(temporary)
        paths = [
            save_and_validate_upload(upload, workspace, "table2_file", index, int(config["MAX_UPLOAD_BYTES"]))
            for index, upload in enumerate(table2_files, start=1)
        ]
        output = workspace / "merged.xlsx"
        try:
            merged, count = merge_table2_files(paths, output, sort_by=normalized_sort)
        except ValueError as exc:
            raise ApiError(422, "INVALID_WORKBOOK", "表2工作簿结构不兼容。", {"field": "table2_files"}) from exc
        payload = merged.read_bytes()
        logger.info("table2_merged request_id=%s record_count=%d sort_by=%s", request_id, count, normalized_sort)
        return WorkbookResult(payload=payload, record_count=count)
