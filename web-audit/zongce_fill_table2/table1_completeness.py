from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import load_workbook

from zongce_audit.normalization import comparable_text, is_blank, normalize_text


MARKERS = {
    "b1": "实践创新参与分B1",
    "b2": "创新成果分B2",
    "academic": "学术成果名称",
    "c1": "社会工作表现分数C1",
    "c2": "社会实践分数C2",
    "c3": "文体活动分数C3",
    "c4": "志愿服务分数C4",
}


def _propagate_merged_values(file_path: str | Path, sheet_name: str, df: pd.DataFrame) -> pd.DataFrame:
    """Expose a merged cell's anchor value at every covered coordinate for checks."""
    df = df.astype(object)
    workbook = load_workbook(file_path, data_only=True, read_only=False, keep_links=False)
    try:
        if sheet_name not in workbook.sheetnames:
            return df
        worksheet = workbook[sheet_name]
        for merged_range in worksheet.merged_cells.ranges:
            anchor_value = worksheet.cell(merged_range.min_row, merged_range.min_col).value
            for row in range(merged_range.min_row, merged_range.max_row + 1):
                for column in range(merged_range.min_col, merged_range.max_col + 1):
                    if row <= df.shape[0] and column <= df.shape[1]:
                        df.iat[row - 1, column - 1] = anchor_value
        return df
    finally:
        workbook.close()


def _is_placeholder_text(text: str) -> bool:
    normalized = comparable_text(text)
    return normalized in {"", "无需填写", "不需填写", "无需填", "不填", "无", "-", "/"}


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
        rr = r + down
        if rr >= df.shape[0]:
            break
        value = normalize_text(df.iat[rr, c])
        if value:
            return value
    return ""


def _row_has_content(row_values: list[Any], primary_value: Any) -> bool:
    primary_text = normalize_text(primary_value)
    if primary_text != "":
        return True
    for v in row_values:
        text = normalize_text(v)
        if text and text not in {"0", "0.0"}:
            return True
    return False


def _check_section_rows(
    df: pd.DataFrame,
    *,
    section_name: str,
    start: int,
    end: int,
    primary_col: int,
    required_fields: list[tuple[int, str]],
) -> list[str]:
    issues: list[str] = []
    if start > end:
        return issues

    for r in range(max(start, 0), min(end, df.shape[0] - 1) + 1):
        primary = df.iat[r, primary_col] if primary_col < df.shape[1] else None
        required_values = [df.iat[r, c] if c < df.shape[1] else None for c, _field_name in required_fields]
        # A missing primary name must not hide a partially completed row. Formula
        # defaults of 0 still count as empty, while any real value in a required
        # field makes the whole row subject to completeness checks.
        if not _row_has_content(required_values, primary):
            continue

        for c, field_name in required_fields:
            value = df.iat[r, c] if c < df.shape[1] else None
            if is_blank(value):
                issues.append(f"{section_name} 第{r + 1}行缺少：{field_name}")
    return issues


def check_table1_completeness(file_path: str | Path, sheet_name: str = "Sheet1") -> list[str]:
    path = Path(file_path)
    df = pd.read_excel(path, sheet_name=sheet_name, header=None)
    df = _propagate_merged_values(path, sheet_name, df)
    issues: list[str] = []

    # Base profile fields.
    basic_fields = [
        ("统计学期", "统计学期"),
        ("年级", "年级"),
        ("班级", "班级"),
        ("专业", "专业"),
        ("姓名", "姓名"),
        ("学号", "学号"),
    ]
    for label, display_name in basic_fields:
        value = _find_value_by_label(df, label)
        if _is_placeholder_text(value):
            issues.append(f"基础信息缺少：{display_name}")

    marker_rows: dict[str, int] = {}
    for key, keyword in MARKERS.items():
        row = _find_row_with_keyword(df, keyword)
        if row is not None:
            marker_rows[key] = row

    required_marker_keys = ["b1", "b2", "c1", "c2", "c3", "c4"]
    for key in required_marker_keys:
        if key not in marker_rows:
            issues.append(f"无法识别表1结构：缺少模块标记 {key}")
    if any(key not in marker_rows for key in required_marker_keys):
        return issues

    summary_row = _find_last_row_with_keyword(df, "综合测评S")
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

    issues.extend(
        _check_section_rows(
            df,
            section_name="B1实践创新参与",
            start=b1_start,
            end=b1_end,
            primary_col=2,
            required_fields=[
                (2, "实践创新赛事名称"),
                (4, "赛事开始时间"),
                (6, "竞赛类型"),
                (8, "完成情况"),
                (10, "得分"),
                (11, "证明材料"),
            ],
        )
    )
    issues.extend(
        _check_section_rows(
            df,
            section_name="B2创新成果",
            start=b2_start,
            end=b2_end,
            primary_col=2,
            required_fields=[
                (2, "实践创新赛事名称"),
                (3, "赛事开始时间"),
                (4, "级别"),
                (6, "名次"),
                (9, "团队参与系数"),
                (10, "参与系数"),
                (11, "证明材料"),
                (12, "预计得分"),
            ],
        )
    )
    issues.extend(
        _check_section_rows(
            df,
            section_name="C1社会工作",
            start=c1_start,
            end=c1_end,
            primary_col=2,
            required_fields=[
                (2, "组织/班号"),
                (4, "任职开始时间"),
                (5, "职务"),
                (8, "正副职"),
                (9, "得分"),
                (11, "证明材料"),
            ],
        )
    )
    issues.extend(
        _check_section_rows(
            df,
            section_name="C2社会实践",
            start=c2_start,
            end=c2_end,
            primary_col=2,
            required_fields=[
                (2, "实践名称"),
                (4, "实践开始时间"),
                (5, "参与系数"),
                (6, "参与分"),
                (7, "获奖等级"),
                (10, "获奖分"),
                (11, "证明材料"),
                (12, "参与分+获奖分"),
            ],
        )
    )
    issues.extend(
        _check_section_rows(
            df,
            section_name="C3文体活动",
            start=c3_start,
            end=c3_end,
            primary_col=2,
            required_fields=[
                (2, "活动名称"),
                (4, "活动举办时间"),
                (5, "参与分"),
                (6, "团队系数"),
                (7, "获奖等级"),
                (10, "获奖分"),
                (11, "证明材料"),
                (12, "参与分+获奖分"),
            ],
        )
    )
    issues.extend(
        _check_section_rows(
            df,
            section_name="C4志愿服务",
            start=c4_start,
            end=c4_end,
            primary_col=2,
            required_fields=[
                (2, "志愿服务活动名称"),
                (5, "活动时间"),
                (7, "志愿时长"),
                (9, "得分"),
                (11, "证明材料"),
            ],
        )
    )

    return issues


def check_table1_source(path: str | Path, sheet_name: str = "Sheet1") -> dict[str, list[str]]:
    base = Path(path)
    issues_by_file: dict[str, list[str]] = {}

    if base.is_file():
        files = [base]
    else:
        files = sorted(set(list(base.glob("*.xlsx")) + list(base.glob("*.xlsm")) + list(base.glob("*.xls"))))

    for file_path in files:
        try:
            issues = check_table1_completeness(file_path, sheet_name=sheet_name)
            if issues:
                issues_by_file[str(file_path)] = issues
        except Exception as exc:  # noqa: BLE001
            issues_by_file[str(file_path)] = [f"无法完成完整性检查：{exc}"]

    return issues_by_file
