from __future__ import annotations

import re
import zipfile
from copy import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.styles import Color
from openpyxl.worksheet.worksheet import Worksheet

from .models import StudentFillRecord
from .workbook_view import reset_workbook_view

SORT_OPTIONS = {
    "keep": "按上传顺序",
    "name_pinyin": "姓名首字母拼音",
    "student_id": "学号",
    "class_name": "班级",
    "major": "专业",
    "b_total": "B项总分",
    "c_total": "C项总分",
}

SORT_ALIASES = {
    "keep": "keep",
    "原顺序": "keep",
    "按上传顺序": "keep",
    "name_pinyin": "name_pinyin",
    "姓名首字母拼音": "name_pinyin",
    "student_id": "student_id",
    "学号": "student_id",
    "class_name": "class_name",
    "班级": "class_name",
    "major": "major",
    "专业": "major",
    "b_total": "b_total",
    "B项总分": "b_total",
    "c_total": "c_total",
    "C项总分": "c_total",
}

# Use common GBK ranges to approximate Chinese pinyin initials (A-Z).
PINYIN_INITIAL_RANGES: list[tuple[int, int, str]] = [
    (-20319, -20284, "A"),
    (-20283, -19776, "B"),
    (-19775, -19219, "C"),
    (-19218, -18711, "D"),
    (-18710, -18527, "E"),
    (-18526, -18240, "F"),
    (-18239, -17923, "G"),
    (-17922, -17418, "H"),
    (-17417, -16475, "J"),
    (-16474, -16213, "K"),
    (-16212, -15641, "L"),
    (-15640, -15166, "M"),
    (-15165, -14923, "N"),
    (-14922, -14915, "O"),
    (-14914, -14631, "P"),
    (-14630, -14150, "Q"),
    (-14149, -14091, "R"),
    (-14090, -13319, "S"),
    (-13318, -12839, "T"),
    (-12838, -12557, "W"),
    (-12556, -11848, "X"),
    (-11847, -11056, "Y"),
    (-11055, -10247, "Z"),
]


@dataclass
class RowRecord:
    values: list[Any]
    worksheet: Worksheet
    row: int


def _norm_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _clone_cell_value(value: Any) -> Any:
    def _normalize_text(text: str) -> str:
        return text.replace("\r\n", "\n").replace("\r", "\n")

    def _normalize_font(text_block: TextBlock) -> TextBlock:
        new_part = copy(text_block)
        font = copy(text_block.font)
        color = copy(font.color) if font.color is not None else None
        if color is not None and getattr(color, "type", None) == "theme":
            # Excel is stricter with inline rich text than shared strings.
            # Theme 1 in these source files resolves to the default dark text.
            color = Color(rgb="FF000000")
        font.color = color
        new_part.font = font
        new_part.text = _normalize_text(str(text_block.text))
        return new_part

    if isinstance(value, CellRichText):
        normalized_parts: list[Any] = []
        pending_whitespace = ""

        def _append_part(part_value: Any) -> None:
            nonlocal pending_whitespace
            if isinstance(part_value, TextBlock):
                text = _normalize_text(str(part_value.text))
                if not text:
                    return
                if not text.strip():
                    pending_whitespace += text
                    return
                block = _normalize_font(part_value)
                if pending_whitespace:
                    block.text = pending_whitespace + str(block.text)
                    pending_whitespace = ""
                normalized_parts.append(block)
                return

            text = _normalize_text(str(part_value))
            if not text:
                return
            if not text.strip():
                pending_whitespace += text
                return
            if pending_whitespace:
                text = pending_whitespace + text
                pending_whitespace = ""
            normalized_parts.append(text)

        for part in value:
            if isinstance(part, TextBlock):
                _append_part(part)
            else:
                _append_part(part)

        if pending_whitespace:
            if normalized_parts:
                last = normalized_parts[-1]
                if isinstance(last, TextBlock):
                    last.text = str(last.text) + pending_whitespace
                else:
                    normalized_parts[-1] = str(last) + pending_whitespace
            else:
                normalized_parts.append(pending_whitespace)

        cloned = CellRichText()
        for part in normalized_parts:
            cloned.append(part)
        return cloned
    if isinstance(value, str):
        return _normalize_text(value)
    return value


def _header_row(ws: Worksheet, max_rows: int = 30) -> int:
    for r in range(1, min(max_rows, ws.max_row) + 1):
        row_vals = [_norm_text(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)]
        has_name = any("姓名" in v for v in row_vals)
        has_student_id = any("学号" in v for v in row_vals)
        if has_name and has_student_id:
            return r
    raise ValueError(f"未找到表头行（{ws.title}）")


def _combined_headers(ws: Worksheet, header_row: int) -> list[str]:
    start = max(1, header_row - 2)
    headers: list[str] = []
    for c in range(1, ws.max_column + 1):
        parts: list[str] = []
        for r in range(start, header_row + 1):
            value = _norm_text(ws.cell(r, c).value)
            if value and value not in parts:
                parts.append(value)
        headers.append(" | ".join(parts))
    return headers


def _find_col(headers: list[str], include_tokens: list[str]) -> int | None:
    lowered_tokens = [token.lower() for token in include_tokens]
    for idx, h in enumerate(headers, start=1):
        lowered_header = h.lower()
        if all(token in lowered_header for token in lowered_tokens):
            return idx
    return None


def _find_col_any(headers: list[str], include_tokens_list: list[list[str]]) -> int | None:
    for include_tokens in include_tokens_list:
        col = _find_col(headers, include_tokens)
        if col is not None:
            return col
    return None


def _to_int(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    text = _norm_text(value)
    if re.fullmatch(r"\d+", text):
        return int(text)
    if re.fullmatch(r"\d+\.0+", text):
        return int(float(text))
    return None


def _to_float(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    text = _norm_text(value).replace(",", "")
    if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return float(text)
    return None


def _normalize_sort_by(sort_by: str) -> str:
    normalized = _norm_text(sort_by)
    if not normalized:
        return "keep"
    if normalized in SORT_ALIASES:
        return SORT_ALIASES[normalized]
    lowered = normalized.lower()
    if lowered in SORT_ALIASES:
        return SORT_ALIASES[lowered]
    return normalized


def _char_pinyin_initial(ch: str) -> str:
    if not ch:
        return ""
    if ch.isascii():
        if ch.isalpha():
            return ch.upper()
        return ch
    try:
        encoded = ch.encode("gbk")
    except UnicodeEncodeError:
        return ch
    if len(encoded) != 2:
        return ch
    code = encoded[0] * 256 + encoded[1] - 65536
    for start, end, initial in PINYIN_INITIAL_RANGES:
        if start <= code <= end:
            return initial
    return ch


def _name_pinyin_initials(text: str) -> str:
    initials: list[str] = []
    for ch in text:
        if ch.isspace():
            continue
        initials.append(_char_pinyin_initial(ch))
    return "".join(initials)


def _text_sort_key(value: Any) -> tuple[int, str]:
    text = _norm_text(value)
    if not text:
        return (1, "")
    return (0, text)


def _student_id_sort_key(value: Any) -> tuple[int, int, int, str]:
    text = _norm_text(value)
    if not text:
        return (1, 1, 0, "")
    numeric = _to_int(text)
    if numeric is not None:
        return (0, 0, numeric, text)
    return (0, 1, 0, text)


def _score_sort_key(value: Any) -> tuple[int, float, str]:
    number = _to_float(value)
    text = _norm_text(value)
    if number is not None:
        return (0, number, text)
    if text:
        return (1, float("inf"), text)
    return (2, float("inf"), "")


def _name_sort_key(value: Any) -> tuple[int, str, str]:
    text = _norm_text(value)
    if not text:
        return (1, "", "")
    return (0, _name_pinyin_initials(text), text)


def _sort_col(headers: list[str], sort_by: str) -> int | None:
    if sort_by == "name_pinyin":
        return _find_col_any(headers, [["姓名"]])
    if sort_by == "student_id":
        return _find_col_any(headers, [["学号"]])
    if sort_by == "class_name":
        return _find_col_any(headers, [["行政班级"], ["班级"]])
    if sort_by == "major":
        return _find_col_any(headers, [["专业"]])
    if sort_by == "b_total":
        return _find_col_any(headers, [["B项总分"], ["B总分"]])
    if sort_by == "c_total":
        return _find_col_any(headers, [["C项总分"], ["C总分"]])
    return None


def _sort_rows(rows: list[RowRecord], headers: list[str], sort_by: str) -> None:
    sort_key = _normalize_sort_by(sort_by)
    if sort_key == "keep":
        return
    if sort_key not in SORT_OPTIONS:
        allow = " / ".join(SORT_OPTIONS.keys())
        raise ValueError(f"不支持的排序方式: {sort_by}。可选值: {allow}")

    col = _sort_col(headers, sort_key)
    if col is None:
        raise ValueError(f"表头中未找到“{SORT_OPTIONS[sort_key]}”对应列，无法排序。")
    col_index = col - 1

    if sort_key == "name_pinyin":
        rows.sort(key=lambda row: _name_sort_key(row.values[col_index]))
        return
    if sort_key == "student_id":
        rows.sort(key=lambda row: _student_id_sort_key(row.values[col_index]))
        return
    if sort_key in {"class_name", "major"}:
        rows.sort(key=lambda row: _text_sort_key(row.values[col_index]))
        return
    if sort_key in {"b_total", "c_total"}:
        rows.sort(key=lambda row: _score_sort_key(row.values[col_index]))
        return


def sort_student_records(records: list[StudentFillRecord], sort_by: str) -> list[StudentFillRecord]:
    """Return records ordered with the same rules used by the Table 2 merger."""
    sort_key = _normalize_sort_by(sort_by)
    if sort_key not in SORT_OPTIONS:
        allow = " / ".join(SORT_OPTIONS.keys())
        raise ValueError(f"不支持的排序方式: {sort_by}。可选值: {allow}")

    ordered = list(records)
    if sort_key == "keep":
        return ordered
    if sort_key == "name_pinyin":
        ordered.sort(key=lambda record: _name_sort_key(record.name))
    elif sort_key == "student_id":
        ordered.sort(key=lambda record: _student_id_sort_key(record.student_id))
    elif sort_key in {"class_name", "major"}:
        ordered.sort(key=lambda record: _text_sort_key(getattr(record, sort_key)))
    elif sort_key in {"b_total", "c_total"}:
        ordered.sort(key=lambda record: _score_sort_key(getattr(record, sort_key)))
    return ordered


def _is_valid_row(ws: Worksheet, row: int, serial_col: int, name_col: int, student_id_col: int) -> bool:
    serial_val = ws.cell(row, serial_col).value
    if _to_int(serial_val) is None:
        return False
    name = _norm_text(ws.cell(row, name_col).value)
    student_id = _norm_text(ws.cell(row, student_id_col).value)
    return bool(name or student_id)


def _copy_row_style(
    src_ws: Worksheet,
    src_row: int,
    dst_ws: Worksheet,
    dst_row: int,
    max_col: int,
) -> None:
    for c in range(1, max_col + 1):
        src = src_ws.cell(src_row, c)
        dst = dst_ws.cell(dst_row, c)
        if src.has_style:
            dst._style = copy(src._style)
        if src.number_format:
            dst.number_format = src.number_format
        if src.alignment:
            dst.alignment = copy(src.alignment)
        if src.font:
            dst.font = copy(src.font)
        if src.fill:
            dst.fill = copy(src.fill)
        if src.border:
            dst.border = copy(src.border)
        if src.protection:
            dst.protection = copy(src.protection)
    dst_ws.row_dimensions[dst_row].height = src_ws.row_dimensions[src_row].height


def _ensure_row(ws: Worksheet, row: int, style_row: int, max_col: int) -> None:
    while ws.max_row < row:
        before = ws.max_row
        # Appending guarantees max_row grows; insert_rows(max_row + 1) may not.
        ws.append([None] * max_col)
        new_row = ws.max_row
        if new_row <= before:
            raise RuntimeError("Failed to expand worksheet rows while merging table2 files")
        _copy_row_style(ws, style_row, ws, new_row, max_col)


def _clear_data_rows(ws: Worksheet, start_row: int) -> None:
    for r in range(start_row, ws.max_row + 1):
        for c in range(1, ws.max_column + 1):
            ws.cell(r, c).value = None


def _cleanup_saved_workbook(output_path: Path) -> None:
    with zipfile.ZipFile(output_path, "r") as zin:
        members = {info.filename: zin.read(info.filename) for info in zin.infolist()}

    workbook_name = "xl/workbook.xml"
    workbook_xml = members.get(workbook_name)
    if workbook_xml is not None:
        text = workbook_xml.decode("utf-8")
        text = text.replace("<definedNames/>", "")
        members[workbook_name] = text.encode("utf-8")

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in members.items():
            zout.writestr(name, data)


def merge_table2_files(
    input_files: list[str | Path],
    output_file: str | Path,
    sheet_name: str = "Sheet1",
    sort_by: str = "keep",
) -> tuple[Path, int]:
    if not input_files:
        raise ValueError("请至少提供一个表2文件。")

    file_paths = [Path(p) for p in input_files]
    for p in file_paths:
        if not p.exists():
            raise FileNotFoundError(f"文件不存在: {p}")

    base_wb = load_workbook(file_paths[0], rich_text=True, keep_links=False)
    if sheet_name not in base_wb.sheetnames:
        raise ValueError(f"基准文件缺少sheet: {sheet_name}")
    base_ws = base_wb[sheet_name]
    base_header_row = _header_row(base_ws)
    base_headers = _combined_headers(base_ws, base_header_row)
    base_serial_col = _find_col(base_headers, ["序号"]) or 1
    # Replace the template sample row so merged workbooks also start with
    # actual data immediately below the header.
    base_data_start = base_header_row + 1
    style_row = base_data_start

    merged_rows: list[RowRecord] = []
    for file_path in file_paths:
        wb = load_workbook(file_path, data_only=False, rich_text=True, keep_links=False)
        if sheet_name not in wb.sheetnames:
            continue
        ws = wb[sheet_name]
        header_row = _header_row(ws)
        headers = _combined_headers(ws, header_row)
        serial_col = _find_col(headers, ["序号"]) or 1
        name_col = _find_col(headers, ["姓名"]) or 3
        student_id_col = _find_col(headers, ["学号"]) or 4

        for r in range(header_row + 1, ws.max_row + 1):
            if not _is_valid_row(ws, r, serial_col, name_col, student_id_col):
                continue
            row_values = [_clone_cell_value(ws.cell(r, c).value) for c in range(1, base_ws.max_column + 1)]
            merged_rows.append(RowRecord(row_values, ws, r))

    _sort_rows(merged_rows, base_headers, sort_by)

    _clear_data_rows(base_ws, base_data_start)
    c_total_col = _find_col(base_headers, ["C项总分"])
    c_part_cols = [
        _find_col(base_headers, [f"C{index}总分"])
        for index in range(1, 5)
    ]
    for idx, record in enumerate(merged_rows, start=1):
        target_row = base_data_start + idx - 1
        _ensure_row(base_ws, target_row, style_row, base_ws.max_column)
        for c, v in enumerate(record.values, start=1):
            base_ws.cell(target_row, c).value = v
        _copy_row_style(record.worksheet, record.row, base_ws, target_row, base_ws.max_column)
        base_ws.cell(target_row, base_serial_col).value = idx
    if c_total_col is not None and all(col is not None for col in c_part_cols):
        for target_row in range(base_data_start, base_ws.max_row + 1):
            c_total_parts = [base_ws.cell(target_row, col).coordinate for col in c_part_cols if col is not None]
            base_ws.cell(target_row, c_total_col).value = f"=SUM({','.join(c_total_parts)})"

    output_path = Path(output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if hasattr(base_wb, "_external_links"):
        base_wb._external_links = []
    base_wb.calculation.calcMode = "auto"
    base_wb.calculation.fullCalcOnLoad = True
    base_wb.calculation.forceFullCalc = True
    base_wb.defined_names.clear()
    reset_workbook_view(base_wb, sheet_name, base_data_start)
    base_wb.save(output_path)
    _cleanup_saved_workbook(output_path)
    return output_path, len(merged_rows)
