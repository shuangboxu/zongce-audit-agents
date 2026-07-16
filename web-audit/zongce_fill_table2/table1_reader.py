from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd

from zongce_audit.normalization import (
    comparable_text,
    is_blank,
    normalize_student_id,
    normalize_text,
    to_number,
)

from .models import StudentFillRecord


MARKERS = {
    "b1": "实践创新参与分B1",
    "b2": "创新成果分B2",
    "academic": "学术成果名称",
    "c1": "社会工作表现分数C1",
    "c2": "社会实践分数C2",
    "c3": "文体活动分数C3",
    "c4": "志愿服务分数C4",
}


def _iter_excel_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    if not path.exists():
        raise FileNotFoundError(f"Path not found: {path}")
    files = list(path.glob("*.xlsx")) + list(path.glob("*.xlsm")) + list(path.glob("*.xls"))
    return sorted(set(files))


def _find_row_with_keyword(df: pd.DataFrame, keyword: str) -> int | None:
    target = comparable_text(keyword)
    for r in range(df.shape[0]):
        row_text = comparable_text(" ".join(normalize_text(v) for v in df.iloc[r].tolist() if not is_blank(v)))
        if target and target in row_text:
            return r
    return None


def _find_last_row_with_keyword(df: pd.DataFrame, keyword: str) -> int | None:
    target = comparable_text(keyword)
    for r in range(df.shape[0] - 1, -1, -1):
        row_text = comparable_text(" ".join(normalize_text(v) for v in df.iloc[r].tolist() if not is_blank(v)))
        if target and target in row_text:
            return r
    return None


def _find_value_by_label(df: pd.DataFrame, label: str, max_rows: int = 25, max_cols: int = 20) -> str:
    label_norm = comparable_text(label)
    best: tuple[int, int, int] | None = None
    row_limit = min(df.shape[0], max_rows)
    col_limit = min(df.shape[1], max_cols)

    for r in range(row_limit):
        for c in range(col_limit):
            cell = normalize_text(df.iat[r, c])
            if not cell:
                continue
            cell_norm = comparable_text(cell)
            score = 0
            if cell_norm == label_norm:
                score = 2
            elif label_norm and label_norm in cell_norm:
                score = 1
            if score == 0:
                continue
            if best is None or score > best[0]:
                best = (score, r, c)

    if best is None:
        return ""

    _, r, c = best
    for step in range(1, 7):
        right_col = c + step
        if right_col >= df.shape[1]:
            break
        value = normalize_text(df.iat[r, right_col])
        if value and comparable_text(value) != label_norm:
            return value
    for down in range(1, 4):
        row = r + down
        if row >= df.shape[0]:
            break
        value = normalize_text(df.iat[row, c])
        if value:
            return value
    return ""


def _extract_total_from_col(df: pd.DataFrame, start: int, end: int, col: int) -> float:
    values: list[float] = []
    for r in range(max(start, 0), min(end + 1, df.shape[0])):
        if col >= df.shape[1]:
            continue
        n = to_number(df.iat[r, col])
        if n is not None:
            values.append(n)
    if not values:
        return 0.0
    return float(max(values))


def _clean_simple_label(text: Any) -> str:
    raw = normalize_text(text)
    if not raw:
        return ""
    if "/" in raw:
        raw = raw.split("/", maxsplit=1)[0]
    return raw.strip()


def _format_date(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "year") and hasattr(value, "month"):
        year = getattr(value, "year")
        month = getattr(value, "month")
        if isinstance(year, int) and isinstance(month, int):
            return f"{year}年{month}月"

    text = normalize_text(value)
    if not text:
        return ""
    if re.search(r"\d{4}年\d{1,2}月", text):
        match = re.search(r"(\d{4})年(\d{1,2})月", text)
        if match:
            return f"{int(match.group(1))}年{int(match.group(2))}月"

    parsed = pd.to_datetime(text, errors="coerce")
    if not pd.isna(parsed):
        return f"{parsed.year}年{parsed.month}月"

    # Keep original when parsing fails.
    return text


def _fmt_num(value: Any) -> str:
    n = to_number(value)
    if n is None:
        return "0"
    if abs(n - round(n)) < 1e-6:
        return str(int(round(n)))
    return f"{n:.2f}".rstrip("0").rstrip(".")


def _safe_text(value: Any, default: str = "未填") -> str:
    text = normalize_text(value)
    return text if text else default


def _is_placeholder(name: str, *others: Any) -> bool:
    def blankish(v: Any) -> bool:
        t = normalize_text(v)
        return t in {"", "0", "0.0"}

    if blankish(name):
        return True
    if re.fullmatch(r"\d+", name):
        if all(blankish(v) for v in others):
            return True
    if all(blankish(v) for v in others) and blankish(name):
        return True
    return False


def _join_lines(lines: list[str]) -> str:
    # Keep one blank line between numbered items in each detail cell.
    return "\n\n".join(lines)


def _parse_b1(df: pd.DataFrame, start: int, end: int) -> str:
    lines: list[str] = []
    for r in range(start, end + 1):
        name = normalize_text(df.iat[r, 2]) if 2 < df.shape[1] else ""
        date = _format_date(df.iat[r, 4]) if 4 < df.shape[1] else ""
        contest_type = normalize_text(df.iat[r, 6]) if 6 < df.shape[1] else ""
        completion = normalize_text(df.iat[r, 8]) if 8 < df.shape[1] else ""
        score = df.iat[r, 10] if 10 < df.shape[1] else None
        proof = normalize_text(df.iat[r, 11]) if 11 < df.shape[1] else ""
        if _is_placeholder(name, date, contest_type, completion, _fmt_num(score), proof):
            continue
        line = (
            f"{len(lines) + 1}、{_safe_text(name)}，{_safe_text(date)}，{_safe_text(contest_type)}，"
            f"{_safe_text(completion)}，{_safe_text(proof)}，{_fmt_num(score)}分"
        )
        lines.append(line)
    return _join_lines(lines)


def _parse_b2(df: pd.DataFrame, start: int, end: int) -> str:
    lines: list[str] = []
    for r in range(start, end + 1):
        name = normalize_text(df.iat[r, 2]) if 2 < df.shape[1] else ""
        date = _format_date(df.iat[r, 3]) if 3 < df.shape[1] else ""
        level = normalize_text(df.iat[r, 4]) if 4 < df.shape[1] else ""
        rank = _clean_simple_label(df.iat[r, 6]) if 6 < df.shape[1] else ""
        author = _clean_simple_label(df.iat[r, 9]) if 9 < df.shape[1] else ""
        proof = normalize_text(df.iat[r, 11]) if 11 < df.shape[1] else ""
        score = df.iat[r, 12] if 12 < df.shape[1] else None
        if _is_placeholder(name, date, level, rank, author, proof, _fmt_num(score)):
            continue
        line = (
            f"{len(lines) + 1}、{_safe_text(name)}，{_safe_text(date)}，{_safe_text(level)}，"
            f"{_safe_text(rank)}，{_safe_text(author)}，{_safe_text(proof)}，{_fmt_num(score)}分"
        )
        lines.append(line)
    return _join_lines(lines)


def _parse_c1(df: pd.DataFrame, start: int, end: int) -> str:
    lines: list[str] = []
    for r in range(start, end + 1):
        org = normalize_text(df.iat[r, 2]) if 2 < df.shape[1] else ""
        start_time = _format_date(df.iat[r, 4]) if 4 < df.shape[1] else ""
        position = normalize_text(df.iat[r, 5]) if 5 < df.shape[1] else ""
        role = normalize_text(df.iat[r, 8]) if 8 < df.shape[1] else ""
        score = df.iat[r, 9] if 9 < df.shape[1] else None
        proof = normalize_text(df.iat[r, 11]) if 11 < df.shape[1] else ""
        if _is_placeholder(org, start_time, position, role, proof, _fmt_num(score)):
            continue
        line = (
            f"{len(lines) + 1}、{_safe_text(org)}，{_safe_text(position)}，{_safe_text(role)}，"
            f"{_safe_text(start_time)}，{_safe_text(proof)}，{_fmt_num(score)}分"
        )
        lines.append(line)
    return _join_lines(lines)


def _c2_role(raw_role: str) -> str:
    text = normalize_text(raw_role)
    if "团长" in text:
        return "团长"
    if "队员" in text:
        return "队员"
    return text or "未填"


def _parse_c2(df: pd.DataFrame, start: int, end: int) -> str:
    lines: list[str] = []
    for r in range(start, end + 1):
        name = normalize_text(df.iat[r, 2]) if 2 < df.shape[1] else ""
        date = _format_date(df.iat[r, 4]) if 4 < df.shape[1] else ""
        role = _c2_role(normalize_text(df.iat[r, 5]) if 5 < df.shape[1] else "")
        award = _clean_simple_label(df.iat[r, 7]) if 7 < df.shape[1] else ""
        proof = normalize_text(df.iat[r, 11]) if 11 < df.shape[1] else ""
        score = df.iat[r, 12] if 12 < df.shape[1] else None
        if _is_placeholder(name, date, role, award, proof, _fmt_num(score)):
            continue
        line = (
            f"{len(lines) + 1}、{_safe_text(name)}，{_safe_text(date)}，{_safe_text(role)}，"
            f"{_safe_text(award)}，{_safe_text(proof)}，{_fmt_num(score)}分"
        )
        lines.append(line)
    return _join_lines(lines)


def _parse_c3(df: pd.DataFrame, start: int, end: int) -> str:
    lines: list[str] = []
    for r in range(start, end + 1):
        name = normalize_text(df.iat[r, 2]) if 2 < df.shape[1] else ""
        date = _format_date(df.iat[r, 4]) if 4 < df.shape[1] else ""
        team = _clean_simple_label(df.iat[r, 6]) if 6 < df.shape[1] else ""
        award = _clean_simple_label(df.iat[r, 7]) if 7 < df.shape[1] else ""
        proof = normalize_text(df.iat[r, 11]) if 11 < df.shape[1] else ""
        participation = df.iat[r, 5] if 5 < df.shape[1] else None
        award_score = df.iat[r, 10] if 10 < df.shape[1] else None
        total = df.iat[r, 12] if 12 < df.shape[1] else None
        if _is_placeholder(name, date, team, award, proof, _fmt_num(total)):
            continue
        line = (
            f"{len(lines) + 1}、{_safe_text(name)}，{_safe_text(date)}，{_safe_text(team)}，{_safe_text(award)}，"
            f"{_safe_text(proof)}，参与分{_fmt_num(participation)}分，获奖分{_fmt_num(award_score)}，单项总分{_fmt_num(total)}分"
        )
        lines.append(line)
    return _join_lines(lines)


def _parse_c4(df: pd.DataFrame, start: int, end: int) -> str:
    lines: list[str] = []
    for r in range(start, end + 1):
        name = normalize_text(df.iat[r, 2]) if 2 < df.shape[1] else ""
        date = _format_date(df.iat[r, 5]) if 5 < df.shape[1] else ""
        hours = df.iat[r, 7] if 7 < df.shape[1] else None
        score = df.iat[r, 9] if 9 < df.shape[1] else None
        proof = normalize_text(df.iat[r, 11]) if 11 < df.shape[1] else ""
        if _is_placeholder(name, date, _fmt_num(hours), _fmt_num(score), proof):
            continue
        line = (
            f"{len(lines) + 1}、{_safe_text(name)}，{_safe_text(date)}，{_fmt_num(hours)}小时，"
            f"{_safe_text(proof)}，{_fmt_num(score)}分"
        )
        lines.append(line)
    return _join_lines(lines)


def _parse_one_table1(path: Path, sheet_name: str = "Sheet1") -> StudentFillRecord:
    df = pd.read_excel(path, sheet_name=sheet_name, header=None)

    marker_rows: dict[str, int] = {}
    for key, keyword in MARKERS.items():
        idx = _find_row_with_keyword(df, keyword)
        if idx is not None:
            marker_rows[key] = idx
    required = ["b1", "b2", "c1", "c2", "c3", "c4"]
    if any(k not in marker_rows for k in required):
        missing = [k for k in required if k not in marker_rows]
        raise ValueError(f"Missing required markers: {', '.join(missing)}")

    summary_row = _find_last_row_with_keyword(df, "综合测评s")
    if summary_row is None:
        summary_row = _find_last_row_with_keyword(df, "个人签名")
    if summary_row is None:
        summary_row = df.shape[0] - 1

    b1_start, b1_end = marker_rows["b1"] + 1, marker_rows["b2"] - 1
    b2_start, b2_end = marker_rows["b2"] + 1, marker_rows.get("academic", marker_rows["c1"]) - 1
    c1_start, c1_end = marker_rows["c1"] + 1, marker_rows["c2"] - 1
    c2_start, c2_end = marker_rows["c2"] + 1, marker_rows["c3"] - 1
    c3_start, c3_end = marker_rows["c3"] + 1, marker_rows["c4"] - 1
    c4_start, c4_end = marker_rows["c4"] + 1, summary_row - 1

    record = StudentFillRecord(
        source=str(path),
        term=_find_value_by_label(df, "统计学期"),
        name=_find_value_by_label(df, "姓名"),
        student_id=normalize_student_id(_find_value_by_label(df, "学号")),
        grade=_find_value_by_label(df, "年级"),
        class_name=_find_value_by_label(df, "班级"),
        major=_find_value_by_label(df, "专业"),
        b1_detail=_parse_b1(df, b1_start, b1_end),
        b2_detail=_parse_b2(df, b2_start, b2_end),
        c1_detail=_parse_c1(df, c1_start, c1_end),
        c2_detail=_parse_c2(df, c2_start, c2_end),
        c3_detail=_parse_c3(df, c3_start, c3_end),
        c4_detail=_parse_c4(df, c4_start, c4_end),
        b1_total=_extract_total_from_col(df, b1_start, b1_end, 12),
        b2_total=_extract_total_from_col(df, b2_start, b2_end, 13),
        c1_total=_extract_total_from_col(df, c1_start, c1_end, 12),
        c2_total=_extract_total_from_col(df, c2_start, c2_end, 13),
        c3_total=_extract_total_from_col(df, c3_start, c3_end, 13),
        c4_total=_extract_total_from_col(df, c4_start, c4_end, 12),
        b_total=_extract_total_from_col(df, marker_rows["b2"], marker_rows["c1"], 14),
        c_total=_extract_total_from_col(df, marker_rows["c1"], summary_row, 14),
    )
    if record.b_total <= 0:
        record.b_total = record.b1_total + record.b2_total
    if record.c_total <= 0:
        record.c_total = record.c1_total + record.c2_total + record.c3_total + record.c4_total
    return record


def parse_table1_source(path: str | Path, sheet_name: str = "Sheet1") -> tuple[list[StudentFillRecord], list[str]]:
    base = Path(path)
    records: list[StudentFillRecord] = []
    logs: list[str] = []
    for file_path in _iter_excel_files(base):
        try:
            record = _parse_one_table1(file_path, sheet_name=sheet_name)
            records.append(record)
        except Exception as exc:  # noqa: BLE001
            if "Missing required markers" in str(exc):
                continue
            logs.append(f"[WARN] {file_path}: {exc}")

    records.sort(key=lambda x: x.sort_key())
    return records, logs
