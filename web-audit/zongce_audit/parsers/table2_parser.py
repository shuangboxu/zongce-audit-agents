from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from ..models import Issue, StudentRecord
from ..normalization import (
    comparable_text,
    extract_item_title,
    extract_numbered_items,
    is_blank,
    normalize_student_id,
    normalize_text,
    to_number,
)


def _detect_header_row(df: pd.DataFrame, max_rows: int = 30) -> int:
    row_limit = min(max_rows, df.shape[0])
    for r in range(row_limit):
        parts = [comparable_text(v) for v in df.iloc[r].tolist() if not is_blank(v)]
        if not parts:
            continue
        has_name = any("姓名" in p for p in parts)
        has_student_id = any("学号" in p for p in parts)
        if has_name and has_student_id:
            return r
    raise ValueError("Cannot detect Table2 header row (need columns containing 姓名 and 学号).")


def _build_combined_headers(df: pd.DataFrame, header_row: int) -> list[str]:
    headers: list[str] = []
    start_row = max(0, header_row - 2)
    end_row = header_row
    for col in range(df.shape[1]):
        parts: list[str] = []
        for r in range(start_row, end_row + 1):
            value = normalize_text(df.iat[r, col])
            if value and value not in parts:
                parts.append(value)
        headers.append(" | ".join(parts))
    return headers


def _find_col(
    headers: list[str],
    *,
    includes: list[str],
    excludes: list[str] | None = None,
    used: set[int] | None = None,
) -> int | None:
    include_norm = [comparable_text(s) for s in includes]
    exclude_norm = [comparable_text(s) for s in (excludes or [])]
    used = used or set()

    for idx, header in enumerate(headers):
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


def _get_cell(df: pd.DataFrame, row: int, col: int | None) -> Any:
    if col is None or col >= df.shape[1]:
        return None
    return df.iat[row, col]


def parse_table2_file(path: str | Path, config: dict[str, Any]) -> tuple[list[StudentRecord], list[Issue]]:
    sheet_name = config["table2"]["sheet_name"]
    source = Path(path)
    df = pd.read_excel(source, sheet_name=sheet_name, header=None)
    issues: list[Issue] = []

    header_row = _detect_header_row(df)
    headers = _build_combined_headers(df, header_row)
    used: set[int] = set()

    col_map = {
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

    required_columns = [
        "term",
        "name",
        "student_id",
        "grade",
        "class_name",
        "major",
        "b1_total",
        "b2_total",
        "b_total",
        "c1_total",
        "c2_total",
        "c3_total",
        "c4_total",
        "c_total",
    ]
    for col_name in required_columns:
        if col_map[col_name] is None:
            issues.append(
                Issue(
                    level="warning",
                    code="table2_missing_column",
                    message=f"表2未识别到列: {col_name}",
                    source=str(source),
                    field=col_name,
                )
            )

    records: list[StudentRecord] = []
    for row in range(header_row + 1, df.shape[0]):
        name = normalize_text(_get_cell(df, row, col_map["name"]))
        student_id = normalize_student_id(_get_cell(df, row, col_map["student_id"]))
        b1_detail = normalize_text(_get_cell(df, row, col_map["b1_detail"]))
        b2_detail = normalize_text(_get_cell(df, row, col_map["b2_detail"]))
        c1_detail = normalize_text(_get_cell(df, row, col_map["c1_detail"]))
        c2_detail = normalize_text(_get_cell(df, row, col_map["c2_detail"]))
        c3_detail = normalize_text(_get_cell(df, row, col_map["c3_detail"]))
        c4_detail = normalize_text(_get_cell(df, row, col_map["c4_detail"]))

        is_active = any([name, student_id, b1_detail, b2_detail, c1_detail, c2_detail, c3_detail, c4_detail])
        if not is_active:
            continue

        record = StudentRecord(
            source=str(source),
            row_hint=f"row:{row + 1}",
            term=normalize_text(_get_cell(df, row, col_map["term"])),
            name=name,
            student_id=student_id,
            grade=normalize_text(_get_cell(df, row, col_map["grade"])),
            class_name=normalize_text(_get_cell(df, row, col_map["class_name"])),
            advisor=normalize_text(_get_cell(df, row, col_map["advisor"])),
            major=normalize_text(_get_cell(df, row, col_map["major"])),
        )

        score_fields = [
            "b1_total",
            "b2_total",
            "b_total",
            "c1_total",
            "c2_total",
            "c3_total",
            "c4_total",
            "c_total",
        ]
        for field in score_fields:
            record.scores[field] = to_number(_get_cell(df, row, col_map[field]))

        if record.scores.get("b_total") is None:
            b1 = record.scores.get("b1_total")
            b2 = record.scores.get("b2_total")
            if b1 is not None and b2 is not None:
                record.scores["b_total"] = b1 + b2
        if record.scores.get("c_total") is None:
            c1 = record.scores.get("c1_total")
            c2 = record.scores.get("c2_total")
            c3 = record.scores.get("c3_total")
            c4 = record.scores.get("c4_total")
            if all(v is not None for v in (c1, c2, c3, c4)):
                record.scores["c_total"] = (c1 or 0.0) + (c2 or 0.0) + (c3 or 0.0) + (c4 or 0.0)

        detail_sources = {
            "b1_items": b1_detail,
            "b2_items": b2_detail,
            "c1_items": c1_detail,
            "c2_items": c2_detail,
            "c3_items": c3_detail,
            "c4_items": c4_detail,
        }
        for key, raw_text in detail_sources.items():
            record.raw_detail_text[key] = raw_text
            items = [extract_item_title(item) for item in extract_numbered_items(raw_text)]
            record.detail_items[key] = [item for item in items if item]

        required_profile = ["term", "name", "student_id", "grade", "class_name", "major"]
        for field in required_profile:
            if normalize_text(record.get_field(field)) == "":
                issues.append(
                    Issue(
                        level="error",
                        code="table2_missing_profile",
                        message=f"表2存在基础信息漏填: {field}",
                        source=str(source),
                        row_hint=f"row:{row + 1}",
                        field=field,
                        student_key=record.identity_key(),
                    )
                )

        detail_score_pairs = [
            ("b1_items", "b1_total"),
            ("b2_items", "b2_total"),
            ("c1_items", "c1_total"),
            ("c2_items", "c2_total"),
            ("c3_items", "c3_total"),
            ("c4_items", "c4_total"),
        ]
        for detail_key, score_key in detail_score_pairs:
            detail_text = record.raw_detail_text.get(detail_key, "")
            score = record.scores.get(score_key)
            if score is not None and score > 0 and detail_text == "":
                issues.append(
                    Issue(
                        level="error",
                        code="table2_missing_detail",
                        message=f"表2 {detail_key} 分数大于0但未填写明细",
                        source=str(source),
                        row_hint=f"row:{row + 1}",
                        field=detail_key,
                        student_key=record.identity_key(),
                    )
                )
            if detail_text != "" and score is None:
                issues.append(
                    Issue(
                        level="error",
                        code="table2_missing_score",
                        message=f"表2 {detail_key} 已填写但总分为空",
                        source=str(source),
                        row_hint=f"row:{row + 1}",
                        field=score_key,
                        student_key=record.identity_key(),
                    )
                )

        records.append(record)

    return records, issues
