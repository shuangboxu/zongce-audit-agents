from __future__ import annotations

import re
import hashlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.packaging.custom import StringProperty
from openpyxl.workbook.properties import CalcProperties

from zongce_audit.normalization import comparable_text, normalize_text

from .models import StudentFillRecord
from .workbook_view import reset_workbook_view
from .workbook_protection import ensure_profile_data_validations, protect_table1_workbook


PROJECT_SCHEMA_VERSION = 1
ASSISTANT_RECORD_FORMAT_VERSION = "1"
ASSISTANT_RECORD_COMMENT_HEADER = "[综测填写助手记录]"
ASSISTANT_RECORD_COMMENT_AUTHOR = "综测表格填写助手"
ASSISTANT_FORMAT_PROPERTY = "ZongceFillAssistantFormat"
ASSISTANT_PROJECT_PROPERTY = "ZongceFillAssistantProject"
STUDENT_ID_PATTERN = re.compile(r"\d{6,20}")
MONTH_PATTERN = re.compile(r"(?:19|20)\d{2}-(?:0[1-9]|1[0-2])")


@dataclass(frozen=True)
class ProjectValidationIssue:
    path: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"path": self.path, "message": self.message}


class FillProjectError(ValueError):
    def __init__(self, issues: list[ProjectValidationIssue]):
        self.issues = issues
        super().__init__(issues[0].message if issues else "填写项目无效。")


def _text(value: Any, maximum: int = 200) -> str:
    return re.sub(r"\s+", " ", normalize_text(value)).strip()[:maximum]


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _fmt_number(value: float) -> str:
    return str(int(round(value))) if abs(value - round(value)) < 1e-9 else f"{value:.2f}".rstrip("0").rstrip(".")


def _field_map(category: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(field["key"]): field for field in category.get("fields", [])}


def _option(field: dict[str, Any], value: str) -> dict[str, Any] | None:
    for option in field.get("options", []):
        if isinstance(option, str) and comparable_text(option) == comparable_text(value):
            return {"value": option}
        if isinstance(option, dict) and comparable_text(option.get("value", "")) == comparable_text(value):
            return option
    return None


def _category_map(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(category["key"]): category for category in schema.get("categories", [])}


def _entry_values(entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return {}
    values = entry.get("values")
    return values if isinstance(values, dict) else {}


def validate_fill_project(project: Any, schema: dict[str, Any]) -> dict[str, Any]:
    issues: list[ProjectValidationIssue] = []
    if not isinstance(project, dict):
        raise FillProjectError([ProjectValidationIssue("project", "填写项目必须是 JSON 对象。")])
    if project.get("schema_version") != PROJECT_SCHEMA_VERSION:
        issues.append(ProjectValidationIssue("schema_version", "填写项目版本不受支持，请先更新或迁移项目。"))

    student = project.get("student")
    if not isinstance(student, dict):
        student = {}
        issues.append(ProjectValidationIssue("student", "请填写学生基本信息。"))
    required_profile = {
        "term": "统计学期",
        "name": "姓名",
        "student_id": "学号",
        "grade": "年级",
        "class_name": "班级",
        "major": "专业",
    }
    normalized_student: dict[str, str] = {}
    for key, label in required_profile.items():
        normalized_student[key] = _text(student.get(key), 100)
        if not normalized_student[key]:
            issues.append(ProjectValidationIssue(f"student.{key}", f"请填写{label}。"))
    normalized_student["advisor"] = _text(student.get("advisor"), 100)
    if normalized_student["student_id"] and not STUDENT_ID_PATTERN.fullmatch(normalized_student["student_id"]):
        issues.append(ProjectValidationIssue("student.student_id", "学号应为 6 至 20 位数字。"))
    for key, field in schema.get("profile_fields", {}).items():
        value = normalized_student.get(str(key), "")
        options = [str(option.get("value", "") if isinstance(option, dict) else option) for option in field.get("options", [])]
        if field.get("type") == "select" and value and options:
            selected = next((option for option in options if comparable_text(option) == comparable_text(value)), None)
            if selected is None:
                output_values = schema.get("profile_output_values", {})
                key_values = output_values.get(str(key), {}) if isinstance(output_values, dict) else {}
                if isinstance(key_values, dict):
                    selected = next(
                        (
                            option
                            for option in options
                            if comparable_text(key_values.get(option, "")) == comparable_text(value)
                        ),
                        None,
                    )
            if selected is None:
                issues.append(ProjectValidationIssue(f"student.{key}", f"{field.get('label', key)}不在允许选项中。"))
            else:
                normalized_student[str(key)] = selected
    class_rule = next(
        (item for item in schema.get("profile_rules", {}).get("items", []) if item.get("class_name") == normalized_student["class_name"]),
        None,
    )
    if class_rule and normalized_student["advisor"] and class_rule.get("advisor") and comparable_text(normalized_student["advisor"]) != comparable_text(class_rule["advisor"]):
        issues.append(ProjectValidationIssue("student.advisor", "辅导员与所选行政班级不一致。"))

    entries = project.get("entries")
    if not isinstance(entries, dict):
        entries = {}
        issues.append(ProjectValidationIssue("entries", "项目分类数据无效。"))
    categories = _category_map(schema)
    normalized_entries: dict[str, list[dict[str, Any]]] = {}
    for category_key, category in categories.items():
        raw_entries = entries.get(category_key, [])
        if not isinstance(raw_entries, list):
            issues.append(ProjectValidationIssue(f"entries.{category_key}", "分类项目必须是列表。"))
            raw_entries = []
        capacity = int(category.get("capacity", 0))
        active_count = sum(
            1 for entry in raw_entries
            if not isinstance(entry, dict) or not bool(entry.get("excluded_from_scoring"))
        )
        if active_count > capacity:
            issues.append(ProjectValidationIssue(f"entries.{category_key}", f"{category.get('label', category_key)}最多填写 {capacity} 项。"))
        fields = _field_map(category)
        normalized_category: list[dict[str, Any]] = []
        for index, raw_entry in enumerate(raw_entries):
            entry_path = f"entries.{category_key}.{index}"
            if not isinstance(raw_entry, dict):
                issues.append(ProjectValidationIssue(entry_path, "项目内容无效。"))
                continue
            if bool(raw_entry.get("excluded_from_scoring")):
                continue
            values = _entry_values(raw_entry)
            normalized_values: dict[str, Any] = {}
            for field_key, field in fields.items():
                field_path = f"{entry_path}.values.{field_key}"
                field_type = str(field.get("type", "text"))
                raw_value = values.get(field_key)
                if field_type == "number":
                    if raw_value in (None, ""):
                        if field.get("required"):
                            issues.append(ProjectValidationIssue(field_path, f"请填写{field.get('label', field_key)}。"))
                        normalized_values[field_key] = None
                        continue
                    try:
                        number = float(raw_value)
                    except (TypeError, ValueError):
                        issues.append(ProjectValidationIssue(field_path, f"{field.get('label', field_key)}必须是数字。"))
                        number = 0.0
                    minimum = field.get("minimum")
                    maximum = field.get("maximum")
                    if minimum is not None and number < float(minimum):
                        issues.append(ProjectValidationIssue(field_path, f"{field.get('label', field_key)}不能小于 {minimum}。"))
                    if maximum is not None and number > float(maximum):
                        issues.append(ProjectValidationIssue(field_path, f"{field.get('label', field_key)}不能大于 {maximum}。"))
                    normalized_values[field_key] = number
                    continue
                value = _text(raw_value, int(field.get("maximum_length", 200)))
                if field.get("required") and not value:
                    issues.append(ProjectValidationIssue(field_path, f"请填写{field.get('label', field_key)}。"))
                if field_type == "month" and value and not MONTH_PATTERN.fullmatch(value):
                    issues.append(ProjectValidationIssue(field_path, f"{field.get('label', field_key)}应使用 YYYY-MM。"))
                if field.get("options") and value:
                    selected = _option(field, value)
                    if selected is None:
                        issues.append(ProjectValidationIssue(field_path, f"{field.get('label', field_key)}不在允许选项中。"))
                    else:
                        value = str(selected.get("value", value))
                normalized_values[field_key] = value

            raw_proofs = raw_entry.get("proofs", [])
            if not isinstance(raw_proofs, list):
                issues.append(ProjectValidationIssue(f"{entry_path}.proofs", "证明材料清单无效。"))
                raw_proofs = []
            normalized_proofs: list[dict[str, Any]] = []
            for proof_index, proof in enumerate(raw_proofs[:20]):
                if not isinstance(proof, dict):
                    issues.append(ProjectValidationIssue(f"{entry_path}.proofs.{proof_index}", "证明材料信息无效。"))
                    continue
                normalized_proofs.append(
                    {
                        "name": _text(proof.get("name"), 180),
                        "size": max(0, int(_number(proof.get("size")))),
                        "type": _text(proof.get("type"), 100),
                        "sha256": _text(proof.get("sha256"), 64).lower(),
                    }
                )
            normalized_category.append(
                {
                    "id": _text(raw_entry.get("id"), 80) or f"{category_key}-{index + 1}",
                    "values": normalized_values,
                    "proofs": normalized_proofs,
                    "catalog_event_id": _text(raw_entry.get("catalog_event_id"), 100),
                    "catalog_event_name": _text(raw_entry.get("catalog_event_name"), 240),
                    "event_match_status": (
                        str(raw_entry.get("event_match_status"))
                        if raw_entry.get("event_match_status") in {"matched", "unlisted"}
                        else ""
                    ),
                    "unlisted_event_acknowledged": bool(raw_entry.get("unlisted_event_acknowledged")),
                    "b1_resolution": (
                        str(raw_entry.get("b1_resolution"))
                        if raw_entry.get("b1_resolution") in {"create", "linked", "previous_year", "keep"}
                        else ""
                    ),
                    "linked_b1_id": _text(raw_entry.get("linked_b1_id"), 80),
                }
            )
            if category_key in {"b1", "b2"} and normalized_values.get("name"):
                normalized_entry = normalized_category[-1]
                if not normalized_entry["catalog_event_id"] and not normalized_entry["unlisted_event_acknowledged"]:
                    issues.append(
                        ProjectValidationIssue(
                            f"{entry_path}.catalog_event_id",
                            "请选择对应的《睿信书院B类综测赛事名单》赛事，或确认该赛事暂未收录。",
                        )
                    )
        normalized_entries[category_key] = normalized_category

    b1_ids = [str(entry.get("id", "")) for entry in normalized_entries.get("b1", [])]
    duplicated_b1_ids = {entry_id for entry_id in b1_ids if b1_ids.count(entry_id) > 1}
    if duplicated_b1_ids:
        issues.append(ProjectValidationIssue("entries.b1", "B1记录标识重复，请刷新项目后重试。"))
    known_b1_ids = set(b1_ids)
    for index, entry in enumerate(normalized_entries.get("b2", [])):
        linked_b1_id = str(entry.get("linked_b1_id", ""))
        resolution = str(entry.get("b1_resolution", ""))
        if linked_b1_id and linked_b1_id not in known_b1_ids:
            issues.append(ProjectValidationIssue(f"entries.b2.{index}.linked_b1_id", "关联的B1记录不存在，请重新选择。"))
        if linked_b1_id:
            entry["b1_resolution"] = resolution if resolution in {"create", "linked"} else "linked"
        elif resolution in {"create", "linked"}:
            issues.append(ProjectValidationIssue(f"entries.b2.{index}.linked_b1_id", "本学年关联的B2必须选择一条B1记录。"))

    if issues:
        raise FillProjectError(issues)
    return {
        "schema_version": PROJECT_SCHEMA_VERSION,
        "project_id": _text(project.get("project_id"), 80),
        "student": normalized_student,
        "entries": normalized_entries,
        "template_version": _text(project.get("template_version"), 80),
        "catalog_version": _text(project.get("catalog_version"), 100),
    }


def _option_value(schema: dict[str, Any], category_key: str, field_key: str, value: str, attribute: str, default: float = 0.0) -> float:
    category = _category_map(schema)[category_key]
    field = _field_map(category)[field_key]
    option = _option(field, value)
    return _number(option.get(attribute)) if option else default


def _proof(values: dict[str, Any]) -> str:
    return _text(values.get("proof_status")) or "尚未开出证明"


def _profile_output_value(schema: dict[str, Any], key: str, value: str) -> str:
    output_values = schema.get("profile_output_values", {})
    key_values = output_values.get(key, {}) if isinstance(output_values, dict) else {}
    if not isinstance(key_values, dict):
        return value
    return str(key_values.get(value, value))


def build_record_from_project(project: dict[str, Any], schema: dict[str, Any]) -> StudentFillRecord:
    student = project["student"]
    entries = project["entries"]

    b1_lines: list[str] = []
    b1_scores: list[float] = []
    for entry in entries["b1"]:
        values = entry["values"]
        score = _option_value(schema, "b1", "contest_type", values["contest_type"], "score")
        b1_scores.append(score)
        b1_lines.append(
            f"{len(b1_lines) + 1}、{values['name']}，{values['date']}，{values['contest_type']}，"
            f"{values['completion']}，{_proof(values)}，{_fmt_number(score)}分"
        )

    b2_lines: list[str] = []
    b2_scores: list[float] = []
    for entry in entries["b2"]:
        values = entry["values"]
        level_score = _option_value(schema, "b2", "level", values["level"], "score")
        rank_factor = _option_value(schema, "b2", "rank", values["rank"], "coefficient")
        participation_factor = _option_value(schema, "b2", "participation", values["participation"], "coefficient")
        score = level_score * rank_factor * participation_factor
        b2_scores.append(score)
        b2_lines.append(
            f"{len(b2_lines) + 1}、{values['name']}，{values['date']}，{values['level']}，{values['rank']}，"
            f"{values['participation']}，{_proof(values)}，{_fmt_number(score)}分"
        )
    for entry in entries["academic"]:
        values = entry["values"]
        base = _option_value(schema, "academic", "achievement_type", values["achievement_type"], "score")
        factor = _option_value(schema, "academic", "author_role", values["author_role"], "coefficient")
        score = base * factor
        b2_scores.append(score)
        b2_lines.append(
            f"{len(b2_lines) + 1}、{values['name']}，{values['date']}，{values['achievement_type']}，"
            f"{values['author_role']}，{_proof(values)}，{_fmt_number(score)}分"
        )

    c1_lines: list[str] = []
    c1_scores: list[float] = []
    for entry in entries["c1"]:
        values = entry["values"]
        score = _number(values["score"])
        c1_scores.append(score)
        c1_lines.append(
            f"{len(c1_lines) + 1}、{values['organization']}，{values['position']}，{values['role']}，"
            f"{values['date']}，{_proof(values)}，{_fmt_number(score)}分"
        )

    c2_lines: list[str] = []
    c2_scores: list[float] = []
    for entry in entries["c2"]:
        values = entry["values"]
        participation_score = 5 * _option_value(schema, "c2", "participation", values["participation"], "participation_coefficient")
        award_score = _option_value(schema, "c2", "award", values["award"], "score")
        award_factor = _option_value(schema, "c2", "participation", values["participation"], "award_coefficient")
        score = participation_score + award_score * award_factor
        c2_scores.append(score)
        c2_lines.append(
            f"{len(c2_lines) + 1}、{values['name']}，{values['date']}，{values['participation']}，"
            f"{values['award']}，{_proof(values)}，{_fmt_number(score)}分"
        )

    c3_lines: list[str] = []
    c3_scores: list[float] = []
    for entry in entries["c3"]:
        values = entry["values"]
        participation_score = _number(values["participation_score"])
        award_base = _option_value(schema, "c3", "award", values["award"], "score")
        team_factor = _option_value(schema, "c3", "team", values["team"], "coefficient")
        award_score = award_base * team_factor
        score = participation_score + award_score
        c3_scores.append(score)
        c3_lines.append(
            f"{len(c3_lines) + 1}、{values['name']}，{values['date']}，{values['team']}，{values['award']}，"
            f"{_proof(values)}，参与分{_fmt_number(participation_score)}分，获奖分{_fmt_number(award_score)}分，"
            f"单项总分{_fmt_number(score)}分"
        )

    c4_lines: list[str] = []
    c4_scores: list[float] = []
    for entry in entries["c4"]:
        values = entry["values"]
        hours = _number(values["hours"])
        score = hours * 0.5
        c4_scores.append(score)
        c4_lines.append(
            f"{len(c4_lines) + 1}、{values['name']}，{values['date']}，{_fmt_number(hours)}小时，"
            f"{_proof(values)}，{_fmt_number(score)}分"
        )

    b1_total = round(min(40.0, sum(b1_scores)), 2)
    b2_total = round(min(100.0, sum(b2_scores)), 2)
    c1_total = round(min(40.0, sum(c1_scores)), 2)
    c2_total = round(min(20.0, sum(c2_scores)), 2)
    c3_total = round(min(30.0, sum(c3_scores)), 2)
    c4_total = round(min(10.0, sum(c4_scores)), 2)
    return StudentFillRecord(
        source="assistant-project",
        term=student["term"],
        name=student["name"],
        student_id=student["student_id"],
        grade=_profile_output_value(schema, "grade", student["grade"]),
        class_name=student["class_name"],
        advisor=student.get("advisor", ""),
        major=student["major"],
        b1_detail="\n\n".join(b1_lines),
        b2_detail="\n\n".join(b2_lines),
        c1_detail="\n\n".join(c1_lines),
        c2_detail="\n\n".join(c2_lines),
        c3_detail="\n\n".join(c3_lines),
        c4_detail="\n\n".join(c4_lines),
        b1_total=b1_total,
        b2_total=b2_total,
        b_total=round(min(100.0, b1_total + b2_total), 2),
        c1_total=c1_total,
        c2_total=c2_total,
        c3_total=c3_total,
        c4_total=c4_total,
        c_total=round(min(100.0, c1_total + c2_total + c3_total + c4_total), 2),
    )


def validate_table1_template(template_path: str | Path, schema: dict[str, Any]) -> None:
    workbook = load_workbook(template_path, data_only=False, read_only=False)
    try:
        if "Sheet1" not in workbook.sheetnames:
            raise FillProjectError([ProjectValidationIssue("table1_template", "表1模板缺少 Sheet1。")])
        worksheet = workbook["Sheet1"]
        issues: list[ProjectValidationIssue] = []
        for category in schema.get("categories", []):
            marker_cell = str(category.get("marker_cell", ""))
            marker_text = normalize_text(category.get("marker_text"))
            label = category.get("label", category.get("key"))
            start_row = int(category.get("start_row", 0))
            end_row = start_row + int(category.get("capacity", 0)) - 1
            if marker_cell and marker_text and marker_text not in normalize_text(worksheet[marker_cell].value):
                issues.append(ProjectValidationIssue("table1_template", f"表1模板缺少{label}区域。"))
            formula_count = sum(
                1
                for row in worksheet.iter_rows(min_row=start_row, max_row=end_row)
                for cell in row
                if isinstance(cell.value, str) and cell.value.startswith("=")
            )
            if formula_count == 0:
                issues.append(ProjectValidationIssue("table1_template", f"表1模板的{label}区域缺少公式。"))
            for field in category.get("fields", []):
                if field.get("type") != "select":
                    continue
                coordinate = worksheet.cell(start_row, int(field["column"])).coordinate
                if not any(coordinate in validation.sqref for validation in worksheet.data_validations.dataValidation):
                    issues.append(ProjectValidationIssue("table1_template", f"表1模板的{label}缺少{field.get('label')}下拉规则。"))
        if not workbook.defined_names:
            issues.append(ProjectValidationIssue("table1_template", "表1模板缺少命名区域。"))
        if not worksheet.merged_cells.ranges:
            issues.append(ProjectValidationIssue("table1_template", "表1模板缺少合并单元格结构。"))
        if issues:
            raise FillProjectError(issues)
    finally:
        workbook.close()


def _excel_month(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m")


def _record_numbers(project: dict[str, Any]) -> dict[tuple[str, str], str]:
    entries = project.get("entries", {})
    numbers: dict[tuple[str, str], str] = {}
    b2_index = 0
    for category_key in ("b1", "b2", "academic", "c1", "c2", "c3", "c4"):
        for index, entry in enumerate(entries.get(category_key, []), start=1):
            entry_id = str(entry.get("id", ""))
            if category_key in {"b2", "academic"}:
                b2_index += 1
                number = f"B2-{b2_index}"
            else:
                number = f"{category_key.upper()}-{index}"
            numbers[(category_key, entry_id)] = number
    return numbers


def _link_group_id(project_id: str, b1_id: str, b2_ids: list[str]) -> str:
    source = "|".join([project_id or "未记录项目", b1_id or "无B1", *sorted(b2_ids)])
    return f"关联组-{hashlib.sha256(source.encode('utf-8')).hexdigest()[:12]}"


def _record_comments(project: dict[str, Any]) -> dict[tuple[str, str], str]:
    entries = project.get("entries", {})
    b1_entries = entries.get("b1", [])
    b2_entries = entries.get("b2", [])
    record_numbers = _record_numbers(project)
    linked_b2: dict[str, list[dict[str, Any]]] = {str(entry.get("id")): [] for entry in b1_entries}
    for entry in b2_entries:
        linked_id = str(entry.get("linked_b1_id", ""))
        if linked_id in linked_b2:
            linked_b2[linked_id].append(entry)

    comments: dict[tuple[str, str], str] = {}
    project_id = str(project.get("project_id", ""))
    app_version = _text(project.get("app_version"), 40) or "未记录"
    catalog_version = _text(project.get("catalog_version"), 100) or "未记录"
    for category_key in ("b1", "b2", "academic", "c1", "c2", "c3", "c4"):
        for entry in entries.get(category_key, []):
            entry_id = str(entry.get("id", ""))
            record_number = record_numbers.get((category_key, entry_id), "未记录")
            lines = [
                ASSISTANT_RECORD_COMMENT_HEADER,
                f"格式版本：{ASSISTANT_RECORD_FORMAT_VERSION}",
                f"生成版本：{app_version}",
                f"项目编号：{project_id or '未记录'}",
                f"记录ID：{entry_id or '未记录'}",
                f"记录编号：{record_number}",
                f"类别：{category_key}",
            ]
            catalog_name = _text(entry.get("catalog_event_name"), 240)
            unlisted = bool(entry.get("unlisted_event_acknowledged")) and not entry.get("catalog_event_id")
            if category_key in {"b1", "b2", "c3"} and (catalog_name or unlisted):
                status = "未收录，已确认申请新增" if unlisted else "已匹配赛事名单"
                corresponding = catalog_name or "未关联《睿信书院B类综测赛事名单》"
                if category_key in {"b1", "b2"}:
                    linked_id = entry_id if category_key == "b1" else str(entry.get("linked_b1_id", ""))
                    related_b2 = linked_b2.get(linked_id, [])
                    related_b2_ids = [str(item.get("id", "")) for item in related_b2]
                    group_id = _link_group_id(project_id, linked_id, related_b2_ids or ([entry_id] if category_key == "b2" else []))
                    if category_key == "b1":
                        linked_b1_record = record_number
                        linked_b2_records = "、".join(
                            record_numbers.get(("b2", item_id), "")
                            for item_id in related_b2_ids
                            if record_numbers.get(("b2", item_id))
                        ) or "无"
                        participation_resolution = "本学年B1参与记录"
                    else:
                        linked_b1_record = record_numbers.get(("b1", linked_id), "") or "无"
                        linked_b2_records = record_number
                        participation_resolution = {
                            "create": "本学年已同步创建并关联B1",
                            "linked": "本学年已关联已有B1",
                            "previous_year": "参与分已在往年计入",
                            "keep": "已确认暂不关联B1",
                        }.get(str(entry.get("b1_resolution", "")), "未记录")
                    lines.extend([
                        f"关联组编号：{group_id}",
                        f"关联B1记录：{linked_b1_record}",
                        f"关联B2记录：{linked_b2_records}",
                        f"B1参与处理：{participation_resolution}",
                    ])
                lines.extend([
                    f"赛事名单状态：{status}",
                    f"对应名单赛事编号：{_text(entry.get('catalog_event_id'), 100) or '未记录'}",
                    f"对应名单赛事：{corresponding}",
                    f"赛事名单版本：{catalog_version}",
                ])
            comments[(category_key, entry_id)] = "\n".join(lines)
    return comments


def _comment_field_key(category: dict[str, Any]) -> str:
    fields = list(category.get("fields", []))
    event_field = next((field for field in fields if field.get("event_name")), None)
    preferred = next((field for field in fields if field.get("key") in {"name", "organization", "activity"}), None)
    selected = event_field or preferred or (fields[0] if fields else None)
    return str(selected.get("key", "")) if selected else ""


def _set_custom_property(workbook: Any, name: str, value: str) -> None:
    if name in workbook.custom_doc_props.names:
        del workbook.custom_doc_props[name]
    workbook.custom_doc_props.append(StringProperty(name=name, value=value))


def fill_table1_from_project(
    *,
    template_path: str | Path,
    output_path: str | Path,
    project: dict[str, Any],
    schema: dict[str, Any],
) -> Path:
    validate_table1_template(template_path, schema)
    workbook = load_workbook(template_path, data_only=False)
    worksheet = workbook["Sheet1"]
    student = project["student"]
    profile_cells = schema.get("profile_cells", {})
    profile_values = {
        "term": student["term"],
        "grade": _profile_output_value(schema, "grade", student["grade"]),
        "class_name": student["class_name"],
        "major": student["major"],
        "name": student["name"],
        "student_id": student["student_id"],
    }
    for key, cell in profile_cells.items():
        worksheet[str(cell)] = profile_values.get(key, "")

    categories = _category_map(schema)
    record_comments = _record_comments(project)
    _set_custom_property(workbook, ASSISTANT_FORMAT_PROPERTY, ASSISTANT_RECORD_FORMAT_VERSION)
    _set_custom_property(workbook, ASSISTANT_PROJECT_PROPERTY, str(project.get("project_id", "")))
    for category_key, category in categories.items():
        start_row = int(category["start_row"])
        capacity = int(category["capacity"])
        fields = _field_map(category)
        comment_field_key = _comment_field_key(category)
        for row in range(start_row, start_row + capacity):
            for field in fields.values():
                target = worksheet.cell(row, int(field["column"]))
                target.value = None
                if field.get("key") == comment_field_key:
                    target.comment = None
        for index, entry in enumerate(project["entries"][category_key]):
            row = start_row + index
            values = entry["values"]
            for field_key, field in fields.items():
                value = values.get(field_key)
                if field.get("type") == "month" and value:
                    target = worksheet.cell(row, int(field["column"]))
                    target.value = _excel_month(str(value))
                    target.number_format = "yyyy-mm"
                else:
                    worksheet.cell(row, int(field["column"])).value = value
                if field_key == comment_field_key:
                    target = worksheet.cell(row, int(field["column"]))
                    comment_text = record_comments.get((category_key, str(entry.get("id", ""))))
                    if comment_text:
                        target.comment = Comment(
                            comment_text,
                            ASSISTANT_RECORD_COMMENT_AUTHOR,
                        )

    if workbook.calculation is None:
        workbook.calculation = CalcProperties()
    workbook.calculation.calcMode = "auto"
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    ensure_profile_data_validations(workbook, schema)
    protect_table1_workbook(workbook, schema)
    reset_workbook_view(workbook, "Sheet1", 1)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output)
    return output
