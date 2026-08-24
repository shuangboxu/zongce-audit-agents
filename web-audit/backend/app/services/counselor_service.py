from __future__ import annotations

import logging
import re
import tempfile
from copy import copy, deepcopy
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont

from zongce_fill_table2.fill_project import FillProjectError, build_record_from_project, validate_fill_project
from zongce_fill_table2.models import StudentFillRecord
from zongce_fill_table2.table2_merger import sort_student_records
from zongce_fill_table2.template_writer import fill_template_with_records

from ..core.errors import ApiError
from .assistant_service import assistant_schema, assistant_template
from .table2_service import WorkbookResult


logger = logging.getLogger(__name__)
FINAL_ACTIONS = {"accept", "amend", "exclude"}
CATEGORY_DETAIL_FIELDS = {
    "b1": "b1_detail", "b2": "b2_detail", "academic": "b2_detail",
    "c1": "c1_detail", "c2": "c2_detail", "c3": "c3_detail", "c4": "c4_detail",
}
CATEGORY_TOTAL_FIELDS = {
    "b1": "b1_total", "b2": "b2_total", "academic": "b2_total",
    "c1": "c1_total", "c2": "c2_total", "c3": "c3_total", "c4": "c4_total",
}
RED = "FFFF0000"
PROFILE_FIELDS = {"term", "name", "student_id", "grade", "class_name", "major", "advisor"}


def _text(value: Any, maximum: int = 500) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:maximum]


def _latest_adjudications(values: Any) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    if not isinstance(values, list):
        return latest
    for raw in values:
        if not isinstance(raw, dict) or raw.get("status") in {"superseded", "conflicted"}:
            continue
        record_id = _text(raw.get("source_record_id"), 160)
        if not record_id:
            continue
        previous = latest.get(record_id)
        if previous is None or _text(previous.get("updated_at")) <= _text(raw.get("updated_at")):
            latest[record_id] = raw
    return latest


def _validate_adjudication(raw: dict[str, Any]) -> None:
    action = _text(raw.get("action"), 40)
    is_profile = _text(raw.get("source_record_id"), 160) == "profile"
    if action not in {"accept", "amend", "exclude", "return_for_appeal"}:
        raise ApiError(400, "INVALID_REQUEST", "辅导员裁决动作无效。")
    if is_profile and action == "exclude":
        raise ApiError(400, "INVALID_REQUEST", "基本信息不能排除，只能通过、直接修正或兼容已有退回记录。")
    if action != "accept" and not (is_profile and action == "amend"):
        if raw.get("appeal_policy") not in {"allowed", "denied"}:
            raise ApiError(400, "INVALID_REQUEST", "修改或排除记录必须明确是否允许申诉。")
    if action == "return_for_appeal" and raw.get("appeal_policy") != "allowed":
        raise ApiError(400, "INVALID_REQUEST", "退回学生修改必须允许学生申诉。")


def _amended_profile(student: dict[str, Any], adjudication: dict[str, Any] | None) -> dict[str, Any]:
    result = deepcopy(student)
    if not adjudication or _text(adjudication.get("action"), 40) != "amend":
        return result
    patches = adjudication.get("field_patches")
    if not isinstance(patches, list) or not patches:
        raise ApiError(400, "INVALID_REQUEST", "辅导员直接修正基本信息时至少要修改一个字段。")
    seen: set[str] = set()
    for patch in patches:
        if not isinstance(patch, dict):
            raise ApiError(400, "INVALID_REQUEST", "基本信息修改内容格式无效。")
        key = _text(patch.get("field_key"), 100)
        if key not in PROFILE_FIELDS or key in seen:
            raise ApiError(400, "INVALID_REQUEST", "基本信息包含不支持或重复的修改字段。")
        before = _text(patch.get("before"), 100)
        if before != _text(student.get(key), 100):
            raise ApiError(409, "COUNSELOR_SOURCE_CHANGED", "基本信息原值已变化，请刷新后重新修改。")
        result[key] = _text(patch.get("after"), 100)
        seen.add(key)
    return result


def _b1_reference_ids(items: list[dict[str, Any]]) -> dict[str, str]:
    candidates: dict[str, set[str]] = {}
    for item in items:
        if _text(item.get("category_key"), 40) != "b1":
            continue
        record_id = _text(item.get("record_id"), 160)
        if not record_id:
            continue
        reference = item.get("event_reference") if isinstance(item.get("event_reference"), dict) else {}
        aliases = {
            record_id,
            _text(item.get("proof_prefix"), 160),
            _text(reference.get("record_number"), 160),
        }
        for alias in aliases - {""}:
            candidates.setdefault(alias.casefold(), set()).add(record_id)
    # 标准审核结果用 UUID 作为稳定记录 ID，但 B2 关联仍保存 B1-3 这类显示编号。
    # 只转换唯一别名；重复编号继续由项目校验拦截，不能静默关联到错误记录。
    return {alias: next(iter(record_ids)) for alias, record_ids in candidates.items() if len(record_ids) == 1}


def _item_entry(item: dict[str, Any], b1_reference_ids: dict[str, str]) -> dict[str, Any]:
    reference = item.get("event_reference") if isinstance(item.get("event_reference"), dict) else {}
    linked_b1_id = _text(reference.get("linked_b1_record"), 160)
    if linked_b1_id in {"无", "未关联", "未记录"}:
        linked_b1_id = ""
    elif linked_b1_id:
        linked_b1_id = b1_reference_ids.get(linked_b1_id.casefold(), linked_b1_id)
    return {
        "id": _text(item.get("record_id"), 160),
        "values": {
            _text(field.get("key"), 100): field.get("value", "")
            for field in item.get("fields", []) if isinstance(field, dict) and field.get("key")
        },
        "proofs": [],
        "catalog_event_id": _text(reference.get("catalog_event_id"), 160),
        "catalog_event_name": _text(reference.get("catalog_event_name"), 300),
        "event_match_status": reference.get("status", ""),
        "unlisted_event_acknowledged": reference.get("status") != "matched",
        "linked_b1_id": linked_b1_id,
        "b1_resolution": "linked" if linked_b1_id else "keep",
    }


def _amended_item(item: dict[str, Any], adjudication: dict[str, Any], categories: dict[str, dict[str, Any]]) -> dict[str, Any]:
    result = {**item}
    target_key = _text(adjudication.get("target_category_key"), 40) or _text(item.get("category_key"), 40)
    if target_key not in categories:
        raise ApiError(400, "INVALID_REQUEST", "裁决后的计分类别不受当前规则支持。")
    patches = {
        _text(patch.get("field_key"), 100): patch.get("after", "")
        for patch in adjudication.get("field_patches", []) if isinstance(patch, dict) and patch.get("field_key")
    }
    source_values = {
        _text(field.get("key"), 100): field.get("value", "")
        for field in item.get("fields", []) if isinstance(field, dict)
    }
    result["category_key"] = target_key
    result["fields"] = [
        {"key": field["key"], "label": field.get("label", field["key"]), "value": patches.get(field["key"], source_values.get(field["key"], ""))}
        for field in categories[target_key].get("fields", [])
    ]
    return result


def _project(student: dict[str, Any], items: list[dict[str, Any]], schema: dict[str, Any]) -> dict[str, Any]:
    entries = {str(category["key"]): [] for category in schema.get("categories", [])}
    b1_reference_ids = _b1_reference_ids(items)
    for item in items:
        key = _text(item.get("category_key"), 40)
        if key not in entries:
            raise ApiError(400, "INVALID_REQUEST", "学生记录包含当前规则不支持的类别。")
        entries[key].append(_item_entry(item, b1_reference_ids))
    try:
        return validate_fill_project({
            "schema_version": 1,
            "project_id": "counselor-publication",
            "template_version": schema.get("template_version", ""),
            "student": student,
            "entries": entries,
        }, schema)
    except FillProjectError as exc:
        raise ApiError(422, "INVALID_COUNSELOR_RESULT", "辅导员裁决后的记录无法按当前规则重新计分。", {
            "issues": [issue.as_dict() for issue in exc.issues[:20]],
        }) from exc


def _schema_for_student(base: dict[str, Any], student: dict[str, Any]) -> dict[str, Any]:
    schema = deepcopy(base)
    profile_fields = schema.setdefault("profile_fields", {})
    for key in ("term", "grade", "class_name", "major", "advisor"):
        value = _text(student.get(key), 100)
        if not value:
            continue
        field = profile_fields.setdefault(key, {"label": key, "type": "select", "options": []})
        options = field.setdefault("options", [])
        if value not in options:
            options.append(value)
    grade = _text(student.get("grade"), 100)
    if grade:
        schema.setdefault("profile_output_values", {}).setdefault("grade", {})[grade] = grade
    rules = schema.setdefault("profile_rules", {})
    items = rules.setdefault("items", [])
    class_name = _text(student.get("class_name"), 100)
    if class_name and not any(_text(item.get("class_name"), 100) == class_name for item in items if isinstance(item, dict)):
        items.append({
            "class_name": class_name, "advisor": _text(student.get("advisor"), 100),
            "major": _text(student.get("major"), 100), "term": _text(student.get("term"), 100),
        })
    return schema


def _single_line(student: dict[str, Any], item: dict[str, Any], schema: dict[str, Any]) -> tuple[str, float]:
    isolated_item = deepcopy(item)
    # 单条渲染只用于生成公示中的原值/新值文本。B2 的计分不依赖 B1，
    # 因此这里移除跨记录关联，避免把合法的联合记录误判为悬空引用。
    if _text(isolated_item.get("category_key"), 40) == "b2":
        reference = isolated_item.get("event_reference")
        if isinstance(reference, dict):
            reference.pop("linked_b1_record", None)
    record = build_record_from_project(_project(student, [isolated_item], schema), schema)
    detail_name = CATEGORY_DETAIL_FIELDS[_text(item.get("category_key"), 40)]
    total_name = CATEGORY_TOTAL_FIELDS[_text(item.get("category_key"), 40)]
    detail = str(getattr(record, detail_name) or "")
    return re.sub(r"^1、", "", detail), float(getattr(record, total_name) or 0)


def _category_key_for_detail(name: str) -> tuple[str, ...]:
    if name == "b2_detail":
        return ("b2", "academic")
    return (name.split("_", 1)[0],)


def _score_text(value: float) -> str:
    return str(int(round(value))) if abs(value - round(value)) < 1e-9 else f"{value:.2f}".rstrip("0").rstrip(".")


def _field_level_amend_blocks(
    source_line: str,
    effective_line: str,
    adjudication: dict[str, Any],
    source_score: float,
    effective_score: float,
) -> list[str | TextBlock]:
    replacements: list[tuple[int, int, str, str]] = []
    for patch in adjudication.get("field_patches", []):
        if not isinstance(patch, dict):
            continue
        before = _text(patch.get("before"), 300)
        after = _text(patch.get("after"), 300)
        if not before or before == after:
            continue
        position = source_line.find(before)
        if position >= 0:
            replacements.append((position, position + len(before), before, after))
    if abs(source_score - effective_score) > 1e-9:
        before_score = f"{_score_text(source_score)}分"
        after_score = f"{_score_text(effective_score)}分"
        position = source_line.rfind(before_score)
        if position >= 0:
            replacements.append((position, position + len(before_score), before_score, after_score))
    replacements.sort(key=lambda item: item[0])
    if not replacements or any(replacements[index][0] < replacements[index - 1][1] for index in range(1, len(replacements))):
        return [
            TextBlock(InlineFont(color=RED, strike=True), source_line),
            TextBlock(InlineFont(color=RED), f"\n修改后：{effective_line}"),
        ]
    blocks: list[str | TextBlock] = []
    cursor = 0
    for start, end, before, after in replacements:
        if start > cursor:
            blocks.append(source_line[cursor:start])
        blocks.extend([
            TextBlock(InlineFont(color=RED, strike=True), before),
            TextBlock(InlineFont(color=RED), f" → {after}"),
        ])
        cursor = end
    if cursor < len(source_line):
        blocks.append(source_line[cursor:])
    return blocks


def _append_separator(blocks: list[str | TextBlock], separator: str = "\n\n") -> None:
    """Attach whitespace to a real run; Excel is stricter about whitespace-only rich-text runs."""
    if not blocks:
        return
    previous = blocks[-1]
    if isinstance(previous, TextBlock):
        previous.text = f"{previous.text}{separator}"
    else:
        blocks[-1] = f"{previous}{separator}"


def _rich_detail(
    *,
    detail_name: str,
    student: dict[str, Any],
    source_items: list[dict[str, Any]],
    effective_by_id: dict[str, dict[str, Any]],
    adjudications: dict[str, dict[str, Any]],
    schema: dict[str, Any],
) -> CellRichText | str:
    keys = _category_key_for_detail(detail_name)
    relevant = []
    for item in source_items:
        record_id = _text(item.get("record_id"), 160)
        source_key = _text(item.get("category_key"), 40)
        decision = adjudications.get(record_id)
        target_key = (_text(decision.get("target_category_key"), 40) or source_key) if decision and decision.get("action") == "amend" else source_key
        if source_key in keys or target_key in keys:
            relevant.append(item)
    blocks: list[str | TextBlock] = []
    for index, source in enumerate(relevant, start=1):
        record_id = _text(source.get("record_id"), 160)
        adjudication = adjudications.get(record_id)
        action = _text(adjudication.get("action"), 40) if adjudication else "accept"
        source_line, source_score = _single_line(student, source, schema)
        source_key = _text(source.get("category_key"), 40)
        target_key = (_text(adjudication.get("target_category_key"), 40) or source_key) if adjudication and action == "amend" else source_key
        if blocks:
            _append_separator(blocks)
        prefix = f"{index}、"
        if action == "exclude":
            blocks.extend([prefix, TextBlock(InlineFont(color=RED, strike=True), source_line)])
            reason = _text(adjudication.get("reason"))
            if reason:
                blocks.append(TextBlock(InlineFont(color=RED), f"\n（辅导员审核：{reason}）"))
            continue
        if action == "amend":
            effective = effective_by_id[record_id]
            effective_line, effective_score = _single_line(student, effective, schema)
            if source_key in keys and target_key not in keys:
                blocks.extend([prefix, TextBlock(InlineFont(color=RED, strike=True), source_line)])
            elif source_key not in keys and target_key in keys:
                blocks.extend([prefix, TextBlock(InlineFont(color=RED), effective_line)])
            else:
                blocks.append(prefix)
                blocks.extend(_field_level_amend_blocks(source_line, effective_line, adjudication, source_score, effective_score))
            reason = _text(adjudication.get("reason"))
            if reason:
                blocks.append(TextBlock(InlineFont(color=RED), f"\n（辅导员审核：{reason}）"))
            continue
        blocks.extend([prefix, source_line])
    if not any(isinstance(block, TextBlock) for block in blocks):
        return "".join(str(block) for block in blocks)
    return CellRichText(blocks)


def _headers(worksheet) -> tuple[int, dict[str, int]]:
    header_row = next((row for row in range(1, min(30, worksheet.max_row) + 1)
                       if any("姓名" in str(worksheet.cell(row, col).value or "") for col in range(1, worksheet.max_column + 1))
                       and any("学号" in str(worksheet.cell(row, col).value or "") for col in range(1, worksheet.max_column + 1))), None)
    if header_row is None:
        raise ValueError("Table2 header row was not found")
    values = [" | ".join(dict.fromkeys(_text(worksheet.cell(row, col).value) for row in range(max(1, header_row - 2), header_row + 1) if _text(worksheet.cell(row, col).value))) for col in range(1, worksheet.max_column + 1)]
    patterns = {
        "serial": ("序号",), "term": ("统计学期",), "name": ("姓名",), "student_id": ("学号",), "grade": ("书院年级",),
        "class_name": ("行政班级",), "advisor": ("辅导员",), "major": ("专业",),
        "b1_detail": ("比赛详情", "活动名称"), "b1_total": ("B1总分",),
        "b2_detail": ("比赛详情", "赛事名称"), "b2_total": ("B2总分",), "b_total": ("B项总分",),
        "c1_detail": ("社会工作详情",), "c1_total": ("C1总分",), "c2_detail": ("社会实践详情",), "c2_total": ("C2总分",),
        "c3_detail": ("文体活动详情",), "c3_total": ("C3总分",), "c4_detail": ("志愿服务详情",), "c4_total": ("C4总分",), "c_total": ("C项总分",),
    }
    result: dict[str, int] = {}
    for key, tokens in patterns.items():
        found = next((index for index, value in enumerate(values, start=1) if all(token.lower() in value.lower() for token in tokens)), None)
        if found is None:
            raise ValueError(f"Table2 column was not found: {key}")
        result[key] = found
    return header_row, result


def _render_redlines(
    output: Path,
    publications: dict[str, dict[str, Any]],
    schema: dict[str, Any],
) -> None:
    workbook = load_workbook(output, rich_text=True)
    worksheet = workbook["Sheet1"]
    header_row, columns = _headers(worksheet)
    for row in range(header_row + 1, worksheet.max_row + 1):
        student_id = _text(worksheet.cell(row, columns["student_id"]).value, 100)
        publication = publications.get(student_id)
        if not publication:
            continue
        profile_decision = publication.get("profile_adjudication")
        if profile_decision and _text(profile_decision.get("action"), 40) == "amend":
            for patch in profile_decision.get("field_patches", []):
                if not isinstance(patch, dict):
                    continue
                field_key = _text(patch.get("field_key"), 100)
                if field_key not in PROFILE_FIELDS:
                    continue
                before = _text(patch.get("before"), 100) or "未填写"
                after = _text(patch.get("after"), 100) or "未填写"
                worksheet.cell(row, columns[field_key]).value = CellRichText([
                    TextBlock(InlineFont(color=RED, strike=True), before),
                    TextBlock(InlineFont(color=RED), f" → {after}"),
                ])
        changed_categories = publication["changed_categories"]
        for detail_name in ("b1_detail", "b2_detail", "c1_detail", "c2_detail", "c3_detail", "c4_detail"):
            keys = set(_category_key_for_detail(detail_name))
            if not keys.intersection(changed_categories):
                continue
            worksheet.cell(row, columns[detail_name]).value = _rich_detail(
                detail_name=detail_name,
                student=publication["student"],
                source_items=publication["source_items"],
                effective_by_id=publication["effective_by_id"],
                adjudications=publication["adjudications"],
                schema=publication["schema"],
            )
            total_name = detail_name.replace("detail", "total")
            total_cell = worksheet.cell(row, columns[total_name])
            total_font = copy(total_cell.font)
            total_font.color = RED
            total_cell.font = total_font
        if changed_categories.intersection({"b1", "b2", "academic"}):
            total_cell = worksheet.cell(row, columns["b_total"])
            total_font = copy(total_cell.font)
            total_font.color = RED
            total_cell.font = total_font
        if changed_categories.intersection({"c1", "c2", "c3", "c4"}):
            total_cell = worksheet.cell(row, columns["c_total"])
            total_font = copy(total_cell.font)
            total_font.color = RED
            total_cell.font = total_font
    groups: dict[tuple[str, str], set[str]] = {}
    for student_id, publication in publications.items():
        student = publication["student"]
        groups.setdefault((_text(student.get("term"), 80), _text(student.get("grade"), 80)), set()).add(student_id)
    if len(groups) > 1:
        source = worksheet
        grouped_sheets = [source, *[workbook.copy_worksheet(source) for _ in range(len(groups) - 1)]]
        for target, ((term, grade), student_ids) in zip(grouped_sheets, groups.items(), strict=True):
            safe_title = re.sub(r"[\\/*?:\[\]]", "", f"{term}-{grade}").strip(" -")[:31] or "未识别范围"
            candidate = safe_title
            suffix = 2
            while candidate in workbook.sheetnames and candidate != target.title:
                candidate = f"{safe_title[:27]}-{suffix}"
                suffix += 1
            target.title = candidate
            for row in range(target.max_row, header_row, -1):
                if _text(target.cell(row, columns["student_id"]).value, 100) not in student_ids:
                    target.delete_rows(row)
            for serial, row in enumerate(range(header_row + 1, target.max_row + 1), start=1):
                target.cell(row, columns["serial"]).value = serial
                parts = [target.cell(row, columns[key]).coordinate for key in ("c1_total", "c2_total", "c3_total", "c4_total")]
                target.cell(row, columns["c_total"]).value = f"=SUM({','.join(parts)})"
    if "Sheet3" in workbook.sheetnames:
        workbook["Sheet3"].sheet_state = "hidden"
    for data_sheet in (
        sheet for sheet in workbook.worksheets
        if sheet.title != "Sheet3"
    ):
        last_row = max(
            [header_row]
            + [
                row for row in range(header_row + 1, data_sheet.max_row + 1)
                if _text(data_sheet.cell(row, columns["student_id"]).value, 100)
            ]
        )
        data_sheet.print_area = f"A1:V{last_row}"
        data_sheet.print_title_rows = f"{header_row}:{header_row}"
        data_sheet.page_setup.orientation = "landscape"
        data_sheet.page_setup.fitToWidth = 1
        data_sheet.page_setup.fitToHeight = 0
        data_sheet.sheet_properties.pageSetUpPr.fitToPage = True
        data_sheet.page_margins.left = 0.2
        data_sheet.page_margins.right = 0.2
        data_sheet.page_margins.top = 0.3
        data_sheet.page_margins.bottom = 0.3
    workbook.save(output)


def generate_counselor_publication(*, payload: Any, config: dict, request_id: str) -> WorkbookResult:
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ApiError(400, "INVALID_REQUEST", "辅导员公示请求版本无效。")
    students = payload.get("students")
    if not isinstance(students, list) or not students:
        raise ApiError(400, "INVALID_REQUEST", "请选择至少一名学生。")
    if len(students) > 2000:
        raise ApiError(400, "INVALID_REQUEST", "一次生成的学生数量超过限制。")
    schema = assistant_schema(config)
    categories = {str(category["key"]): category for category in schema.get("categories", [])}
    records: list[StudentFillRecord] = []
    publications: dict[str, dict[str, Any]] = {}
    adjudication_count = 0
    for student_payload in students:
        if not isinstance(student_payload, dict) or not isinstance(student_payload.get("result"), dict):
            raise ApiError(400, "INVALID_REQUEST", "学生审核结果格式无效。")
        result = student_payload["result"]
        student = result.get("student") if isinstance(result.get("student"), dict) else {}
        source_items = [item for item in result.get("items", []) if isinstance(item, dict)]
        decisions = _latest_adjudications(student_payload.get("adjudications"))
        for decision in decisions.values():
            _validate_adjudication(decision)
        profile_decision = decisions.get("profile")
        effective_student = _amended_profile(student, profile_decision)
        student_schema = _schema_for_student(schema, effective_student)
        effective_items: list[dict[str, Any]] = []
        effective_by_id: dict[str, dict[str, Any]] = {}
        changed_categories: set[str] = set()
        for item in source_items:
            record_id = _text(item.get("record_id"), 160)
            decision = decisions.get(record_id)
            action = _text(decision.get("action"), 40) if decision else "accept"
            if action == "exclude":
                changed_categories.add(_text(item.get("category_key"), 40))
                continue
            effective = _amended_item(item, decision, categories) if action == "amend" else item
            effective_items.append(effective)
            effective_by_id[record_id] = effective
            if action == "amend":
                changed_categories.update({_text(item.get("category_key"), 40), _text(effective.get("category_key"), 40)})
        record = build_record_from_project(_project(effective_student, effective_items, student_schema), student_schema)
        records.append(record)
        student_id = _text(effective_student.get("student_id"), 100)
        if student_id in publications:
            raise ApiError(409, "DUPLICATE_STUDENT", "公示范围内存在重复学号，请检查班级提交。")
        publications[student_id] = {
            "student": effective_student, "source_student": student, "profile_adjudication": profile_decision,
            "source_items": source_items, "effective_by_id": effective_by_id,
            "adjudications": decisions, "changed_categories": changed_categories, "schema": student_schema,
        }
        adjudication_count += len(decisions)
    requested_sort = payload.get("sort_by")
    preserve_record_order = requested_sort is not None
    if preserve_record_order:
        if not isinstance(requested_sort, str):
            raise ApiError(400, "INVALID_REQUEST", "排序方式无效。", {"field": "sort_by", "reason": "unsupported_value"})
        try:
            records = sort_student_records(records, requested_sort)
        except ValueError as exc:
            raise ApiError(400, "INVALID_REQUEST", "排序方式无效。", {"field": "sort_by", "reason": "unsupported_value"}) from exc
    with tempfile.TemporaryDirectory(prefix="web_audit_counselor_") as temporary:
        output = Path(temporary) / "counselor-publication.xlsx"
        try:
            fill_template_with_records(
                template_path=assistant_template(config, "table2"), output_path=output,
                records=records, preserve_record_order=preserve_record_order,
            )
            _render_redlines(output, publications, schema)
        except ApiError:
            raise
        except (ValueError, OSError) as exc:
            raise ApiError(422, "INVALID_WORKBOOK", "辅导员公示表2模板结构不兼容。") from exc
        payload_bytes = output.read_bytes()
    logger.info("counselor_publication_generated request_id=%s student_count=%d adjudication_count=%d", request_id, len(records), adjudication_count)
    return WorkbookResult(payload=payload_bytes, record_count=len(records), download_name="辅导员综测公示表2.xlsx")
