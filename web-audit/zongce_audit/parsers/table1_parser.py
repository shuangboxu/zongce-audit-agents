from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd

from ..models import Issue, StudentRecord
from ..normalization import (
    comparable_text,
    extract_item_title,
    is_blank,
    normalize_student_id,
    normalize_text,
    to_number,
)


REQUIRED_MARKERS = ["b1", "b2", "c1", "c2", "c3", "c4"]


def _find_row_with_keyword(df: pd.DataFrame, keyword: str) -> int | None:
    target = comparable_text(keyword)
    for row_idx in range(df.shape[0]):
        parts = [normalize_text(v) for v in df.iloc[row_idx].tolist() if not is_blank(v)]
        if not parts:
            continue
        row_text = comparable_text(" ".join(parts))
        if target and target in row_text:
            return row_idx
    return None


def _find_last_row_with_keyword(df: pd.DataFrame, keyword: str) -> int | None:
    target = comparable_text(keyword)
    for row_idx in range(df.shape[0] - 1, -1, -1):
        parts = [normalize_text(v) for v in df.iloc[row_idx].tolist() if not is_blank(v)]
        if not parts:
            continue
        row_text = comparable_text(" ".join(parts))
        if target and target in row_text:
            return row_idx
    return None


def _find_value_by_label(df: pd.DataFrame, label: str, max_rows: int = 25, max_cols: int = 20) -> str:
    label_norm = comparable_text(label)
    best: tuple[int, int, int] | None = None

    row_limit = min(df.shape[0], max_rows)
    col_limit = min(df.shape[1], max_cols)
    for r in range(row_limit):
        for c in range(col_limit):
            cell = normalize_text(df.iat[r, c])
            if cell == "":
                continue
            cell_norm = comparable_text(cell)
            score = 0
            if cell_norm == label_norm:
                score = 2
            elif label_norm and label_norm in cell_norm:
                score = 1
            if score == 0:
                continue

            if best is None:
                best = (score, r, c)
            elif score > best[0] or (score == best[0] and r < best[1]):
                best = (score, r, c)

    if best is None:
        return ""

    _, row_idx, col_idx = best
    for step in range(1, 7):
        right_col = col_idx + step
        if right_col >= df.shape[1]:
            break
        value = df.iat[row_idx, right_col]
        if is_blank(value):
            continue
        text = normalize_text(value)
        if comparable_text(text) != label_norm:
            return text

    for down in range(1, 4):
        down_row = row_idx + down
        if down_row >= df.shape[0]:
            break
        value = df.iat[down_row, col_idx]
        if not is_blank(value):
            return normalize_text(value)

    return ""


def _extract_total_from_col(df: pd.DataFrame, start: int, end: int, col: int) -> float | None:
    if start > end:
        return None

    values: list[float] = []
    for r in range(max(start, 0), min(end + 1, df.shape[0])):
        if col >= df.shape[1]:
            continue
        number = to_number(df.iat[r, col])
        if number is not None:
            values.append(number)

    if not values:
        return None
    return max(values)


def _looks_like_placeholder(primary_text: str, row_values: list[str]) -> bool:
    if not primary_text:
        return True
    cleaned = [v for v in row_values if v and v not in {"0", "0.0"}]
    if len(cleaned) <= 1 and re.fullmatch(r"\d+", primary_text):
        return True
    return False


def _collect_section_items(
    df: pd.DataFrame,
    *,
    section_name: str,
    source: str,
    start: int,
    end: int,
    primary_col: int,
    required_cols: list[int],
    numeric_cols: list[int],
    issues: list[Issue],
) -> list[str]:
    items: list[str] = []
    if start > end:
        return items

    row_start = max(start, 0)
    row_end = min(end, df.shape[0] - 1)

    for r in range(row_start, row_end + 1):
        if primary_col >= df.shape[1]:
            continue
        primary_raw = df.iat[r, primary_col]
        primary_text = normalize_text(primary_raw)
        if primary_text == "":
            continue

        row_values = []
        for c in required_cols:
            if c < df.shape[1]:
                row_values.append(normalize_text(df.iat[r, c]))
            else:
                row_values.append("")
        if _looks_like_placeholder(primary_text, row_values):
            continue

        items.append(extract_item_title(primary_text))
        for c in required_cols:
            if c >= df.shape[1]:
                issues.append(
                    Issue(
                        level="error",
                        code="table1_missing_column",
                        message=f"{section_name} 缺少列索引 {c}",
                        source=source,
                        row_hint=f"row:{r + 1}",
                    )
                )
                continue
            value = df.iat[r, c]
            if is_blank(value):
                issues.append(
                    Issue(
                        level="error",
                        code="table1_missing_field",
                        message=f"{section_name} 第 {r + 1} 行存在漏填",
                        source=source,
                        field=f"{section_name}.col{c}",
                        row_hint=f"row:{r + 1}",
                    )
                )
                continue
            if c in numeric_cols and to_number(value) is None:
                issues.append(
                    Issue(
                        level="error",
                        code="table1_invalid_number",
                        message=f"{section_name} 第 {r + 1} 行数值字段格式错误",
                        source=source,
                        field=f"{section_name}.col{c}",
                        row_hint=f"row:{r + 1}",
                    )
                )
    return items


def parse_table1_file(path: Path, config: dict[str, Any]) -> tuple[StudentRecord, list[Issue]]:
    issues: list[Issue] = []
    sheet_name = config["table1"]["sheet_name"]
    df = pd.read_excel(path, sheet_name=sheet_name, header=None)

    marker_config = config["table1"]["markers"]
    marker_rows: dict[str, int] = {}
    for key, keyword in marker_config.items():
        row_idx = _find_row_with_keyword(df, keyword)
        if row_idx is not None:
            marker_rows[key] = row_idx

    missing_markers = [name for name in REQUIRED_MARKERS if name not in marker_rows]
    if missing_markers:
        marker_text = ", ".join(missing_markers)
        raise ValueError(f"Missing required markers: {marker_text}")

    summary_row = _find_last_row_with_keyword(df, "综合测评s")
    if summary_row is None:
        summary_row = _find_last_row_with_keyword(df, "个人签名")
    if summary_row is None:
        summary_row = df.shape[0] - 1

    term = _find_value_by_label(df, "统计学期")
    name = _find_value_by_label(df, "姓名")
    student_id = normalize_student_id(_find_value_by_label(df, "学号"))
    grade = _find_value_by_label(df, "年级")
    class_name = _find_value_by_label(df, "班级")
    major = _find_value_by_label(df, "专业")

    record = StudentRecord(
        source=str(path),
        row_hint="sheet:1",
        term=term,
        name=name,
        student_id=student_id,
        grade=grade,
        class_name=class_name,
        major=major,
    )

    required_profile = {
        "term": term,
        "name": name,
        "student_id": student_id,
        "grade": grade,
        "class_name": class_name,
        "major": major,
    }
    for field_name, field_value in required_profile.items():
        if field_value == "":
            issues.append(
                Issue(
                    level="error",
                    code="table1_missing_profile",
                    message=f"表1基础信息漏填: {field_name}",
                    source=str(path),
                    field=field_name,
                )
            )

    b1_start = marker_rows["b1"] + 1
    b1_end = marker_rows["b2"] - 1
    b2_start = marker_rows["b2"] + 1
    b2_end = marker_rows.get("academic", marker_rows["c1"]) - 1
    c1_start = marker_rows["c1"] + 1
    c1_end = marker_rows["c2"] - 1
    c2_start = marker_rows["c2"] + 1
    c2_end = marker_rows["c3"] - 1
    c3_start = marker_rows["c3"] + 1
    c3_end = marker_rows["c4"] - 1
    c4_start = marker_rows["c4"] + 1
    c4_end = summary_row - 1

    record.detail_items["b1_items"] = _collect_section_items(
        df,
        section_name="B1",
        source=str(path),
        start=b1_start,
        end=b1_end,
        primary_col=2,
        required_cols=[2, 4, 6, 8, 10, 11],
        numeric_cols=[10],
        issues=issues,
    )
    record.detail_items["b2_items"] = _collect_section_items(
        df,
        section_name="B2",
        source=str(path),
        start=b2_start,
        end=b2_end,
        primary_col=2,
        required_cols=[2, 3, 4, 5, 6, 8, 9, 10, 11, 12],
        numeric_cols=[5, 8, 10, 12],
        issues=issues,
    )
    record.detail_items["c1_items"] = _collect_section_items(
        df,
        section_name="C1",
        source=str(path),
        start=c1_start,
        end=c1_end,
        primary_col=2,
        required_cols=[2, 4, 5, 8, 9, 11],
        numeric_cols=[9],
        issues=issues,
    )
    record.detail_items["c2_items"] = _collect_section_items(
        df,
        section_name="C2",
        source=str(path),
        start=c2_start,
        end=c2_end,
        primary_col=2,
        required_cols=[2, 4, 5, 6, 7, 9, 10, 11, 12],
        numeric_cols=[6, 9, 10, 12],
        issues=issues,
    )
    record.detail_items["c3_items"] = _collect_section_items(
        df,
        section_name="C3",
        source=str(path),
        start=c3_start,
        end=c3_end,
        primary_col=2,
        required_cols=[2, 4, 5, 6, 7, 9, 10, 11, 12],
        numeric_cols=[5, 9, 10, 12],
        issues=issues,
    )
    record.detail_items["c4_items"] = _collect_section_items(
        df,
        section_name="C4",
        source=str(path),
        start=c4_start,
        end=c4_end,
        primary_col=2,
        required_cols=[2, 5, 7, 9, 11],
        numeric_cols=[7, 9],
        issues=issues,
    )

    b1_total = _extract_total_from_col(df, b1_start, b1_end, 12)
    b2_total = _extract_total_from_col(df, b2_start, b2_end, 13)
    c1_total = _extract_total_from_col(df, c1_start, c1_end, 12)
    c2_total = _extract_total_from_col(df, c2_start, c2_end, 13)
    c3_total = _extract_total_from_col(df, c3_start, c3_end, 13)
    c4_total = _extract_total_from_col(df, c4_start, c4_end, 12)
    b_total = _extract_total_from_col(df, marker_rows["b2"], marker_rows["c1"], 14)
    c_total = _extract_total_from_col(df, marker_rows["c1"], summary_row, 14)

    if b_total is None and b1_total is not None and b2_total is not None:
        b_total = b1_total + b2_total
    if c_total is None and all(v is not None for v in (c1_total, c2_total, c3_total, c4_total)):
        c_total = (c1_total or 0.0) + (c2_total or 0.0) + (c3_total or 0.0) + (c4_total or 0.0)

    record.scores = {
        "b1_total": b1_total,
        "b2_total": b2_total,
        "b_total": b_total,
        "c1_total": c1_total,
        "c2_total": c2_total,
        "c3_total": c3_total,
        "c4_total": c4_total,
        "c_total": c_total,
    }
    return record, issues


def _iter_excel_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path]

    if not path.is_dir():
        raise FileNotFoundError(f"Path not found: {path}")

    files = list(path.glob("*.xlsx")) + list(path.glob("*.xlsm")) + list(path.glob("*.xls"))
    return sorted(set(files))


def parse_table1_source(path: str | Path, config: dict[str, Any]) -> tuple[list[StudentRecord], list[Issue]]:
    base = Path(path)
    records: list[StudentRecord] = []
    issues: list[Issue] = []

    for file_path in _iter_excel_files(base):
        try:
            record, parse_issues = parse_table1_file(file_path, config)
            records.append(record)
            issues.extend(parse_issues)
        except Exception as exc:  # noqa: BLE001
            if "Missing required markers:" in str(exc):
                # Directory mode may contain non-table1 excel files; skip them quietly.
                continue
            issues.append(
                Issue(
                    level="warning",
                    code="table1_parse_failed",
                    message=f"解析表1文件失败，已跳过: {exc}",
                    source=str(file_path),
                )
            )

    return records, issues
