#!/usr/bin/env python
"""根据睿信书院综测表1生成表2。"""

from __future__ import annotations

import argparse
import re
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet


MARKERS = {
    "b1": "实践创新参与分B1",
    "b2": "创新成果分B2",
    "academic": "学术成果名称",
    "c1": "社会工作表现分数C1",
    "c2": "社会实践分数C2",
    "c3": "文体活动分数C3",
    "c4": "志愿服务分数C4",
}


@dataclass
class StudentFillRecord:
    source: str
    term: str = ""
    name: str = ""
    student_id: str = ""
    grade: str = ""
    class_name: str = ""
    advisor: str = ""
    major: str = ""
    b1_detail: str = ""
    b2_detail: str = ""
    c1_detail: str = ""
    c2_detail: str = ""
    c3_detail: str = ""
    c4_detail: str = ""
    b1_total: float = 0.0
    b2_total: float = 0.0
    b_total: float = 0.0
    c1_total: float = 0.0
    c2_total: float = 0.0
    c3_total: float = 0.0
    c4_total: float = 0.0
    c_total: float = 0.0

    def sort_key(self) -> tuple[str, str, str]:
        return (self.class_name, self.student_id, self.name)


@dataclass
class ClassMeta:
    advisor: str = ""
    major: str = ""


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and pd.isna(value):
        return ""
    return str(value).replace("\r\n", "\n").replace("\r", "\n").strip()


def comparable_text(value: Any) -> str:
    return re.sub(r"\s+", "", normalize_text(value).lower().replace("（", "(").replace("）", ")"))


def normalize_student_id(value: Any) -> str:
    text = normalize_text(value)
    if re.fullmatch(r"\d+\.0+", text):
        return text.split(".", maxsplit=1)[0]
    return text


def to_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = normalize_text(value).replace(",", "")
    if text == "":
        return None
    try:
        return float(text)
    except ValueError:
        return None


def iter_excel_files(path: Path) -> list[Path]:
    """递归收集表1文件，明确跳过 Excel 临时锁文件。"""

    if path.is_file():
        return [] if path.name.startswith("~$") else [path]
    if not path.exists():
        raise FileNotFoundError(f"Path not found: {path}")
    files: list[Path] = []
    for suffix in ("*.xlsx", "*.xlsm", "*.xls"):
        files.extend(path.rglob(suffix))
    return sorted(p for p in set(files) if not p.name.startswith("~$"))


def find_row_with_keyword(df: pd.DataFrame, keyword: str) -> int | None:
    target = comparable_text(keyword)
    for row_idx in range(df.shape[0]):
        row_text = comparable_text(" ".join(normalize_text(v) for v in df.iloc[row_idx].tolist()))
        if target and target in row_text:
            return row_idx
    return None


def find_last_row_with_keyword(df: pd.DataFrame, keyword: str) -> int | None:
    target = comparable_text(keyword)
    for row_idx in range(df.shape[0] - 1, -1, -1):
        row_text = comparable_text(" ".join(normalize_text(v) for v in df.iloc[row_idx].tolist()))
        if target and target in row_text:
            return row_idx
    return None


def find_value_by_label(df: pd.DataFrame, label: str, max_rows: int = 25, max_cols: int = 20) -> str:
    label_norm = comparable_text(label)
    best: tuple[int, int, int] | None = None
    for r in range(min(df.shape[0], max_rows)):
        for c in range(min(df.shape[1], max_cols)):
            cell_norm = comparable_text(df.iat[r, c])
            if not cell_norm:
                continue
            score = 2 if cell_norm == label_norm else 1 if label_norm in cell_norm else 0
            if score and (best is None or score > best[0] or (score == best[0] and r < best[1])):
                best = (score, r, c)
    if best is None:
        return ""

    _, row_idx, col_idx = best
    for step in range(1, 7):
        col = col_idx + step
        if col >= df.shape[1]:
            break
        value = normalize_text(df.iat[row_idx, col])
        if value and comparable_text(value) != label_norm:
            return value
    for step in range(1, 4):
        row = row_idx + step
        if row >= df.shape[0]:
            break
        value = normalize_text(df.iat[row, col_idx])
        if value:
            return value
    return ""


def extract_total_from_col(df: pd.DataFrame, start: int, end: int, col: int) -> float:
    values: list[float] = []
    for row in range(max(0, start), min(end + 1, df.shape[0])):
        if col >= df.shape[1]:
            continue
        value = to_number(df.iat[row, col])
        if value is not None:
            values.append(value)
    return float(max(values)) if values else 0.0


def format_date(value: Any) -> str:
    if hasattr(value, "year") and hasattr(value, "month"):
        year = getattr(value, "year")
        month = getattr(value, "month")
        if isinstance(year, int) and isinstance(month, int):
            return f"{year}年{month}月"
    text = normalize_text(value)
    if not text:
        return ""
    match = re.search(r"(\d{4})年(\d{1,2})月", text)
    if match:
        return f"{int(match.group(1))}年{int(match.group(2))}月"
    parsed = pd.to_datetime(text, errors="coerce")
    if not pd.isna(parsed):
        return f"{parsed.year}年{parsed.month}月"
    return text


def fmt_num(value: Any) -> str:
    number = to_number(value)
    if number is None:
        return "0"
    if abs(number - round(number)) < 1e-6:
        return str(int(round(number)))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def simple_label(value: Any) -> str:
    text = normalize_text(value)
    return text.split("/", maxsplit=1)[0].strip() if "/" in text else text


def safe_text(value: Any, default: str = "未填") -> str:
    text = normalize_text(value)
    return text if text else default


def is_placeholder(name: str, *others: Any) -> bool:
    def blankish(value: Any) -> bool:
        return normalize_text(value) in {"", "0", "0.0"}

    return blankish(name) or (re.fullmatch(r"\d+", name) is not None and all(blankish(v) for v in others))


def join_lines(lines: list[str]) -> str:
    return "\n\n".join(lines)


def parse_b1(df: pd.DataFrame, start: int, end: int) -> str:
    lines: list[str] = []
    for r in range(start, end + 1):
        name = normalize_text(df.iat[r, 2]) if 2 < df.shape[1] else ""
        date = format_date(df.iat[r, 4]) if 4 < df.shape[1] else ""
        contest_type = normalize_text(df.iat[r, 6]) if 6 < df.shape[1] else ""
        completion = normalize_text(df.iat[r, 8]) if 8 < df.shape[1] else ""
        score = df.iat[r, 10] if 10 < df.shape[1] else None
        proof = normalize_text(df.iat[r, 11]) if 11 < df.shape[1] else ""
        if is_placeholder(name, date, contest_type, completion, fmt_num(score), proof):
            continue
        lines.append(
            f"{len(lines) + 1}、{safe_text(name)}，{safe_text(date)}，{safe_text(contest_type)}，"
            f"{safe_text(completion)}，{safe_text(proof)}，{fmt_num(score)}分"
        )
    return join_lines(lines)


def parse_b2(df: pd.DataFrame, start: int, end: int) -> str:
    lines: list[str] = []
    for r in range(start, end + 1):
        name = normalize_text(df.iat[r, 2]) if 2 < df.shape[1] else ""
        date = format_date(df.iat[r, 3]) if 3 < df.shape[1] else ""
        level = normalize_text(df.iat[r, 4]) if 4 < df.shape[1] else ""
        rank = simple_label(df.iat[r, 6]) if 6 < df.shape[1] else ""
        author = simple_label(df.iat[r, 9]) if 9 < df.shape[1] else ""
        proof = normalize_text(df.iat[r, 11]) if 11 < df.shape[1] else ""
        score = df.iat[r, 12] if 12 < df.shape[1] else None
        if is_placeholder(name, date, level, rank, author, proof, fmt_num(score)):
            continue
        lines.append(
            f"{len(lines) + 1}、{safe_text(name)}，{safe_text(date)}，{safe_text(level)}，"
            f"{safe_text(rank)}，{safe_text(author)}，{safe_text(proof)}，{fmt_num(score)}分"
        )
    return join_lines(lines)


def parse_c1(df: pd.DataFrame, start: int, end: int) -> str:
    lines: list[str] = []
    for r in range(start, end + 1):
        org = normalize_text(df.iat[r, 2]) if 2 < df.shape[1] else ""
        start_time = format_date(df.iat[r, 4]) if 4 < df.shape[1] else ""
        position = normalize_text(df.iat[r, 5]) if 5 < df.shape[1] else ""
        role = normalize_text(df.iat[r, 8]) if 8 < df.shape[1] else ""
        score = df.iat[r, 9] if 9 < df.shape[1] else None
        proof = normalize_text(df.iat[r, 11]) if 11 < df.shape[1] else ""
        if is_placeholder(org, start_time, position, role, proof, fmt_num(score)):
            continue
        lines.append(
            f"{len(lines) + 1}、{safe_text(org)}，{safe_text(position)}，{safe_text(role)}，"
            f"{safe_text(start_time)}，{safe_text(proof)}，{fmt_num(score)}分"
        )
    return join_lines(lines)


def c2_role(raw_role: str) -> str:
    text = normalize_text(raw_role)
    if "团长" in text:
        return "团长"
    if "队员" in text:
        return "队员"
    return text or "未填"


def parse_c2(df: pd.DataFrame, start: int, end: int) -> str:
    lines: list[str] = []
    for r in range(start, end + 1):
        name = normalize_text(df.iat[r, 2]) if 2 < df.shape[1] else ""
        date = format_date(df.iat[r, 4]) if 4 < df.shape[1] else ""
        role = c2_role(normalize_text(df.iat[r, 5]) if 5 < df.shape[1] else "")
        award = simple_label(df.iat[r, 7]) if 7 < df.shape[1] else ""
        proof = normalize_text(df.iat[r, 11]) if 11 < df.shape[1] else ""
        score = df.iat[r, 12] if 12 < df.shape[1] else None
        if is_placeholder(name, date, role, award, proof, fmt_num(score)):
            continue
        lines.append(
            f"{len(lines) + 1}、{safe_text(name)}，{safe_text(date)}，{safe_text(role)}，"
            f"{safe_text(award)}，{safe_text(proof)}，{fmt_num(score)}分"
        )
    return join_lines(lines)


def parse_c3(df: pd.DataFrame, start: int, end: int) -> str:
    lines: list[str] = []
    for r in range(start, end + 1):
        name = normalize_text(df.iat[r, 2]) if 2 < df.shape[1] else ""
        date = format_date(df.iat[r, 4]) if 4 < df.shape[1] else ""
        team = simple_label(df.iat[r, 6]) if 6 < df.shape[1] else ""
        award = simple_label(df.iat[r, 7]) if 7 < df.shape[1] else ""
        proof = normalize_text(df.iat[r, 11]) if 11 < df.shape[1] else ""
        participation = df.iat[r, 5] if 5 < df.shape[1] else None
        award_score = df.iat[r, 10] if 10 < df.shape[1] else None
        total = df.iat[r, 12] if 12 < df.shape[1] else None
        if is_placeholder(name, date, team, award, proof, fmt_num(total)):
            continue
        lines.append(
            f"{len(lines) + 1}、{safe_text(name)}，{safe_text(date)}，{safe_text(team)}，{safe_text(award)}，"
            f"{safe_text(proof)}，参与分{fmt_num(participation)}分，获奖分{fmt_num(award_score)}，单项总分{fmt_num(total)}分"
        )
    return join_lines(lines)


def parse_c4(df: pd.DataFrame, start: int, end: int) -> str:
    lines: list[str] = []
    for r in range(start, end + 1):
        name = normalize_text(df.iat[r, 2]) if 2 < df.shape[1] else ""
        date = format_date(df.iat[r, 5]) if 5 < df.shape[1] else ""
        hours = df.iat[r, 7] if 7 < df.shape[1] else None
        score = df.iat[r, 9] if 9 < df.shape[1] else None
        proof = normalize_text(df.iat[r, 11]) if 11 < df.shape[1] else ""
        if is_placeholder(name, date, fmt_num(hours), fmt_num(score), proof):
            continue
        lines.append(
            f"{len(lines) + 1}、{safe_text(name)}，{safe_text(date)}，{fmt_num(hours)}小时，"
            f"{safe_text(proof)}，{fmt_num(score)}分"
        )
    return join_lines(lines)


def parse_one_table1(path: Path, sheet_name: str) -> StudentFillRecord:
    df = pd.read_excel(path, sheet_name=sheet_name, header=None)
    marker_rows: dict[str, int] = {}
    for key, keyword in MARKERS.items():
        row = find_row_with_keyword(df, keyword)
        if row is not None:
            marker_rows[key] = row

    required = ["b1", "b2", "c1", "c2", "c3", "c4"]
    missing = [key for key in required if key not in marker_rows]
    if missing:
        raise ValueError(f"Missing required markers: {', '.join(missing)}")

    summary_row = find_last_row_with_keyword(df, "综合测评S") or find_last_row_with_keyword(df, "个人签名") or df.shape[0] - 1
    b1_start, b1_end = marker_rows["b1"] + 1, marker_rows["b2"] - 1
    b2_start, b2_end = marker_rows["b2"] + 1, marker_rows.get("academic", marker_rows["c1"]) - 1
    c1_start, c1_end = marker_rows["c1"] + 1, marker_rows["c2"] - 1
    c2_start, c2_end = marker_rows["c2"] + 1, marker_rows["c3"] - 1
    c3_start, c3_end = marker_rows["c3"] + 1, marker_rows["c4"] - 1
    c4_start, c4_end = marker_rows["c4"] + 1, summary_row - 1

    record = StudentFillRecord(
        source=str(path),
        term=find_value_by_label(df, "统计学期"),
        name=find_value_by_label(df, "姓名"),
        student_id=normalize_student_id(find_value_by_label(df, "学号")),
        grade=find_value_by_label(df, "年级"),
        class_name=find_value_by_label(df, "班级"),
        major=find_value_by_label(df, "专业"),
        b1_detail=parse_b1(df, b1_start, b1_end),
        b2_detail=parse_b2(df, b2_start, b2_end),
        c1_detail=parse_c1(df, c1_start, c1_end),
        c2_detail=parse_c2(df, c2_start, c2_end),
        c3_detail=parse_c3(df, c3_start, c3_end),
        c4_detail=parse_c4(df, c4_start, c4_end),
        b1_total=extract_total_from_col(df, b1_start, b1_end, 12),
        b2_total=extract_total_from_col(df, b2_start, b2_end, 13),
        c1_total=extract_total_from_col(df, c1_start, c1_end, 12),
        c2_total=extract_total_from_col(df, c2_start, c2_end, 13),
        c3_total=extract_total_from_col(df, c3_start, c3_end, 13),
        c4_total=extract_total_from_col(df, c4_start, c4_end, 12),
        b_total=extract_total_from_col(df, marker_rows["b2"], marker_rows["c1"], 14),
        c_total=extract_total_from_col(df, marker_rows["c1"], summary_row, 14),
    )
    if record.b_total <= 0:
        record.b_total = record.b1_total + record.b2_total
    if record.c_total <= 0:
        record.c_total = record.c1_total + record.c2_total + record.c3_total + record.c4_total
    return record


def parse_table1_source(path: str | Path, sheet_name: str) -> tuple[list[StudentFillRecord], list[str]]:
    records: list[StudentFillRecord] = []
    logs: list[str] = []
    for file_path in iter_excel_files(Path(path)):
        try:
            record = parse_one_table1(file_path, sheet_name)
            records.append(record)
        except Exception as exc:  # noqa: BLE001
            if "Missing required markers" not in str(exc):
                logs.append(f"[WARN] {file_path}: {exc}")
    records.sort(key=lambda item: item.sort_key())
    return records, logs


def detect_header_row(ws: Worksheet, max_row: int = 30) -> int:
    for row in range(1, min(max_row, ws.max_row) + 1):
        values = [comparable_text(ws.cell(row, col).value) for col in range(1, ws.max_column + 1)]
        if any("姓名" in value for value in values) and any("学号" in value for value in values):
            return row
    raise ValueError(f"Cannot detect header row for sheet {ws.title}")


def combined_headers(ws: Worksheet, header_row: int) -> list[str]:
    headers: list[str] = []
    for col in range(1, ws.max_column + 1):
        parts: list[str] = []
        for row in range(max(1, header_row - 2), header_row + 1):
            text = normalize_text(ws.cell(row, col).value)
            if text and text not in parts:
                parts.append(text)
        headers.append(" | ".join(parts))
    return headers


def find_col(headers: list[str], includes: list[str], excludes: list[str] | None = None, used: set[int] | None = None) -> int | None:
    include_norm = [comparable_text(item) for item in includes]
    exclude_norm = [comparable_text(item) for item in (excludes or [])]
    used = used if used is not None else set()
    for index, header in enumerate(headers, start=1):
        if index in used:
            continue
        header_norm = comparable_text(header)
        if not all(token in header_norm for token in include_norm):
            continue
        if any(token in header_norm for token in exclude_norm):
            continue
        used.add(index)
        return index
    return None


def copy_row_style(ws: Worksheet, src_row: int, dst_row: int, max_col: int) -> None:
    """复制模板行样式，避免新增学生行丢失格式。"""

    for col in range(1, max_col + 1):
        src = ws.cell(src_row, col)
        dst = ws.cell(dst_row, col)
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


def ensure_row_exists(ws: Worksheet, row: int, style_row: int, max_col: int) -> None:
    while ws.max_row < row:
        ws.append([None] * max_col)
        copy_row_style(ws, style_row, ws.max_row, max_col)


def clear_data_block(ws: Worksheet, start_row: int, start_col: int, end_col: int) -> None:
    for row in range(start_row, ws.max_row + 1):
        for col in range(start_col, end_col + 1):
            ws.cell(row, col).value = None


def extract_class_meta(ws: Worksheet) -> tuple[dict[str, ClassMeta], int | None, int | None, int | None]:
    header_row = None
    for row in range(1, min(ws.max_row, 10) + 1):
        values = [comparable_text(ws.cell(row, col).value) for col in range(1, ws.max_column + 1)]
        if any("辅导员" in v for v in values) and any("统计学期" in v for v in values):
            header_row = row
            break
    if header_row is None:
        return {}, None, None, None

    headers = combined_headers(ws, header_row)
    used: set[int] = set()
    class_col = find_col(headers, ["睿信"], used=used)
    advisor_col = find_col(headers, ["辅导员"], used=used)
    major_col = find_col(headers, ["专业"], used=used)
    term_col = find_col(headers, ["统计学期"], used=used)
    if class_col is None:
        return {}, None, None, None

    mapping: dict[str, ClassMeta] = {}
    for row in range(header_row + 1, ws.max_row + 1):
        class_name = normalize_text(ws.cell(row, class_col).value)
        if not class_name:
            continue
        mapping[class_name] = ClassMeta(
            advisor=normalize_text(ws.cell(row, advisor_col).value) if advisor_col else "",
            major=normalize_text(ws.cell(row, major_col).value) if major_col else "",
        )
    return mapping, header_row, class_col, term_col


def apply_term_to_sheet3(ws: Worksheet, header_row: int, class_col: int, term_col: int, term: str) -> None:
    if not term:
        return
    for row in range(header_row + 1, ws.max_row + 1):
        if normalize_text(ws.cell(row, class_col).value):
            ws.cell(row, term_col).value = term


def as_excel_num(value: Any) -> int | float:
    number = to_number(value)
    if number is None:
        return 0
    return int(round(number)) if abs(number - round(number)) < 1e-6 else number


def fill_template(
    *,
    template_path: str | Path,
    output_path: str | Path,
    records: list[StudentFillRecord],
    sheet1_name: str,
    sheet3_name: str,
) -> Path:
    if not records:
        raise ValueError("No valid records parsed from table1 files.")
    wb = load_workbook(template_path)
    if sheet1_name not in wb.sheetnames:
        raise ValueError(f"Sheet not found in template: {sheet1_name}")
    ws = wb[sheet1_name]

    header_row = detect_header_row(ws)
    headers = combined_headers(ws, header_row)
    used: set[int] = set()
    col = {
        "serial": find_col(headers, ["序号"], used=used),
        "term": find_col(headers, ["统计学期"], used=used),
        "name": find_col(headers, ["姓名"], used=used),
        "student_id": find_col(headers, ["学号"], used=used),
        "grade": find_col(headers, ["书院年级"], used=used),
        "class_name": find_col(headers, ["行政班级"], used=used),
        "advisor": find_col(headers, ["辅导员"], used=used),
        "major": find_col(headers, ["专业"], excludes=["专业大类"], used=used),
        "b1_detail": find_col(headers, ["比赛详情", "活动名称"], used=used),
        "b1_total": find_col(headers, ["b1总分"], used=used),
        "b2_detail": find_col(headers, ["比赛详情", "赛事名称"], used=used),
        "b2_total": find_col(headers, ["b2总分"], used=used),
        "b_total": find_col(headers, ["b项总分"], used=used),
        "c1_detail": find_col(headers, ["社会工作详情"], used=used),
        "c1_total": find_col(headers, ["c1总分"], used=used),
        "c2_detail": find_col(headers, ["社会实践详情"], used=used),
        "c2_total": find_col(headers, ["c2总分"], used=used),
        "c3_detail": find_col(headers, ["文体活动详情"], used=used),
        "c3_total": find_col(headers, ["c3总分"], used=used),
        "c4_detail": find_col(headers, ["志愿服务详情"], used=used),
        "c4_total": find_col(headers, ["c4总分"], used=used),
        "c_total": find_col(headers, ["c项总分"], used=used),
    }
    missing = [key for key, value in col.items() if value is None]
    if missing:
        raise ValueError(f"Template column mapping failed: {', '.join(missing)}")

    class_meta: dict[str, ClassMeta] = {}
    sheet3_meta: tuple[int | None, int | None, int | None] = (None, None, None)
    if sheet3_name in wb.sheetnames:
        class_meta, sheet3_header, sheet3_class_col, sheet3_term_col = extract_class_meta(wb[sheet3_name])
        sheet3_meta = (sheet3_header, sheet3_class_col, sheet3_term_col)

    # 表2通常第4行是示例，第5行开始写正式数据。
    data_start_row = header_row + 2
    style_row = data_start_row
    clear_data_block(ws, data_start_row, 1, ws.max_column)

    for index, record in enumerate(sorted(records, key=lambda item: item.sort_key()), start=1):
        row = data_start_row + index - 1
        ensure_row_exists(ws, row, style_row, ws.max_column)
        meta = class_meta.get(record.class_name, ClassMeta())
        advisor = record.advisor or meta.advisor
        major = record.major or meta.major

        values = {
            "serial": index,
            "term": record.term,
            "name": record.name,
            "student_id": record.student_id,
            "grade": record.grade,
            "class_name": record.class_name,
            "advisor": advisor,
            "major": major,
            "b1_detail": record.b1_detail,
            "b1_total": as_excel_num(record.b1_total),
            "b2_detail": record.b2_detail,
            "b2_total": as_excel_num(record.b2_total),
            "b_total": as_excel_num(record.b_total),
            "c1_detail": record.c1_detail,
            "c1_total": as_excel_num(record.c1_total),
            "c2_detail": record.c2_detail,
            "c2_total": as_excel_num(record.c2_total),
            "c3_detail": record.c3_detail,
            "c3_total": as_excel_num(record.c3_total),
            "c4_detail": record.c4_detail,
            "c4_total": as_excel_num(record.c4_total),
            "c_total": as_excel_num(record.c_total),
        }
        for key, value in values.items():
            ws.cell(row, col[key]).value = value  # type: ignore[index]

    if sheet3_name in wb.sheetnames:
        header, class_col, term_col = sheet3_meta
        if header and class_col and term_col:
            term = next((item.term for item in records if item.term), "")
            apply_term_to_sheet3(wb[sheet3_name], header, class_col, term_col, term)

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="从综测表1生成表2。")
    parser.add_argument("--table1", required=True, help="表1文件路径，或包含多个表1的目录。")
    parser.add_argument("--template", required=True, help="表2模板路径。")
    parser.add_argument("--output", default=None, help="输出表2路径。")
    parser.add_argument("--table1-sheet", default="Sheet1", help="表1 sheet 名，默认 Sheet1。")
    parser.add_argument("--table2-sheet", default="Sheet1", help="表2主 sheet 名，默认 Sheet1。")
    parser.add_argument("--meta-sheet", default="Sheet3", help="表2班级映射 sheet 名，默认 Sheet3。")
    args = parser.parse_args()

    records, logs = parse_table1_source(args.table1, args.table1_sheet)
    if not records:
        raise ValueError("未解析到任何有效表1记录，请检查路径和表1模板结构。")
    output = args.output or str(Path("output") / f"generated_table2_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")
    out_file = fill_template(
        template_path=args.template,
        output_path=output,
        records=records,
        sheet1_name=args.table2_sheet,
        sheet3_name=args.meta_sheet,
    )

    print(f"已解析表1记录: {len(records)}")
    print(f"模板文件: {args.template}")
    print(f"输出文件: {out_file}")
    if logs:
        print("解析日志:")
        for line in logs:
            print(f"  - {line}")


if __name__ == "__main__":
    main()
