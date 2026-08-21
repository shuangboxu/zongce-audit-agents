from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Sequence
from xml.etree import ElementTree
from xml.sax.saxutils import escape

import pandas as pd
from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils.cell import column_index_from_string, get_column_letter, range_boundaries
from openpyxl.utils.datetime import to_excel

from zongce_audit.normalization import comparable_text, normalize_text

from .table1_completeness import MARKERS, check_table1_completeness


SECTION_FIELDS: dict[str, dict[str, int]] = {
    "B1实践创新参与": {
        "实践创新赛事名称": 3,
        "赛事开始时间": 5,
        "竞赛类型": 7,
        "完成情况": 9,
        "得分": 11,
        "证明材料": 12,
    },
    "B2创新成果": {
        "实践创新赛事名称": 3,
        "赛事开始时间": 4,
        "级别": 5,
        "名次": 7,
        "团队参与系数": 10,
        "参与系数": 11,
        "证明材料": 12,
        "预计得分": 13,
    },
    "C1社会工作": {
        "组织/班号": 3,
        "任职开始时间": 5,
        "职务": 6,
        "正副职": 9,
        "得分": 10,
        "证明材料": 12,
    },
    "C2社会实践": {
        "实践名称": 3,
        "实践开始时间": 5,
        "参与系数": 6,
        "参与分": 7,
        "获奖等级": 8,
        "获奖分": 11,
        "证明材料": 12,
        "参与分+获奖分": 13,
    },
    "C3文体活动": {
        "活动名称": 3,
        "活动举办时间": 5,
        "参与分": 6,
        "团队系数": 7,
        "获奖等级": 8,
        "获奖分": 11,
        "证明材料": 12,
        "参与分+获奖分": 13,
    },
    "C4志愿服务": {
        "志愿服务活动名称": 3,
        "活动时间": 6,
        "志愿时长": 8,
        "得分": 10,
        "证明材料": 12,
    },
}

SECTION_MARKERS = {
    "B1实践创新参与": MARKERS["b1"],
    "B2创新成果": MARKERS["b2"],
    "C1社会工作": MARKERS["c1"],
    "C2社会实践": MARKERS["c2"],
    "C3文体活动": MARKERS["c3"],
    "C4志愿服务": MARKERS["c4"],
}


@dataclass(frozen=True)
class RepairIssue:
    issue_id: str
    code: str
    sheet: str
    cell: str | None
    row: int | None
    column: str | None
    section: str
    field_key: str
    field_label: str
    message: str
    current_value: str
    editor: dict[str, Any]
    preview: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "issue_id": self.issue_id,
            "code": self.code,
            "sheet": self.sheet,
            "cell": self.cell,
            "row": self.row,
            "column": self.column,
            "section": self.section,
            "field_key": self.field_key,
            "field_label": self.field_label,
            "message": self.message,
            "current_value": self.current_value,
            "editor": self.editor,
            "preview": self.preview,
        }


@dataclass(frozen=True)
class ExtendedValidation:
    """A validation stored in Excel's x14 worksheet extension."""

    validation_type: str | None
    formula1: str | None
    formula2: str | None
    sqref: str
    allow_blank: bool


def _issue_id(sheet: str, cell: str | None, field_label: str, message: str) -> str:
    raw = f"{sheet}|{cell or ''}|{field_label}|{message}".encode("utf-8")
    return "issue_" + hashlib.sha256(raw).hexdigest()[:16]


def _display_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (pd.Timestamp, date)):
        return value.strftime("%Y-%m")
    return normalize_text(value)


def _merged_range(ws, coordinate: str):
    for merged_range in ws.merged_cells.ranges:
        if coordinate in merged_range:
            return merged_range
    return None


def _merged_anchor(ws, coordinate: str) -> str:
    merged_range = _merged_range(ws, coordinate)
    if merged_range is not None:
        return ws.cell(merged_range.min_row, merged_range.min_col).coordinate
    return coordinate


def _resolved_value(ws, row: int, column: int) -> Any:
    cell = ws.cell(row, column)
    if not isinstance(cell, MergedCell):
        return cell.value
    coordinate = _merged_anchor(ws, cell.coordinate)
    return ws[coordinate].value


def _find_marker_row(ws, keyword: str) -> int | None:
    target = comparable_text(keyword)
    for row in ws.iter_rows():
        row_text = comparable_text(" ".join(_display_value(cell.value) for cell in row if cell.value is not None))
        if target and target in row_text:
            return row[0].row
    return None


def _find_basic_target(ws, label: str) -> str | None:
    label_norm = comparable_text(label)
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 25), max_col=min(ws.max_column, 20)):
        for cell in row:
            text = comparable_text(cell.value)
            if not text or (text != label_norm and label_norm not in text):
                continue
            label_max_col = cell.column
            for merged_range in ws.merged_cells.ranges:
                if cell.coordinate in merged_range:
                    label_max_col = merged_range.max_col
                    break
            target = ws.cell(cell.row, label_max_col + 1).coordinate
            return _merged_anchor(ws, target)
    return None


def _validation_for_cell(ws, coordinate: str):
    merged_range = _merged_range(ws, coordinate)
    candidates = [coordinate]
    if merged_range is not None:
        candidates = [
            ws.cell(row, column).coordinate
            for row in range(merged_range.min_row, merged_range.max_row + 1)
            for column in range(merged_range.min_col, merged_range.max_col + 1)
        ]
    for validation in ws.data_validations.dataValidation:
        if any(candidate in validation for candidate in candidates):
            return validation
    return None


def _extended_validations(path: str | Path, sheet_name: str) -> list[ExtendedValidation]:
    """Read x14 data validations that openpyxl intentionally discards on load."""
    namespaces = {
        "x14": "http://schemas.microsoft.com/office/spreadsheetml/2009/9/main",
        "xm": "http://schemas.microsoft.com/office/excel/2006/main",
    }
    try:
        with zipfile.ZipFile(path, "r") as archive:
            part_name = _worksheet_part(archive, sheet_name)
            worksheet = ElementTree.fromstring(archive.read(part_name))
    except (KeyError, OSError, ValueError, zipfile.BadZipFile, ElementTree.ParseError):
        return []

    validations: list[ExtendedValidation] = []
    for element in worksheet.findall(".//x14:dataValidation", namespaces):
        sqref = element.findtext("xm:sqref", default="", namespaces=namespaces).strip()
        if not sqref:
            continue
        validations.append(
            ExtendedValidation(
                validation_type=element.attrib.get("type"),
                formula1=element.findtext("x14:formula1/xm:f", default=None, namespaces=namespaces),
                formula2=element.findtext("x14:formula2/xm:f", default=None, namespaces=namespaces),
                sqref=sqref,
                allow_blank=element.attrib.get("allowBlank", "0").lower() in {"1", "true"},
            )
        )
    return validations


def _extended_validation_for_cell(
    ws,
    coordinate: str,
    validations: Sequence[ExtendedValidation],
) -> ExtendedValidation | None:
    merged_range = _merged_range(ws, coordinate)
    candidates = [coordinate]
    if merged_range is not None:
        candidates = [
            ws.cell(row, column).coordinate
            for row in range(merged_range.min_row, merged_range.max_row + 1)
            for column in range(merged_range.min_col, merged_range.max_col + 1)
        ]
    candidate_positions = []
    for candidate in candidates:
        match = re.fullmatch(r"([A-Z]+)(\d+)", candidate)
        if match:
            candidate_positions.append((int(match.group(2)), column_index_from_string(match.group(1))))

    for validation in validations:
        for reference in validation.sqref.split():
            try:
                min_col, min_row, max_col, max_row = range_boundaries(reference.replace("$", ""))
            except (TypeError, ValueError):
                continue
            if any(min_row <= row <= max_row and min_col <= column <= max_col for row, column in candidate_positions):
                return validation
    return None


def _values_from_range(wb, sheet_name: str, range_ref: str) -> list[str]:
    if sheet_name not in wb.sheetnames:
        return []
    values: list[str] = []
    selected = wb[sheet_name][range_ref]
    if hasattr(selected, "value"):
        rows = ((selected,),)
    elif selected and hasattr(selected[0], "value"):
        rows = (selected,)
    else:
        rows = selected
    for row in rows:
        for cell in row:
            value = _display_value(cell.value)
            if value and value not in values:
                values.append(value)
    return values


def _list_options(wb, formula: str | None) -> list[str]:
    raw = (formula or "").strip()
    if not raw:
        return []
    if raw.startswith('"') and raw.endswith('"'):
        return [item.strip() for item in re.split(r"[,;]", raw[1:-1]) if item.strip()]
    expression = raw.lstrip("=")
    defined = wb.defined_names.get(expression)
    if defined is not None:
        values: list[str] = []
        try:
            for sheet_name, range_ref in defined.destinations:
                for value in _values_from_range(wb, sheet_name, range_ref):
                    if value not in values:
                        values.append(value)
        except (AttributeError, TypeError, ValueError):
            return []
        return values
    match = re.fullmatch(r"(?:'([^']+)'|([^!]+))!(\$?[A-Z]+\$?\d+(?::\$?[A-Z]+\$?\d+)?)", expression)
    if match:
        sheet_name = match.group(1) or match.group(2)
        return _values_from_range(wb, sheet_name, match.group(3).replace("$", ""))
    return []


def _editor_for_cell(
    wb,
    ws,
    coordinate: str,
    extended_validations: Sequence[ExtendedValidation] = (),
) -> dict[str, Any]:
    coordinate = _merged_anchor(ws, coordinate)
    cell = ws[coordinate]
    if cell.data_type == "f":
        return {"type": "readonly", "editable": False, "reason": "该单元格由公式计算，请修改其依赖字段。"}
    if ws.protection.sheet and cell.protection.locked:
        return {"type": "readonly", "editable": False, "reason": "该单元格在原表1中已锁定。"}
    validation = _validation_for_cell(ws, coordinate)
    if validation is not None and validation.type == "list":
        options = _list_options(wb, validation.formula1)
        return {
            "type": "select",
            "editable": bool(options),
            "options": options,
            "allow_blank": bool(validation.allow_blank),
            "reason": "" if options else "无法安全解析原表1的联动下拉选项，请选择跳过并在 Excel 中修改。",
        }
    if validation is not None and validation.type in {"whole", "decimal"}:
        return {
            "type": "number",
            "editable": True,
            "integer": validation.type == "whole",
            "minimum": validation.formula1,
            "maximum": validation.formula2,
        }
    if validation is not None and validation.type == "date":
        return {"type": "date", "editable": True}
    extended_validation = _extended_validation_for_cell(ws, coordinate, extended_validations)
    if extended_validation is not None and extended_validation.validation_type == "list":
        options = _list_options(wb, extended_validation.formula1)
        return {
            "type": "select",
            "editable": bool(options),
            "options": options,
            "allow_blank": extended_validation.allow_blank,
            "reason": "" if options else "无法安全解析原表1的联动下拉选项，请选择跳过并在 Excel 中修改。",
        }
    if extended_validation is not None and extended_validation.validation_type in {"whole", "decimal"}:
        return {
            "type": "number",
            "editable": True,
            "integer": extended_validation.validation_type == "whole",
            "minimum": extended_validation.formula1,
            "maximum": extended_validation.formula2,
        }
    if extended_validation is not None and extended_validation.validation_type == "date":
        return {"type": "date", "editable": True}
    number_format = (cell.number_format or "").lower()
    if any(token in number_format for token in ("yyyy", "yy-", "mm-", "dd")):
        return {"type": "date", "editable": True}
    return {"type": "text", "editable": True, "max_length": 5000}


def _preview_for_section(ws_values, section: str, row: int, target: str) -> dict[str, Any]:
    header_row = _find_marker_row(ws_values, SECTION_MARKERS[section]) or max(1, row - 1)
    columns = sorted(set(SECTION_FIELDS[section].values()))
    start_col, end_col = min(columns), max(columns)
    items: list[dict[str, Any]] = []
    column = start_col
    while column <= end_col:
        coordinate = ws_values.cell(row, column).coordinate
        merged_range = _merged_range(ws_values, coordinate)
        merged_end = min(end_col, merged_range.max_col) if merged_range is not None else column
        span = merged_end - column + 1
        column_label = get_column_letter(column)
        if span > 1:
            column_label = f"{column_label}:{get_column_letter(merged_end)}"
        items.append(
            {
                "column": column_label,
                "header": _display_value(_resolved_value(ws_values, header_row, column)) or get_column_letter(column),
                "value": _display_value(_resolved_value(ws_values, row, column)),
                "target": _merged_anchor(ws_values, coordinate) == target,
                "span": span,
            }
        )
        column = merged_end + 1
    return {"kind": "row", "header_row": header_row, "data_row": row, "columns": items}


def _preview_for_basic(ws_values, label: str, coordinate: str) -> dict[str, Any]:
    return {
        "kind": "row",
        "header_row": None,
        "data_row": ws_values[coordinate].row,
        "columns": [{"column": ws_values[coordinate].column_letter, "header": label, "value": _display_value(ws_values[coordinate].value), "target": True}],
    }


def inspect_table1_repair_issues(path: str | Path, sheet_name: str = "Sheet1") -> list[RepairIssue]:
    source = Path(path)
    messages = check_table1_completeness(source, sheet_name=sheet_name)
    extended_validations = _extended_validations(source, sheet_name)
    workbook = load_workbook(source, data_only=False, keep_links=False)
    values_workbook = load_workbook(source, data_only=True, keep_links=False)
    if sheet_name not in workbook.sheetnames:
        return []
    ws = workbook[sheet_name]
    values_ws = values_workbook[sheet_name]
    issues: list[RepairIssue] = []
    seen_cell_issues: set[tuple[str, str]] = set()

    for message in messages:
        section_match = re.fullmatch(r"(.+) 第(\d+)行缺少：(.+)", message)
        if section_match:
            section, row_text, field_label = section_match.groups()
            row = int(row_text)
            column = SECTION_FIELDS.get(section, {}).get(field_label)
            coordinate = _merged_anchor(ws, ws.cell(row, column).coordinate) if column else None
            issue_key = ("MISSING_REQUIRED_FIELD", coordinate or "")
            if coordinate and issue_key in seen_cell_issues:
                continue
            editor = _editor_for_cell(workbook, ws, coordinate, extended_validations) if coordinate else {"type": "readonly", "editable": False, "reason": "未定位到可修改单元格。"}
            preview = _preview_for_section(values_ws, section, row, coordinate) if coordinate and section in SECTION_FIELDS else {"kind": "message", "columns": []}
            current_value = _display_value(values_ws[coordinate].value) if coordinate else ""
            if coordinate and current_value:
                continue
            if coordinate:
                seen_cell_issues.add(issue_key)
            issues.append(
                RepairIssue(
                    issue_id=_issue_id(sheet_name, coordinate, field_label, message),
                    code="MISSING_REQUIRED_FIELD",
                    sheet=sheet_name,
                    cell=coordinate,
                    row=row,
                    column=ws[coordinate].column_letter if coordinate else None,
                    section=section,
                    field_key=f"{section}:{field_label}",
                    field_label=field_label,
                    message=message,
                    current_value=current_value,
                    editor=editor,
                    preview=preview,
                )
            )
            continue

        basic_match = re.fullmatch(r"基础信息缺少：(.+)", message)
        if basic_match:
            field_label = basic_match.group(1)
            coordinate = _find_basic_target(ws, field_label)
            issue_key = ("MISSING_BASIC_FIELD", coordinate or "")
            if coordinate and issue_key in seen_cell_issues:
                continue
            editor = _editor_for_cell(workbook, ws, coordinate, extended_validations) if coordinate else {"type": "readonly", "editable": False, "reason": "未定位到可修改单元格。"}
            preview = _preview_for_basic(values_ws, field_label, coordinate) if coordinate else {"kind": "message", "columns": []}
            current_value = _display_value(values_ws[coordinate].value) if coordinate else ""
            if coordinate and current_value:
                continue
            if coordinate:
                seen_cell_issues.add(issue_key)
            issues.append(
                RepairIssue(
                    issue_id=_issue_id(sheet_name, coordinate, field_label, message),
                    code="MISSING_BASIC_FIELD",
                    sheet=sheet_name,
                    cell=coordinate,
                    row=ws[coordinate].row if coordinate else None,
                    column=ws[coordinate].column_letter if coordinate else None,
                    section="基础信息",
                    field_key=f"profile:{field_label}",
                    field_label=field_label,
                    message=message,
                    current_value=current_value,
                    editor=editor,
                    preview=preview,
                )
            )
            continue

        issues.append(
            RepairIssue(
                issue_id=_issue_id(sheet_name, None, "表1结构", message),
                code="TABLE1_STRUCTURE_WARNING",
                sheet=sheet_name,
                cell=None,
                row=None,
                column=None,
                section="表1结构",
                field_key="structure",
                field_label="表1结构",
                message=message,
                current_value="",
                editor={"type": "readonly", "editable": False, "reason": "该问题需要在 Excel 中修复表格结构。"},
                preview={"kind": "message", "columns": []},
            )
        )

    return issues


def validate_editor_value(
    editor: dict[str, Any],
    value: Any,
    *,
    allow_empty: bool = False,
) -> str | int | float | None:
    if not editor.get("editable"):
        raise ValueError(editor.get("reason") or "该字段不可在线修改。")
    text = "" if value is None else str(value).strip()
    if not text:
        if allow_empty:
            return None
        raise ValueError("修改值不能为空；如果暂不处理，请选择跳过。")
    if editor["type"] == "select":
        options = [str(option) for option in editor.get("options", [])]
        if text not in options:
            raise ValueError("修改值不在原表1下拉选项中。")
        return text
    if editor["type"] == "number":
        try:
            number = float(text)
        except ValueError as exc:
            raise ValueError("请输入有效数字。") from exc
        if editor.get("integer") and not number.is_integer():
            raise ValueError("请输入整数。")
        return int(number) if number.is_integer() else number
    if editor["type"] == "date":
        try:
            date.fromisoformat(text)
        except ValueError as exc:
            raise ValueError("请输入有效日期。") from exc
        return text
    if len(text) > int(editor.get("max_length", 5000)):
        raise ValueError("输入内容过长。")
    return text


def validate_repair_value(issue: RepairIssue, value: Any) -> str | int | float:
    normalized = validate_editor_value(issue.editor, value)
    if normalized is None:  # pragma: no cover - repair issues never allow clearing
        raise ValueError("修改值不能为空；如果暂不处理，请选择跳过。")
    return normalized


def _worksheet_part(archive: zipfile.ZipFile, sheet_name: str) -> str:
    ns = {
        "main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "rel": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        "pkg": "http://schemas.openxmlformats.org/package/2006/relationships",
    }
    workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    relationship_id = None
    for sheet in workbook.findall("main:sheets/main:sheet", ns):
        if sheet.attrib.get("name") == sheet_name:
            relationship_id = sheet.attrib.get(f"{{{ns['rel']}}}id")
            break
    if relationship_id is None:
        raise ValueError("表格中不存在目标工作表。")
    relationships = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    for relationship in relationships.findall("pkg:Relationship", ns):
        if relationship.attrib.get("Id") == relationship_id:
            target = relationship.attrib["Target"].lstrip("/")
            return target if target.startswith("xl/") else f"xl/{target}"
    raise ValueError("无法定位目标工作表文件。")


def _cell_xml(coordinate: str, style: str | None, value: str | int | float | None, editor_type: str) -> bytes:
    style_attr = f' s="{style}"' if style is not None else ""
    if value is None:
        return f'<c r="{coordinate}"{style_attr}/>'.encode("utf-8")
    if editor_type == "number":
        number = str(value)
        return f'<c r="{coordinate}"{style_attr} t="n"><v>{number}</v></c>'.encode("utf-8")
    if editor_type == "date":
        serial = to_excel(date.fromisoformat(str(value)))
        return f'<c r="{coordinate}"{style_attr} t="n"><v>{serial}</v></c>'.encode("utf-8")
    text = str(value)
    space = ' xml:space="preserve"' if text != text.strip() else ""
    return f'<c r="{coordinate}"{style_attr} t="inlineStr"><is><t{space}>{escape(text)}</t></is></c>'.encode("utf-8")


def patch_workbook_cell(
    path: str | Path,
    sheet_name: str,
    coordinate: str,
    value: str | int | float | None,
    editor_type: str,
) -> None:
    source = Path(path)
    with zipfile.ZipFile(source, "r") as archive:
        part_name = _worksheet_part(archive, sheet_name)
        members = [(info, archive.read(info.filename)) for info in archive.infolist()]
    sheet_bytes = next(data for info, data in members if info.filename == part_name)
    coordinate_bytes = re.escape(coordinate.encode("ascii"))
    cell_pattern = re.compile(
        rb'<c\b(?=[^>]*\br="' + coordinate_bytes + rb'")[^>]*(?<!/)>.*?</c>'
        rb'|<c\b(?=[^>]*\br="' + coordinate_bytes + rb'")[^>]*/>',
        re.DOTALL,
    )
    match = cell_pattern.search(sheet_bytes)
    style = None
    if editor_type == "formula_cache":
        if match and b"<f" in match.group(0):
            cleared = re.sub(rb"<v(?:\s[^>]*)?>.*?</v>", b"", match.group(0), flags=re.DOTALL)
            sheet_bytes = sheet_bytes[: match.start()] + cleared + sheet_bytes[match.end() :]
        temporary = source.with_suffix(source.suffix + ".tmp")
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as output:
            for info, data in members:
                output.writestr(info, sheet_bytes if info.filename == part_name else data)
        temporary.replace(source)
        return
    if match:
        style_match = re.search(rb'\bs="([^"]+)"', match.group(0).split(b">", 1)[0])
        style = style_match.group(1).decode("ascii") if style_match else None
        sheet_bytes = sheet_bytes[: match.start()] + _cell_xml(coordinate, style, value, editor_type) + sheet_bytes[match.end() :]
    else:
        row_number = int(re.search(r"\d+", coordinate).group(0))
        row_pattern = re.compile(rb'(<row\b(?=[^>]*\br="' + str(row_number).encode("ascii") + rb'")[^>]*>)(.*?)(</row>)', re.DOTALL)
        row_match = row_pattern.search(sheet_bytes)
        if not row_match:
            raise ValueError("原表1中未找到可修改的目标行。")
        body = row_match.group(2)
        target_column = column_index_from_string(re.match(r"[A-Z]+", coordinate).group(0))
        insert_at = len(body)
        for existing in re.finditer(rb'<c\b(?=[^>]*\br="([A-Z]+)\d+")[^>]*>', body):
            existing_column = column_index_from_string(existing.group(1).decode("ascii"))
            if existing_column > target_column:
                insert_at = existing.start()
                break
        body = body[:insert_at] + _cell_xml(coordinate, None, value, editor_type) + body[insert_at:]
        replacement = row_match.group(1) + body + row_match.group(3)
        sheet_bytes = sheet_bytes[: row_match.start()] + replacement + sheet_bytes[row_match.end() :]

    temporary = source.with_suffix(source.suffix + ".tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as output:
        for info, data in members:
            output.writestr(info, sheet_bytes if info.filename == part_name else data)
    temporary.replace(source)


def patch_workbook_cells(
    path: str | Path,
    changes: Sequence[tuple[str, str, str | int | float | None, str]],
) -> None:
    """Apply several OOXML cell changes atomically, preserving x14 validations."""

    source = Path(path)
    temporary = source.with_suffix(source.suffix + ".transaction")
    shutil.copy2(source, temporary)
    try:
        for sheet_name, coordinate, value, editor_type in changes:
            patch_workbook_cell(temporary, sheet_name, coordinate, value, editor_type)
        temporary.replace(source)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _resolve_libreoffice(executable: str | None = None) -> Path | None:
    candidate = executable or shutil.which("soffice") or shutil.which("libreoffice")
    if not candidate:
        return None
    path = Path(candidate)
    if path.suffix.lower() in {".cmd", ".bat"} and path.is_file():
        wrapper = path.read_text(encoding="utf-8", errors="ignore")
        match = re.search(r'"([^"]*soffice\.(?:com|exe))"', wrapper, re.IGNORECASE)
        if match and Path(match.group(1)).is_file():
            return Path(match.group(1))
    return path


def recalculate_workbook(source_path: str | Path, output_path: str | Path, executable: str | None = None) -> Path:
    source = Path(source_path)
    output = Path(output_path)
    soffice = _resolve_libreoffice(executable)
    if soffice is None:
        raise RuntimeError("服务器未安装 LibreOffice，无法安全重新计算表1公式。")
    with tempfile.TemporaryDirectory(prefix="web_audit_recalc_") as temporary:
        workspace = Path(temporary)
        input_dir = workspace / "input"
        result_dir = workspace / "result"
        profile_dir = workspace / "profile"
        input_dir.mkdir()
        result_dir.mkdir()
        profile_dir.mkdir()
        staged = input_dir / "corrected-table1.xlsx"
        shutil.copy2(source, staged)
        profile_uri = profile_dir.resolve().as_uri()
        command = [
            str(soffice),
            "--headless",
            f"-env:UserInstallation={profile_uri}",
            "--convert-to",
            "xlsx",
            "--outdir",
            str(result_dir),
            str(staged),
        ]
        completed = subprocess.run(command, capture_output=True, text=True, timeout=90, check=False)
        recalculated = result_dir / staged.name
        if completed.returncode != 0 or not recalculated.is_file():
            raise RuntimeError("表1公式重新计算失败。")
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(recalculated, output)
    return output
