from __future__ import annotations

import re
from copy import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from zongce_audit.normalization import comparable_text, normalize_text

from .models import StudentFillRecord
from .workbook_view import reset_workbook_view
from .workbook_protection import protect_table2_workbook


@dataclass
class ClassMeta:
    advisor: str = ""
    major: str = ""


def remove_broken_defined_names(workbook: Workbook) -> list[str]:
    """Remove names that Excel cannot resolve in the saved workbook package."""
    removed: list[str] = []
    has_external_links = bool(getattr(workbook, "_external_links", None))
    for name, defined_name in list(workbook.defined_names.items()):
        expression = str(defined_name.attr_text or "")
        missing_external_target = (
            not has_external_links
            and re.search(r"\[\d+\][^!]*!", expression) is not None
        )
        if "#REF!" in expression or missing_external_target:
            del workbook.defined_names[name]
            removed.append(name)
    return removed


def find_default_template(raw_dir: str | Path = "raw") -> Path | None:
    directory = Path(raw_dir)
    if not directory.is_dir():
        return None
    candidates = sorted(directory.glob("*.xlsx"))
    for candidate in candidates:
        if "表2" in candidate.name and "张三" in candidate.name:
            return candidate
    return next((candidate for candidate in candidates if "表2" in candidate.name), None)


def _detect_header_row(ws: Worksheet, max_row: int = 30) -> int:
    row_limit = min(max_row, ws.max_row)
    for r in range(1, row_limit + 1):
        values = [comparable_text(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)]
        has_name = any("姓名" in v for v in values if v)
        has_id = any("学号" in v for v in values if v)
        if has_name and has_id:
            return r
    raise ValueError(f"Cannot detect header row for sheet {ws.title}")


def _combined_headers(ws: Worksheet, header_row: int) -> list[str]:
    start_row = max(1, header_row - 2)
    headers: list[str] = []
    for c in range(1, ws.max_column + 1):
        parts: list[str] = []
        for r in range(start_row, header_row + 1):
            text = normalize_text(ws.cell(r, c).value)
            if text and text not in parts:
                parts.append(text)
        headers.append(" | ".join(parts))
    return headers


def _find_col(
    headers: list[str],
    *,
    includes: list[str],
    excludes: list[str] | None = None,
    used: set[int] | None = None,
) -> int | None:
    include_norm = [comparable_text(x) for x in includes]
    exclude_norm = [comparable_text(x) for x in (excludes or [])]
    if used is None:
        used = set()
    for idx, header in enumerate(headers, start=1):
        if idx in used:
            continue
        header_norm = comparable_text(header)
        if not all(token in header_norm for token in include_norm):
            continue
        if any(token in header_norm for token in exclude_norm):
            continue
        used.add(idx)
        return idx
    return None


def _copy_row_style(ws: Worksheet, src_row: int, dst_row: int, max_col: int) -> None:
    for c in range(1, max_col + 1):
        src = ws.cell(src_row, c)
        dst = ws.cell(dst_row, c)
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
    ws.row_dimensions[dst_row].height = ws.row_dimensions[src_row].height


def _ensure_row_exists(ws: Worksheet, row: int, style_row: int, max_col: int) -> None:
    while ws.max_row < row:
        ws.insert_rows(ws.max_row + 1)
        new_row = ws.max_row
        _copy_row_style(ws, style_row, new_row, max_col)


def _clear_data_block(ws: Worksheet, start_row: int, start_col: int, end_col: int) -> None:
    for r in range(start_row, ws.max_row + 1):
        for c in range(start_col, end_col + 1):
            ws.cell(r, c).value = None


def _extract_class_meta(ws3: Worksheet) -> tuple[dict[str, ClassMeta], int | None, int | None, int | None]:
    header_row = None
    for r in range(1, min(ws3.max_row, 10) + 1):
        vals = [comparable_text(ws3.cell(r, c).value) for c in range(1, ws3.max_column + 1)]
        if any("辅导员" in v for v in vals if v) and any("统计学期" in v for v in vals if v):
            header_row = r
            break
    if header_row is None:
        return {}, None, None, None
    headers = _combined_headers(ws3, header_row)
    used: set[int] = set()
    class_col = _find_col(headers, includes=["睿信"], used=used)
    advisor_col = _find_col(headers, includes=["辅导员"], used=used)
    major_col = _find_col(headers, includes=["专业"], used=used)
    term_col = _find_col(headers, includes=["统计学期"], used=used)

    if class_col is None:
        return {}, None, None, None

    mapping: dict[str, ClassMeta] = {}
    for r in range(header_row + 1, ws3.max_row + 1):
        class_name = normalize_text(ws3.cell(r, class_col).value)
        if not class_name:
            continue
        advisor = normalize_text(ws3.cell(r, advisor_col).value) if advisor_col else ""
        major = normalize_text(ws3.cell(r, major_col).value) if major_col else ""
        mapping[class_name] = ClassMeta(advisor=advisor, major=major)
    return mapping, header_row, class_col, term_col


def _apply_term_to_sheet3(ws3: Worksheet, header_row: int, class_col: int, term_col: int, term: str) -> None:
    if not term:
        return
    for r in range(header_row + 1, ws3.max_row + 1):
        class_name = normalize_text(ws3.cell(r, class_col).value)
        if not class_name:
            continue
        ws3.cell(r, term_col).value = term


def _as_excel_num(value: Any) -> int | float:
    try:
        if value is None:
            return 0
        n = float(value)
        if abs(n - round(n)) < 1e-6:
            return int(round(n))
        return n
    except (TypeError, ValueError):
        return 0


def _as_excel_text(value: Any) -> str | None:
    """Excel rejects styled cells serialized as an empty inline string."""
    if value is None:
        return None
    text = str(value)
    return text if text else None


def fill_template_with_records(
    *,
    template_path: str | Path,
    output_path: str | Path,
    records: list[StudentFillRecord],
    sheet1_name: str = "Sheet1",
    sheet3_name: str = "Sheet3",
    preserve_record_order: bool = False,
) -> Path:
    if not records:
        raise ValueError("No valid records parsed from table1 files.")

    template = Path(template_path)
    if not template.exists():
        raise FileNotFoundError(f"Template not found: {template}")

    wb = load_workbook(template)
    if sheet1_name not in wb.sheetnames:
        raise ValueError(f"Sheet not found in template: {sheet1_name}")
    ws = wb[sheet1_name]

    header_row = _detect_header_row(ws, max_row=30)
    headers = _combined_headers(ws, header_row)
    used: set[int] = set()
    col = {
        "serial": _find_col(headers, includes=["序号"], used=used),
        "term": _find_col(headers, includes=["统计学期"], used=used),
        "name": _find_col(headers, includes=["姓名"], used=used),
        "student_id": _find_col(headers, includes=["学号"], used=used),
        "grade": _find_col(headers, includes=["书院年级"], used=used),
        "class_name": _find_col(headers, includes=["行政班级"], used=used),
        "advisor": _find_col(headers, includes=["辅导员"], used=used),
        "major": _find_col(headers, includes=["专业"], excludes=["专业大类"], used=used),
        "b1_detail": _find_col(headers, includes=["比赛详情", "活动名称"], used=used),
        "b1_total": _find_col(headers, includes=["b1总分"], used=used),
        "b2_detail": _find_col(headers, includes=["比赛详情", "赛事名称"], used=used),
        "b2_total": _find_col(headers, includes=["b2总分"], used=used),
        "b_total": _find_col(headers, includes=["b项总分"], used=used),
        "c1_detail": _find_col(headers, includes=["社会工作详情"], used=used),
        "c1_total": _find_col(headers, includes=["c1总分"], used=used),
        "c2_detail": _find_col(headers, includes=["社会实践详情"], used=used),
        "c2_total": _find_col(headers, includes=["c2总分"], used=used),
        "c3_detail": _find_col(headers, includes=["文体活动详情"], used=used),
        "c3_total": _find_col(headers, includes=["c3总分"], used=used),
        "c4_detail": _find_col(headers, includes=["志愿服务详情"], used=used),
        "c4_total": _find_col(headers, includes=["c4总分"], used=used),
        "c_total": _find_col(headers, includes=["c项总分"], used=used),
    }
    missing_cols = [k for k, v in col.items() if v is None]
    if missing_cols:
        raise ValueError(f"Template column mapping failed: {', '.join(missing_cols)}")

    class_meta: dict[str, ClassMeta] = {}
    sheet3_meta: tuple[int | None, int | None, int | None] = (None, None, None)
    if sheet3_name in wb.sheetnames:
        ws3 = wb[sheet3_name]
        class_meta, sheet3_header_row, sheet3_class_col, sheet3_term_col = _extract_class_meta(ws3)
        sheet3_meta = (sheet3_header_row, sheet3_class_col, sheet3_term_col)

    # Replace the template demo row directly so generated workbooks contain
    # only real records below the header.
    data_start_row = header_row + 1
    style_row = data_start_row
    _clear_data_block(ws, data_start_row, 1, ws.max_column)

    sorted_records = list(records) if preserve_record_order else sorted(records, key=lambda x: x.sort_key())
    for idx, rec in enumerate(sorted_records, start=1):
        target_row = data_start_row + idx - 1
        _ensure_row_exists(ws, target_row, style_row, ws.max_column)

        meta = class_meta.get(rec.class_name, ClassMeta())
        advisor = rec.advisor or meta.advisor
        major = rec.major or meta.major

        ws.cell(target_row, col["serial"]).value = idx
        ws.cell(target_row, col["term"]).value = _as_excel_text(rec.term)
        ws.cell(target_row, col["name"]).value = _as_excel_text(rec.name)
        ws.cell(target_row, col["student_id"]).value = _as_excel_text(rec.student_id)
        ws.cell(target_row, col["grade"]).value = _as_excel_text(rec.grade)
        ws.cell(target_row, col["class_name"]).value = _as_excel_text(rec.class_name)
        ws.cell(target_row, col["advisor"]).value = _as_excel_text(advisor)
        ws.cell(target_row, col["major"]).value = _as_excel_text(major)

        ws.cell(target_row, col["b1_detail"]).value = _as_excel_text(rec.b1_detail)
        ws.cell(target_row, col["b1_total"]).value = _as_excel_num(rec.b1_total)
        ws.cell(target_row, col["b2_detail"]).value = _as_excel_text(rec.b2_detail)
        ws.cell(target_row, col["b2_total"]).value = _as_excel_num(rec.b2_total)
        ws.cell(target_row, col["b_total"]).value = _as_excel_num(rec.b_total)

        ws.cell(target_row, col["c1_detail"]).value = _as_excel_text(rec.c1_detail)
        ws.cell(target_row, col["c1_total"]).value = _as_excel_num(rec.c1_total)
        ws.cell(target_row, col["c2_detail"]).value = _as_excel_text(rec.c2_detail)
        ws.cell(target_row, col["c2_total"]).value = _as_excel_num(rec.c2_total)
        ws.cell(target_row, col["c3_detail"]).value = _as_excel_text(rec.c3_detail)
        ws.cell(target_row, col["c3_total"]).value = _as_excel_num(rec.c3_total)
        ws.cell(target_row, col["c4_detail"]).value = _as_excel_text(rec.c4_detail)
        ws.cell(target_row, col["c4_total"]).value = _as_excel_num(rec.c4_total)
    for target_row in range(data_start_row, ws.max_row + 1):
        c_total_parts = [
            ws.cell(target_row, col[key]).coordinate
            for key in ("c1_total", "c2_total", "c3_total", "c4_total")
        ]
        ws.cell(target_row, col["c_total"]).value = f"=SUM({','.join(c_total_parts)})"

    if sheet3_name in wb.sheetnames:
        ws3 = wb[sheet3_name]
        header, class_col, term_col = sheet3_meta
        if header and class_col and term_col:
            term = next((r.term for r in sorted_records if r.term), "")
            _apply_term_to_sheet3(ws3, header, class_col, term_col, term)

    wb.calculation.calcMode = "auto"
    wb.calculation.fullCalcOnLoad = True
    wb.calculation.forceFullCalc = True
    remove_broken_defined_names(wb)
    protect_table2_workbook(wb, ws, data_start_row=data_start_row, columns=col)
    reset_workbook_view(wb, sheet1_name, data_start_row)

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output)
    return output
