from __future__ import annotations

import hashlib
import csv
import json
import logging
import re
import tempfile
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries
from werkzeug.datastructures import FileStorage

from zongce_fill_table2.fill_project import (
    ASSISTANT_FORMAT_PROPERTY,
    ASSISTANT_RECORD_COMMENT_AUTHOR,
    ASSISTANT_RECORD_COMMENT_HEADER,
    ASSISTANT_RECORD_FORMAT_VERSION,
    FillProjectError,
    build_record_from_project,
    fill_table1_from_project,
    validate_fill_project,
    validate_table1_template,
)
from zongce_fill_table2.b_event_catalog import load_b_event_catalog
from zongce_fill_table2.template_writer import fill_template_with_records
from zongce_fill_table2.table1_reader import parse_table1_source
from zongce_fill_table2.table1_repair import recalculate_workbook
from zongce_audit.config import DEFAULT_CONFIG
from zongce_audit.normalization import comparable_text
from zongce_audit.parsers.table2_parser import parse_table2_file

from ..core.errors import ApiError
from .student_output_naming import student_output_names
from .upload_validation import save_and_validate_upload


logger = logging.getLogger(__name__)
XLSX_MIMETYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
AUDIT_PARSER_VERSION = 5


@dataclass(frozen=True)
class AssistantGenerationResult:
    payload: bytes
    download_name: str
    table1_name: str
    table2_name: str
    project: dict[str, Any]


def _resource_dir(config: dict) -> Path:
    path = Path(str(config.get("ASSISTANT_TEMPLATE_DIR", "")))
    if not path.is_dir():
        raise ApiError(500, "INTERNAL_ERROR", "服务器填写助手模板不可用。")
    return path


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ApiError(500, "INTERNAL_ERROR", "服务器填写助手资源无效。") from exc
    if not isinstance(payload, dict):
        raise ApiError(500, "INTERNAL_ERROR", "服务器填写助手资源无效。")
    return payload


def _base_assistant_schema(config: dict) -> dict[str, Any]:
    schema = _read_json(_resource_dir(config) / "schema.json")
    proof_options = schema.get("proof_options", [])
    for category in schema.get("categories", []):
        for field in category.get("fields", []):
            if field.get("options_from") == "proof_options":
                field["options"] = list(proof_options)
    return schema


def _unique_text(values: list[Any]) -> list[str]:
    return list(dict.fromkeys(str(value or "").strip() for value in values if str(value or "").strip()))


def _validation_values(workbook, worksheet, coordinate: str) -> list[str]:
    validation = next(
        (
            item
            for item in worksheet.data_validations.dataValidation
            if any(coordinate in cell_range for cell_range in item.ranges.ranges)
        ),
        None,
    )
    if validation is None or str(validation.type or "") != "list":
        return []
    formula = str(validation.formula1 or "").strip()
    if len(formula) >= 2 and formula.startswith('"') and formula.endswith('"'):
        return _unique_text(next(csv.reader(StringIO(formula[1:-1])), []))

    reference = formula.removeprefix("=").strip()
    destinations: list[tuple[str, str]] = []
    defined = workbook.defined_names.get(reference)
    if defined is not None:
        try:
            destinations.extend(defined.destinations)
        except (AttributeError, TypeError, ValueError):
            return []
    elif "!" in reference:
        sheet_name, cell_range = reference.rsplit("!", 1)
        destinations.append((sheet_name.strip("' ").replace("''", "'"), cell_range))
    else:
        return []

    values: list[Any] = []
    for sheet_name, cell_range in destinations:
        if sheet_name not in workbook.sheetnames:
            continue
        min_column, min_row, max_column, max_row = range_boundaries(cell_range)
        source = workbook[sheet_name]
        values.extend(
            source.cell(row, column).value
            for row in range(min_row, max_row + 1)
            for column in range(min_column, max_column + 1)
        )
    return _unique_text(values)


def _table1_template_profile(path: Path) -> dict[str, Any]:
    try:
        workbook = load_workbook(path, read_only=False, data_only=False, keep_links=False)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(422, "ASSISTANT_TEMPLATE_INVALID", "表1模板无法读取。", {"kind": "table1"}) from exc
    try:
        if "Sheet1" not in workbook.sheetnames:
            return {"terms": [], "grades": [], "source_cells": {"term": "M2", "grade": "C3"}}
        worksheet = workbook["Sheet1"]
        terms = _validation_values(workbook, worksheet, "M2") or _unique_text([worksheet["M2"].value])
        raw_grades = _validation_values(workbook, worksheet, "C3") or _unique_text([worksheet["C3"].value])
        grades: list[str] = []
        grade_output_values: dict[str, str] = {}
        for raw_value in raw_grades:
            matched = re.search(r"(20\d{2})\s*级", raw_value)
            normalized = (matched.group(1) + "级") if matched else raw_value
            if normalized not in grades:
                grades.append(normalized)
            grade_output_values.setdefault(normalized, raw_value)
        return {
            "terms": terms,
            "grades": grades,
            "output_values": {"grade": grade_output_values},
            "source_cells": {"term": "M2", "grade": "C3"},
        }
    finally:
        workbook.close()


def _apply_profile_rules(schema: dict[str, Any], table2_path: Path) -> None:
    profile_rules = _profile_rules(table2_path)
    schema["profile_rules"] = profile_rules
    for field in schema.get("profile_fields", {}).values():
        source = str(field.get("options_from", ""))
        if source.startswith("profile_rules."):
            field["options"] = list(profile_rules.get(source.removeprefix("profile_rules."), []))


def _schema_for_templates(config: dict, table1_path: Path, table2_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    schema = _base_assistant_schema(config)
    profile = _table1_template_profile(table1_path)
    if not profile["terms"] or not profile["grades"]:
        raise ApiError(
            422,
            "ASSISTANT_TEMPLATE_INVALID",
            "表1模板缺少统计学期或年级下拉选项。",
            {"kind": "table1", "fields": ["term", "grade"]},
        )
    schema["profile_fields"]["term"]["options"] = list(profile["terms"])
    schema["profile_fields"]["grade"]["options"] = list(profile["grades"])
    schema["profile_output_values"] = dict(profile.get("output_values", {}))
    _apply_profile_rules(schema, table2_path)
    return schema, profile


def _schema_for_appeal_project(schema: dict[str, Any], project: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(project.get("appeal"), dict) or not isinstance(project.get("student"), dict):
        return schema
    effective = deepcopy(schema)
    student = project["student"]
    for key in ("term", "grade", "class_name", "major", "advisor"):
        value = str(student.get(key, "")).strip()
        field = effective.get("profile_fields", {}).get(key)
        if value and isinstance(field, dict) and value not in field.setdefault("options", []):
            field["options"].append(value)
    grade = str(student.get("grade", "")).strip()
    if grade:
        effective.setdefault("profile_output_values", {}).setdefault("grade", {})[grade] = grade
    rules = effective.setdefault("profile_rules", {}).setdefault("items", [])
    class_name = str(student.get("class_name", "")).strip()
    if class_name and not any(isinstance(item, dict) and item.get("class_name") == class_name for item in rules):
        rules.append({
            "class_name": class_name,
            "advisor": str(student.get("advisor", "")).strip(),
            "major": str(student.get("major", "")).strip(),
            "term": str(student.get("term", "")).strip(),
        })
    return effective


def assistant_schema(config: dict) -> dict[str, Any]:
    try:
        schema, _profile = _schema_for_templates(
            config,
            assistant_template(config, "table1"),
            assistant_template(config, "table2"),
        )
    except ApiError as exc:
        if exc.status_code == 422:
            raise ApiError(500, "INTERNAL_ERROR", "服务器默认模板适用范围无法读取。") from exc
        raise
    return schema


def _profile_rules(table2_path: Path) -> dict[str, Any]:
    """从版本化表2的班级页读取联动规则，不在前后端重复维护名单。"""
    workbook = load_workbook(table2_path, read_only=True, data_only=True, keep_links=False)
    try:
        if "Sheet3" not in workbook.sheetnames:
            return {"source": "table2.xlsx", "items": [], "class_names": [], "advisors": [], "majors": []}
        worksheet = workbook["Sheet3"]
        headers = [str(cell.value or "").strip() for cell in worksheet[1]]

        def column(*keywords: str) -> int | None:
            for index, header in enumerate(headers, start=1):
                if any(keyword in header for keyword in keywords):
                    return index
            return None

        class_column = column("行政班级", "睿信20", "睿信202") or 1
        advisor_column = column("辅导员")
        major_column = column("专业大类", "专业")
        term_column = column("统计学期")
        items: list[dict[str, str]] = []
        for row in range(2, worksheet.max_row + 1):
            class_name = str(worksheet.cell(row, class_column).value or "").strip()
            if not class_name:
                continue
            items.append(
                {
                    "class_name": class_name,
                    "advisor": str(worksheet.cell(row, advisor_column).value or "").strip() if advisor_column else "",
                    "major": str(worksheet.cell(row, major_column).value or "").strip() if major_column else "",
                    "term": str(worksheet.cell(row, term_column).value or "").strip() if term_column else "",
                }
            )
        def unique(key: str) -> list[str]:
            return list(dict.fromkeys(item[key] for item in items if item[key]))

        return {
            "source": "table2.xlsx/Sheet3",
            "items": items,
            "class_names": unique("class_name"),
            "advisors": unique("advisor"),
            "majors": unique("major"),
        }
    finally:
        workbook.close()


def assistant_manifest(config: dict) -> dict[str, Any]:
    payload = _read_json(_resource_dir(config) / "manifest.json")
    payload["endpoints"] = {
        "schema": "/api/v1/assistant/schema",
        "table1": "/api/v1/assistant/templates/table1",
        "table2": "/api/v1/assistant/templates/table2",
        "generate": "/api/v1/assistant/generate",
        "validate_template": "/api/v1/assistant/templates/validate",
        "inspect_template_set": "/api/v1/assistant/templates/inspect-set",
        "audit": "/api/v1/assistant/audit",
        "events": "/api/v1/assistant/events",
        "event_score_proof": "/api/v1/assistant/attachments/event-score-proof",
        "locate_proof_image": "/api/v1/assistant/proofs/locate-image",
        "analyze_proof_document": "/api/v1/assistant/proofs/analyze-document",
    }
    payload["processing"] = {
        "storage": "local_folder",
        "server": "isolated_temporary_directory",
        "retention": "deleted_before_response_completes",
        "third_party_transfer": False,
    }
    return payload


def assistant_attachment(config: dict, kind: str) -> tuple[Path, str]:
    manifest = _read_json(_resource_dir(config) / "manifest.json")
    key = {"event-score-proof": "event_score_proof"}.get(kind)
    attachment = manifest.get("attachments", {}).get(key or "")
    if not isinstance(attachment, dict):
        raise ApiError(404, "NOT_FOUND", "预设附件不存在。")
    resource = _resource_dir(config).resolve()
    path = (resource / str(attachment.get("path", ""))).resolve()
    if resource not in path.parents or not path.is_file():
        raise ApiError(500, "INTERNAL_ERROR", "服务器预设附件不可用。")
    expected_hash = str(attachment.get("sha256", ""))
    if expected_hash and hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
        raise ApiError(500, "INTERNAL_ERROR", "服务器预设附件校验失败。")
    return path, str(attachment.get("name") or path.name)


def assistant_events(config: dict, query: str = "", limit: int = 2000) -> dict[str, Any]:
    source = config.get("B_EVENT_CATALOG_PATH")
    if not source or not Path(str(source)).is_file():
        return {"version": "unavailable", "events": []}
    catalog = load_b_event_catalog(str(source), config.get("B_EVENT_ALIASES_PATH"))
    bounded = max(1, min(int(limit), 5000))
    if query.strip():
        events = [event.as_option(score=score) for event, score in catalog.ranked(query, bounded)]
    else:
        events = [event.as_option() for event in sorted(catalog.entries, key=lambda item: item.display_name)[:bounded]]
    return {"version": catalog.version, "events": events}


def _audit_event_catalog(config: dict):
    source = config.get("B_EVENT_CATALOG_PATH")
    if not source or not Path(str(source)).is_file():
        return None
    try:
        return load_b_event_catalog(str(source), config.get("B_EVENT_ALIASES_PATH"))
    except (OSError, ValueError, json.JSONDecodeError):
        logger.warning("audit event catalog could not be loaded", exc_info=True)
        return None


def _attach_catalog_guidance(items: list[dict[str, Any]], catalog: Any) -> None:
    if catalog is None:
        return
    for item in items:
        reference = item.get("event_reference") or {}
        if reference.get("status") != "matched":
            continue
        event = catalog.get(str(reference.get("catalog_event_id", "")))
        if event is None:
            event = catalog.exact(str(reference.get("catalog_event_name", "")))
        if event is None or event.classification != "b_event":
            continue
        reference.update(
            {
                "catalog_note": event.note,
                "allowed_b1_types": event.allowed_b1_types,
                "expected_b2_level": event.expected_b2_level,
                "level_policy": event.level_policy,
                "guidance_catalog_version": catalog.version,
            }
        )


def assistant_template(config: dict, kind: str) -> Path:
    if kind not in {"table1", "table2"}:
        raise ApiError(404, "NOT_FOUND", "模板不存在。")
    path = _resource_dir(config) / f"{kind}.xlsx"
    if not path.is_file():
        raise ApiError(500, "INTERNAL_ERROR", "服务器填写助手模板不可用。")
    return path


def _parse_project(raw: str | None) -> dict[str, Any]:
    if not raw or len(raw.encode("utf-8")) > 2 * 1024 * 1024:
        raise ApiError(400, "INVALID_REQUEST", "填写项目JSON缺失或过大。", {"field": "project"})
    try:
        project = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ApiError(400, "INVALID_REQUEST", "填写项目JSON格式无效。", {"field": "project"}) from exc
    if not isinstance(project, dict):
        raise ApiError(400, "INVALID_REQUEST", "填写项目JSON必须是对象。", {"field": "project"})
    return project


def _project_error(error: FillProjectError) -> ApiError:
    return ApiError(
        422,
        "ASSISTANT_PROJECT_INVALID",
        "填写内容存在需要修正的问题。",
        {"issues": [issue.as_dict() for issue in error.issues]},
    )


def _validate_table2_template(path: Path) -> dict[str, Any]:
    try:
        workbook = load_workbook(path, read_only=False, data_only=False, keep_links=False)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(422, "ASSISTANT_TEMPLATE_INVALID", "表2模板无法读取。", {"kind": "table2"}) from exc
    try:
        if "Sheet1" not in workbook.sheetnames:
            raise ApiError(422, "ASSISTANT_TEMPLATE_INVALID", "表2模板缺少 Sheet1。", {"kind": "table2"})
        worksheet = workbook["Sheet1"]
        headers = " ".join(str(worksheet.cell(row, column).value or "") for row in range(1, 5) for column in range(1, 23))
        missing = [label for label in ("统计学期", "B1总分", "B2总分", "C1总分", "C4总分") if label not in headers]
        if missing:
            raise ApiError(
                422,
                "ASSISTANT_TEMPLATE_INVALID",
                "表2模板字段不兼容。",
                {"kind": "table2", "missing": missing},
            )
        if worksheet.max_column < 22 or worksheet.max_row < 4:
            raise ApiError(
                422,
                "ASSISTANT_TEMPLATE_INVALID",
                "表2模板容量或列结构不兼容。",
                {"kind": "table2", "required_data_row": 4, "required_columns": 22},
            )
        if not isinstance(worksheet["V4"].value, str) or not worksheet["V4"].value.startswith("="):
            raise ApiError(
                422,
                "ASSISTANT_TEMPLATE_INVALID",
                "表2模板缺少第4行C项总分公式。",
                {"kind": "table2", "field": "c_total_formula"},
            )
        return {
            "worksheet": "Sheet1",
            "first_data_row": 4,
            "data_columns": 22,
            "formula_cells": sum(
                1
                for row in worksheet.iter_rows(min_row=1, max_row=min(worksheet.max_row, 200), max_col=22)
                for cell in row
                if isinstance(cell.value, str) and cell.value.startswith("=")
            ),
            "merged_ranges": len(worksheet.merged_cells.ranges),
            "required_headers": ["统计学期", "B1总分", "B2总分", "C1总分", "C4总分"],
        }
    finally:
        workbook.close()


def _table1_mapping_preview(path: Path, schema: dict[str, Any]) -> dict[str, Any]:
    workbook = load_workbook(path, read_only=False, data_only=False, keep_links=False)
    try:
        worksheet = workbook["Sheet1"]
        return {
            "worksheet": "Sheet1",
            "categories": [
                {
                    "key": category["key"],
                    "label": category["label"],
                    "start_row": category["start_row"],
                    "end_row": int(category["start_row"]) + int(category["capacity"]) - 1,
                    "capacity": category["capacity"],
                }
                for category in schema.get("categories", [])
            ],
            "formula_cells": sum(
                1
                for row in worksheet.iter_rows()
                for cell in row
                if isinstance(cell.value, str) and cell.value.startswith("=")
            ),
            "merged_ranges": len(worksheet.merged_cells.ranges),
            "data_validations": len(worksheet.data_validations.dataValidation),
            "defined_names": len(workbook.defined_names),
            "profile": _table1_template_profile(path),
        }
    finally:
        workbook.close()


def validate_assistant_template(*, upload: FileStorage, kind: str, config: dict) -> dict[str, Any]:
    if kind not in {"table1", "table2"}:
        raise ApiError(400, "INVALID_REQUEST", "模板类型无效。", {"field": "kind"})
    with tempfile.TemporaryDirectory(prefix="assistant_template_") as temporary:
        path = save_and_validate_upload(upload, Path(temporary), "template_file", 1, int(config["MAX_UPLOAD_BYTES"]))
        if path.suffix.lower() != ".xlsx":
            raise ApiError(415, "UNSUPPORTED_FILE_TYPE", "自定义模板仅支持 .xlsx。", {"field": "template_file"})
        try:
            if kind == "table1":
                schema = assistant_schema(config)
                validate_table1_template(path, schema)
                mapping = _table1_mapping_preview(path, schema)
            else:
                mapping = _validate_table2_template(path)
        except FillProjectError as exc:
            raise ApiError(
                422,
                "ASSISTANT_TEMPLATE_INVALID",
                "表1模板字段不兼容。",
                {"kind": "table1", "issues": [issue.as_dict() for issue in exc.issues]},
            ) from exc
        return {
            "compatible": True,
            "kind": kind,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "mapping": mapping,
        }


def inspect_assistant_template_set(
    *,
    table1_upload: FileStorage,
    table2_upload: FileStorage,
    config: dict,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="assistant_template_set_") as temporary:
        workspace = Path(temporary)
        table1_path = save_and_validate_upload(
            table1_upload, workspace, "table1_template", 1, int(config["MAX_UPLOAD_BYTES"])
        )
        table2_path = save_and_validate_upload(
            table2_upload, workspace, "table2_template", 1, int(config["MAX_UPLOAD_BYTES"])
        )
        if table1_path.suffix.lower() != ".xlsx" or table2_path.suffix.lower() != ".xlsx":
            raise ApiError(415, "UNSUPPORTED_FILE_TYPE", "自定义模板仅支持 .xlsx。")
        try:
            schema, profile = _schema_for_templates(config, table1_path, table2_path)
            validate_table1_template(table1_path, schema)
            table1_mapping = _table1_mapping_preview(table1_path, schema)
            table2_mapping = _validate_table2_template(table2_path)
        except FillProjectError as exc:
            raise ApiError(
                422,
                "ASSISTANT_TEMPLATE_INVALID",
                "表1模板字段不兼容。",
                {"kind": "table1", "issues": [issue.as_dict() for issue in exc.issues]},
            ) from exc
        return {
            "compatible": True,
            "retention": "deleted",
            "templates": {
                "table1": {
                    "sha256": hashlib.sha256(table1_path.read_bytes()).hexdigest(),
                    "mapping": table1_mapping,
                },
                "table2": {
                    "sha256": hashlib.sha256(table2_path.read_bytes()).hexdigest(),
                    "mapping": table2_mapping,
                },
            },
            "profile": {
                **profile,
                "class_names": list(schema.get("profile_fields", {}).get("class_name", {}).get("options", [])),
                "majors": list(schema.get("profile_fields", {}).get("major", {}).get("options", [])),
                "advisors": list(schema.get("profile_fields", {}).get("advisor", {}).get("options", [])),
                "profile_rules": list(schema.get("profile_rules", {}).get("items", [])),
            },
        }


def generate_assistant_files(
    *,
    project_json: str | None,
    table1_template: FileStorage | None,
    table2_template: FileStorage | None,
    config: dict,
    request_id: str,
) -> AssistantGenerationResult:
    raw_project = _parse_project(project_json)
    with tempfile.TemporaryDirectory(prefix="assistant_generate_") as temporary:
        workspace = Path(temporary)
        default_table1 = assistant_template(config, "table1")
        default_table2 = assistant_template(config, "table2")
        source_table1 = default_table1
        source_table2 = default_table2
        if table1_template and table1_template.filename:
            source_table1 = save_and_validate_upload(
                table1_template, workspace, "table1_template", 1, int(config["MAX_UPLOAD_BYTES"])
            )
            if source_table1.suffix.lower() != ".xlsx":
                raise ApiError(415, "UNSUPPORTED_FILE_TYPE", "自定义模板仅支持 .xlsx。")
        if table2_template and table2_template.filename:
            source_table2 = save_and_validate_upload(
                table2_template, workspace, "table2_template", 1, int(config["MAX_UPLOAD_BYTES"])
            )
            if source_table2.suffix.lower() != ".xlsx":
                raise ApiError(415, "UNSUPPORTED_FILE_TYPE", "自定义模板仅支持 .xlsx。")

        try:
            schema, _profile = _schema_for_templates(config, source_table1, source_table2)
            schema = _schema_for_appeal_project(schema, raw_project)
            validate_table1_template(source_table1, schema)
        except FillProjectError as exc:
            raise ApiError(
                422,
                "ASSISTANT_TEMPLATE_INVALID",
                "表1模板字段不兼容。",
                {"kind": "table1", "issues": [issue.as_dict() for issue in exc.issues]},
            ) from exc
        _validate_table2_template(source_table2)

        try:
            project = validate_fill_project(raw_project, schema)
        except FillProjectError as exc:
            raise _project_error(exc) from exc

        record = build_record_from_project(project, schema)
        _verify_preview_scores(raw_project.get("preview_scores"), record)
        names = student_output_names(record)
        table1_path = workspace / "table1.xlsx"
        table2_path = workspace / "table2.xlsx"
        fill_table1_from_project(
            template_path=source_table1,
            output_path=table1_path,
            project=project,
            schema=schema,
        )
        if bool(config.get("ASSISTANT_RECALCULATE", True)):
            recalculated_table1 = workspace / "table1-recalculated.xlsx"
            try:
                recalculate_workbook(
                    table1_path,
                    recalculated_table1,
                    str(config.get("LIBREOFFICE_PATH") or "") or None,
                )
            except RuntimeError as exc:
                raise ApiError(
                    503,
                    "FORMULA_RECALC_UNAVAILABLE",
                    "服务器暂时无法完成表1公式计算，请稍后重试。",
                ) from exc
            recalculated_table1.replace(table1_path)
        try:
            fill_template_with_records(template_path=source_table2, output_path=table2_path, records=[record])
        except (ValueError, OSError) as exc:
            raise ApiError(422, "ASSISTANT_TEMPLATE_INVALID", "表2模板字段不兼容。", {"kind": "table2"}) from exc
        if bool(config.get("ASSISTANT_RECALCULATE", True)):
            recalculated_table2 = workspace / "table2-recalculated.xlsx"
            try:
                recalculate_workbook(
                    table2_path,
                    recalculated_table2,
                    str(config.get("LIBREOFFICE_PATH") or "") or None,
                )
            except RuntimeError as exc:
                raise ApiError(
                    503,
                    "FORMULA_RECALC_UNAVAILABLE",
                    "服务器暂时无法完成表2公式计算，请稍后重试。",
                ) from exc
            recalculated_table2.replace(table2_path)

        output = BytesIO()
        with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            archive.writestr(names.table1, table1_path.read_bytes())
            archive.writestr(names.table2, table2_path.read_bytes())
        logger.info("assistant_generated request_id=%s category_count=%d", request_id, sum(len(v) for v in project["entries"].values()))
        return AssistantGenerationResult(
            payload=output.getvalue(),
            download_name=names.archive,
            table1_name=names.table1,
            table2_name=names.table2,
            project=project,
        )


def _verify_preview_scores(preview: Any, record: Any) -> None:
    """阻止前端预览规则与服务器正式计分规则静默分叉。"""
    expected = {
        "b1_total": record.b1_total,
        "b2_total": record.b2_total,
        "b_total": record.b_total,
        "c1_total": record.c1_total,
        "c2_total": record.c2_total,
        "c3_total": record.c3_total,
        "c4_total": record.c4_total,
        "c_total": record.c_total,
    }
    if not isinstance(preview, dict):
        raise ApiError(
            409,
            "ASSISTANT_SCORE_PREVIEW_REQUIRED",
            "生成前需要重新计算浏览器预览分数。",
            {"field": "preview_scores"},
        )
    mismatches: list[dict[str, Any]] = []
    for key, server_value in expected.items():
        try:
            browser_value = round(float(preview[key]), 2)
        except (KeyError, TypeError, ValueError):
            mismatches.append({"path": f"preview_scores.{key}", "reason": "missing_or_invalid"})
            continue
        if abs(browser_value - round(float(server_value), 2)) > 0.01:
            mismatches.append(
                {
                    "path": f"preview_scores.{key}",
                    "browser": browser_value,
                    "server": round(float(server_value), 2),
                }
            )
    if mismatches:
        raise ApiError(
            409,
            "ASSISTANT_SCORE_MISMATCH",
            "浏览器预览分数与服务器复算结果不一致，请刷新规则后重试。",
            {"issues": mismatches},
        )


def _display_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m")
    if hasattr(value, "strftime"):
        try:
            return value.strftime("%Y-%m")
        except (TypeError, ValueError):
            pass
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _record_reference_from_comment(comment: Any) -> dict[str, Any] | None:
    text = str(getattr(comment, "text", "") or "")
    if text.splitlines()[:1] != [ASSISTANT_RECORD_COMMENT_HEADER]:
        return None
    if str(getattr(comment, "author", "") or "") != ASSISTANT_RECORD_COMMENT_AUTHOR:
        return None
    values: dict[str, str] = {}
    for line in text.splitlines()[1:]:
        label, separator, value = line.partition("：")
        if separator:
            values[label.strip()] = value.strip()
    if values.get("格式版本") != ASSISTANT_RECORD_FORMAT_VERSION:
        return None
    record_id = values.get("记录ID", "")
    category_key = values.get("类别", "")
    if not record_id or record_id == "未记录" or category_key not in {"b1", "b2", "academic", "c1", "c2", "c3", "c4"}:
        return None
    result: dict[str, Any] = {
        "format_version": values.get("格式版本", ""),
        "generator_version": values.get("生成版本", ""),
        "project_id": values.get("项目编号", ""),
        "record_id": record_id,
        "record_number": values.get("记录编号", ""),
        "category_key": category_key,
        "event_reference": None,
    }
    raw_status = values.get("赛事名单状态", "")
    status = {
        "matched": "matched",
        "unlisted": "unlisted",
        "已匹配赛事名单": "matched",
        "未收录，已确认申请新增": "unlisted",
    }.get(raw_status, "")
    if not status:
        return result
    result["event_reference"] = {
        "status": status,
        "catalog_event_id": values.get("对应名单赛事编号", ""),
        "catalog_event_name": values.get("对应名单赛事", ""),
        "written_name": values.get("表1填写名称", ""),
        "catalog_version": values.get("赛事名单版本", ""),
        "record_number": values.get("记录编号", ""),
        "link_group_id": values.get("关联组编号", ""),
        "linked_b1_record": values.get("关联B1记录", ""),
        "linked_b2_records": values.get("关联B2记录", ""),
        "participation_resolution": values.get("B1参与处理", ""),
        "association_source": "助手标准批注" if values.get("关联组编号") else "",
    }
    return result


def _assistant_format_marker(workbook: Any) -> str:
    for prop in workbook.custom_doc_props:
        if prop.name == ASSISTANT_FORMAT_PROPERTY:
            return str(prop.value or "")
    return ""


def _field_value(item: dict[str, Any], key: str) -> str:
    return next((str(field.get("value", "")) for field in item.get("fields", []) if field.get("key") == key), "")


def _restore_event_links(items: list[dict[str, Any]]) -> None:
    b1_items = [item for item in items if item.get("category_key") == "b1" and item.get("event_reference")]
    b2_items = [item for item in items if item.get("category_key") == "b2" and item.get("event_reference")]
    c3_items = [item for item in items if item.get("category_key") == "c3" and item.get("event_reference")]
    for item in b1_items + b2_items + c3_items:
        reference = item["event_reference"]
        reference["written_name"] = _field_value(item, "name")


def _event_link_issues(items: list[dict[str, Any]]) -> list[str]:
    issues: list[str] = []
    by_record = {
        str((item.get("event_reference") or {}).get("record_number", "")): item
        for item in items
        if (item.get("event_reference") or {}).get("record_number")
    }
    for item in items:
        reference = item.get("event_reference") or {}
        if reference.get("association_source") != "助手标准批注":
            continue
        current = str(reference.get("record_number", ""))
        if item.get("category_key") == "b2":
            linked_b1 = str(reference.get("linked_b1_record", ""))
            if linked_b1 in {"", "无", "未记录"}:
                continue
            target = by_record.get(linked_b1)
            if not target or target.get("category_key") != "b1":
                issues.append(f"{current or item.get('proof_prefix')}批注关联的{linked_b1}不存在。")
                continue
            target_reference = target.get("event_reference") or {}
            reciprocal = {part.strip() for part in str(target_reference.get("linked_b2_records", "")).split("、")}
            if current not in reciprocal or reference.get("link_group_id") != target_reference.get("link_group_id"):
                issues.append(f"{current or item.get('proof_prefix')}与{linked_b1}的关联批注不一致。")
    return issues


def _table1_protection_issues(path: Path) -> list[str]:
    workbook = load_workbook(path, read_only=False, data_only=False, keep_links=False)
    try:
        worksheet = workbook["Sheet1"]
        issues: list[str] = []
        if not worksheet.protection.sheet:
            issues.append("表1工作表保护已被移除，请重点核对公式和计算分。")
        if any(
            isinstance(cell.value, str) and cell.value.startswith("=") and not cell.protection.locked
            for row in worksheet.iter_rows()
            for cell in row
        ):
            issues.append("表1存在可直接修改的公式单元格。")
        if any(cell.comment and _record_reference_from_comment(cell.comment) for row in worksheet.iter_rows() for cell in row):
            if not worksheet.protection.objects:
                issues.append("表1赛事关联批注未受保护，关联信息需人工复核。")
        return issues
    finally:
        workbook.close()


def _table2_protection_issues(path: Path) -> list[str]:
    workbook = load_workbook(path, read_only=False, data_only=False, keep_links=False)
    try:
        worksheet = workbook["Sheet1"]
        issues: list[str] = []
        if not worksheet.protection.sheet:
            issues.append("表2工作表保护已被移除，请重点核对各项分数和总分。")
        for row in range(4, worksheet.max_row + 1):
            for column in (1, 10, 12, 13, 15, 17, 19, 21, 22):
                if not worksheet.cell(row, column).protection.locked:
                    issues.append("表2存在可直接修改的序号、分数或总分单元格。")
                    return issues
        return issues
    finally:
        workbook.close()


def _table1_items(path: Path, schema: dict[str, Any]) -> tuple[list[dict[str, Any]], str, str]:
    """提取审核页面需要的逐项表1字段，不返回工作簿路径或内部坐标。"""
    workbook = load_workbook(path, read_only=False, data_only=False, keep_links=False)
    try:
        worksheet = workbook["Sheet1"]
        marker_version = _assistant_format_marker(workbook)
        items: list[dict[str, Any]] = []
        b2_display_index = 0
        for category in schema.get("categories", []):
            category_key = str(category["key"])
            for row_offset in range(int(category["capacity"])):
                row = int(category["start_row"]) + row_offset
                fields: list[dict[str, str]] = []
                event_reference = None
                record_reference = None
                for field in category.get("fields", []):
                    cell = worksheet.cell(row, int(field["column"]))
                    fields.append(
                        {
                            "key": str(field["key"]),
                            "label": str(field["label"]),
                            "value": _display_cell(cell.value),
                        }
                    )
                    parsed_reference = _record_reference_from_comment(cell.comment)
                    if parsed_reference:
                        record_reference = parsed_reference
                        event_reference = parsed_reference.get("event_reference")
                active_values = [field["value"] for field in fields if field["key"] != "proof_status"]
                if not any(active_values):
                    continue
                if category_key in {"b2", "academic"}:
                    b2_display_index += 1
                    prefix = f"B2-{b2_display_index}"
                else:
                    prefix = f"{category_key.upper()}-{row_offset + 1}"
                proof_status = next((field["value"] for field in fields if field["key"] == "proof_status"), "")
                standard_reference = bool(
                    marker_version == ASSISTANT_RECORD_FORMAT_VERSION
                    and record_reference
                    and record_reference.get("category_key") == category_key
                )
                items.append(
                    {
                        "record_id": str(record_reference.get("record_id")) if standard_reference else f"ordinary:{category_key}:{row}",
                        "source_confidence": "standard" if standard_reference else "position",
                        "category": "B2" if category_key == "academic" else category_key.upper(),
                        "category_key": category_key,
                        "category_label": str(category["label"]),
                        "index": b2_display_index if category_key in {"b2", "academic"} else row_offset + 1,
                        "proof_prefix": prefix,
                        "proof_status": proof_status,
                        "fields": fields,
                        "proof_files": [],
                        "event_reference": event_reference,
                    }
                )
        _restore_event_links(items)
        record_ids = [str(item["record_id"]) for item in items]
        standard = (
            marker_version == ASSISTANT_RECORD_FORMAT_VERSION
            and all(item["source_confidence"] == "standard" for item in items)
            and len(record_ids) == len(set(record_ids))
        )
        return items, "assistant_standard" if standard else "ordinary", marker_version if standard else ""
    finally:
        workbook.close()


def _record_from_table1_items(student: dict[str, str], items: list[dict[str, Any]], schema: dict[str, Any]) -> Any:
    entries: dict[str, list[dict[str, Any]]] = {str(category["key"]): [] for category in schema.get("categories", [])}
    for item in items:
        category_key = str(item["category_key"])
        event_reference = item.get("event_reference") or {}
        entries[category_key].append(
            {
                "id": str(item.get("record_id") or f"{category_key}-{len(entries[category_key]) + 1}"),
                "values": {field["key"]: field["value"] for field in item["fields"]},
                "proofs": [],
                "catalog_event_id": "audit-matched" if event_reference.get("status") == "matched" else "",
                "catalog_event_name": str(event_reference.get("catalog_event_name", "")),
                "event_match_status": str(event_reference.get("status", "")),
                "unlisted_event_acknowledged": event_reference.get("status") != "matched",
            }
        )
    project = validate_fill_project(
        {
            "schema_version": 1,
            "project_id": "audit-reconstruction",
            "template_version": str(schema.get("template_version", "")),
            "student": student,
            "entries": entries,
        },
        schema,
    )
    return build_record_from_project(project, schema)


def _proof_correspondence_issues(proofs: list[str], items: list[dict[str, Any]]) -> list[str]:
    issues: list[str] = []
    direct = [name for name in proofs if name.count("/") == 1]
    if len(direct) != len(set(direct)):
        issues.append("证明材料目录中存在重复文件名。")
    expected = {str(item["proof_prefix"]): item for item in items}
    grouped: dict[str, list[int | None]] = {}
    allowed_extensions = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".doc", ".docx", ".xls", ".xlsx"}
    for name in direct:
        filename = Path(name).name
        match = re.fullmatch(r"(B1|B2|C1|C2|C3|C4)-(\d+)(?:-(\d+))?\.[^.]+", filename, re.IGNORECASE)
        if not match:
            continue
        prefix = f"{match.group(1).upper()}-{int(match.group(2))}"
        suffix = int(match.group(3)) if match.group(3) else None
        grouped.setdefault(prefix, []).append(suffix)
        if Path(filename).suffix.lower() not in allowed_extensions:
            issues.append(f"{prefix}使用了不支持的证明材料扩展名。")
        if prefix not in expected:
            issues.append(f"{prefix}存在材料，但表1中没有对应项目。")
        elif name not in expected[prefix]["proof_files"]:
            expected[prefix]["proof_files"].append(name)
    for prefix, suffixes in grouped.items():
        if len(suffixes) == 1 and suffixes[0] is None:
            continue
        numbered = sorted(value for value in suffixes if value is not None)
        if len(numbered) != len(suffixes) or numbered != list(range(1, len(suffixes) + 1)):
            issues.append(f"{prefix}的多份材料编号不连续。")
    for prefix, item in expected.items():
        if item["proof_status"] and "尚未开出" not in item["proof_status"] and not item["proof_files"]:
            issues.append(f"{prefix}在表1中声明有证明，但ZIP中未找到对应材料。")
    return issues


def _attach_item_fingerprints(items: list[dict[str, Any]], file_fingerprints: dict[str, str]) -> None:
    for item in items:
        payload = {
            "category_key": item.get("category_key"),
            "fields": item.get("fields", []),
            "event_reference": item.get("event_reference"),
            "proofs": [
                {"name": name, "sha256": file_fingerprints.get(name, "")}
                for name in item.get("proof_files", [])
            ],
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        item["fingerprint"] = hashlib.sha256(encoded).hexdigest()


def _table2_matches_record(path: Path, record: Any) -> bool:
    try:
        records, parse_issues = parse_table2_file(path, DEFAULT_CONFIG)
    except Exception:  # noqa: BLE001 - audit returns one bounded issue
        return False
    if parse_issues or len(records) != 1:
        return False
    candidate = records[0]
    profile_pairs = [
        (candidate.term, record.term),
        (candidate.name, record.name),
        (candidate.student_id, record.student_id),
        (candidate.grade, record.grade),
        (candidate.class_name, record.class_name),
        (candidate.major, record.major),
    ]
    if any(comparable_text(left) != comparable_text(right) for left, right in profile_pairs):
        return False
    detail_pairs = {
        "b1_items": record.b1_detail,
        "b2_items": record.b2_detail,
        "c1_items": record.c1_detail,
        "c2_items": record.c2_detail,
        "c3_items": record.c3_detail,
        "c4_items": record.c4_detail,
    }
    if any(
        comparable_text(candidate.raw_detail_text.get(key, "")) != comparable_text(value)
        for key, value in detail_pairs.items()
    ):
        return False
    score_pairs = {
        "b1_total": record.b1_total,
        "b2_total": record.b2_total,
        "b_total": record.b_total,
        "c1_total": record.c1_total,
        "c2_total": record.c2_total,
        "c3_total": record.c3_total,
        "c4_total": record.c4_total,
        "c_total": record.c_total,
    }
    return all(
        candidate.scores.get(key) is not None
        and abs(float(candidate.scores[key]) - float(value)) <= 0.01
        for key, value in score_pairs.items()
    )


def audit_student_archives(
    *, uploads: list[FileStorage], config: dict, request_id: str, require_table2: bool = True,
    class_table2: FileStorage | None = None,
) -> dict[str, Any]:
    if not uploads:
        raise ApiError(400, "INVALID_REQUEST", "请至少选择一份学生ZIP。", {"field": "archives"})
    if len(uploads) > int(config["MAX_TABLE2_FILES"]):
        raise ApiError(400, "INVALID_REQUEST", "ZIP数量超过限制。", {"field": "archives"})
    results: list[dict[str, Any]] = []
    event_catalog = _audit_event_catalog(config)
    with tempfile.TemporaryDirectory(prefix="assistant_audit_") as temporary:
        workspace = Path(temporary)
        class_advisors_by_student: dict[str, str] = {}
        class_advisor = ""
        if class_table2 is not None and class_table2.filename:
            if Path(class_table2.filename).suffix.lower() != ".xlsx":
                raise ApiError(400, "INVALID_REQUEST", "班级表2必须是 .xlsx 文件。", {"field": "class_table2"})
            class_table2_path = workspace / "class_table2.xlsx"
            class_table2.save(class_table2_path)
            if class_table2_path.stat().st_size > int(config["MAX_UPLOAD_BYTES"]):
                raise ApiError(413, "UPLOAD_TOO_LARGE", "班级表2超过大小限制。", {"field": "class_table2"})
            try:
                class_records, _ = parse_table2_file(class_table2_path, DEFAULT_CONFIG)
            except Exception as exc:  # noqa: BLE001 - 返回固定错误，不暴露班级表内容
                raise ApiError(422, "INVALID_WORKBOOK", "班级表2无法读取辅导员信息。") from exc
            advisor_candidates: dict[str, set[str]] = {}
            all_advisors: set[str] = set()
            for class_record in class_records:
                advisor = str(class_record.advisor or "").strip()
                student_id = str(class_record.student_id or "").strip()
                if not advisor:
                    continue
                all_advisors.add(advisor)
                if student_id:
                    advisor_candidates.setdefault(student_id, set()).add(advisor)
            class_advisors_by_student = {
                student_id: next(iter(advisors))
                for student_id, advisors in advisor_candidates.items()
                if len(advisors) == 1
            }
            if len(all_advisors) == 1:
                class_advisor = next(iter(all_advisors))
        for index, upload in enumerate(uploads, start=1):
            if Path(upload.filename or "").suffix.lower() != ".zip":
                results.append({"index": index, "status": "invalid", "issues": ["文件不是ZIP。"]})
                continue
            path = workspace / f"archive_{index}.zip"
            upload.save(path)
            if path.stat().st_size > int(config["MAX_UPLOAD_BYTES"]):
                results.append({"index": index, "status": "invalid", "issues": ["ZIP超过大小限制。"]})
                continue
            issues: list[str] = []
            try:
                with ZipFile(path) as archive:
                    members = [info for info in archive.infolist() if not info.is_dir()]
                    if any(".." in Path(info.filename.replace("\\", "/")).parts for info in members):
                        raise BadZipFile("unsafe path")
                    total_uncompressed = sum(info.file_size for info in members)
                    if total_uncompressed > int(config["MAX_UPLOAD_BYTES"]) * 8:
                        raise BadZipFile("expanded content too large")
                    names = [info.filename.replace("\\", "/") for info in members]
                    file_fingerprints = {
                        name: hashlib.sha256(archive.read(info)).hexdigest()
                        for info, name in zip(members, names, strict=True)
                    }
                    submission_fingerprint = hashlib.sha256(
                        json.dumps(file_fingerprints, sort_keys=True, separators=(",", ":")).encode("utf-8")
                    ).hexdigest()
                    if len(names) != len(set(names)):
                        issues.append("ZIP中存在重复路径。")
                    table1 = [name for name in names if "表1：" in name and name.endswith(".xlsx")]
                    table2 = [name for name in names if "表2：" in name and name.endswith(".xlsx")]
                    proofs = [name for name in names if name.startswith("证明材料/")]
                    if len(table1) != 1:
                        issues.append("应包含且仅包含一份规范命名的表1。")
                    if require_table2 and len(table2) != 1:
                        issues.append("应包含且仅包含一份规范命名的表2。")
                    elif len(table2) > 1:
                        issues.append("最多只能包含一份规范命名的表2。")
                    nested = [name for name in proofs if name.count("/") > 1]
                    if nested:
                        issues.append("证明材料目录中仍有项目子文件夹。")
                    bad_proofs = [name for name in proofs if not _valid_proof_name(Path(name).name)]
                    if bad_proofs:
                        issues.append("存在不符合 B1-1 或 B1-1-1 格式的材料名称。")
                    student: dict[str, str] | None = None
                    categories: dict[str, dict[str, Any]] | None = None
                    items: list[dict[str, Any]] = []
                    source_kind = "ordinary"
                    source_version = ""
                    if len(table1) == 1:
                        table1_path = workspace / f"audit_table1_{index}.xlsx"
                        table1_path.write_bytes(archive.read(table1[0]))
                        schema = assistant_schema(config)
                        try:
                            validate_table1_template(table1_path, schema)
                        except (FillProjectError, BadZipFile, OSError, ValueError):
                            issues.append("表1模板版本或结构与当前规则不兼容。")
                        else:
                            issues.extend(_table1_protection_issues(table1_path))
                        try:
                            records, parse_logs = parse_table1_source(table1_path)
                        except Exception:  # noqa: BLE001 - audit reports a safe workbook issue
                            records, parse_logs = [], ["invalid"]
                        if parse_logs or len(records) != 1:
                            issues.append("表1内容无法按兼容模板读取。")
                        else:
                            parsed_record = records[0]
                            student = {
                                "term": parsed_record.term,
                                "name": parsed_record.name,
                                "student_id": parsed_record.student_id,
                                "grade": parsed_record.grade,
                                "class_name": parsed_record.class_name,
                                "major": parsed_record.major,
                                "advisor": parsed_record.advisor,
                            }
                            if not student["advisor"]:
                                # 辅导员标准班级包中的个人提交不重复携带表2，需从整班表2按学号回填。
                                student["advisor"] = class_advisors_by_student.get(parsed_record.student_id, "") or class_advisor
                            record = parsed_record
                            can_compare_table2 = False
                            try:
                                items, source_kind, source_version = _table1_items(table1_path, schema)
                                record = _record_from_table1_items(student, items, schema)
                                can_compare_table2 = True
                            except (FillProjectError, KeyError, ValueError, OSError):
                                issues.append("表1逐项字段无法读取。")
                            else:
                                issues.extend(_proof_correspondence_issues(proofs, items))
                                issues.extend(_event_link_issues(items))
                                _attach_catalog_guidance(items, event_catalog)
                                _attach_item_fingerprints(items, file_fingerprints)

                            categories = {
                                "B1": {"detail": record.b1_detail, "total": record.b1_total},
                                "B2": {"detail": record.b2_detail, "total": record.b2_total},
                                "C1": {"detail": record.c1_detail, "total": record.c1_total},
                                "C2": {"detail": record.c2_detail, "total": record.c2_total},
                                "C3": {"detail": record.c3_detail, "total": record.c3_total},
                                "C4": {"detail": record.c4_detail, "total": record.c4_total},
                            }

                            expected_names = student_output_names(record)
                            if Path(upload.filename or "").name != expected_names.archive:
                                issues.append("ZIP文件名不符合“姓名+学号.zip”规范。")
                            if Path(table1[0]).name != expected_names.table1:
                                issues.append("表1文件名不符合姓名、年级和固定标题规范。")
                            if len(table2) == 1:
                                if Path(table2[0]).name != expected_names.table2:
                                    issues.append("表2文件名不符合姓名、年级和固定标题规范。")
                                table2_path = workspace / f"audit_table2_{index}.xlsx"
                                table2_path.write_bytes(archive.read(table2[0]))
                                try:
                                    _validate_table2_template(table2_path)
                                except ApiError:
                                    issues.append("表2模板版本或结构与当前规则不兼容。")
                                else:
                                    issues.extend(_table2_protection_issues(table2_path))
                                try:
                                    table2_records, _ = parse_table2_file(table2_path, DEFAULT_CONFIG)
                                except Exception:  # noqa: BLE001 - profile fallback stays bounded to this workbook
                                    table2_records = []
                                if len(table2_records) == 1 and table2_records[0].advisor:
                                    student["advisor"] = table2_records[0].advisor
                                if can_compare_table2 and not _table2_matches_record(table2_path, record):
                                    issues.append("表2基础信息、项目详情或分数与表1不一致。")
                    results.append(
                        {
                            "index": index,
                            "status": "ok" if not issues else "needs_review",
                            "issues": issues,
                            "counts": {"table1": len(table1), "table2": len(table2), "proofs": len(proofs)},
                            "student": student,
                            "categories": categories,
                            "items": items,
                            "proof_files": proofs,
                            "source_kind": source_kind,
                            "source_version": source_version,
                            "audit_parser_version": AUDIT_PARSER_VERSION,
                            "template_version": assistant_manifest(config).get("template_version", ""),
                            "file_fingerprints": file_fingerprints,
                            "submission_fingerprint": submission_fingerprint,
                        }
                    )
            except (BadZipFile, OSError):
                results.append({"index": index, "status": "invalid", "issues": ["ZIP无法安全读取。"]})
        logger.info("assistant_audited request_id=%s archive_count=%d", request_id, len(uploads))
    return {
        "contract_version": 2,
        "results": results,
        "summary": {
            "total": len(results),
            "ok": sum(item["status"] == "ok" for item in results),
            "needs_review": sum(item["status"] == "needs_review" for item in results),
            "invalid": sum(item["status"] == "invalid" for item in results),
        },
        "retention": "请求完成前已清理服务器临时文件。",
    }


def _valid_proof_name(filename: str) -> bool:
    stem = Path(filename).stem
    parts = stem.split("-")
    if len(parts) not in {2, 3} or parts[0] not in {"B1", "B2", "C1", "C2", "C3", "C4"}:
        return False
    return all(part.isdigit() and int(part) > 0 for part in parts[1:])
