#!/usr/bin/env python
"""综测材料审核准备脚本：解析表格、索引证明材料、生成 AI 视觉审核队列。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet


ISSUE_FIELDS = [
    "student_key",
    "item_code",
    "section",
    "severity",
    "issue_type",
    "message",
    "evidence_file",
    "table_cell",
    "suggestion",
    "review_source",
    "needs_visual_review",
    "visual_question",
]

VISUAL_FINDING_FIELDS = [
    "task_id",
    "student_key",
    "item_code",
    "section",
    "evidence_file",
    "visual_result",
    "severity",
    "conclusion",
    "confidence",
    "suggestion",
]

TABLE1_MARKERS = {
    "B1": "实践创新参与分B1",
    "B2": "创新成果分B2",
    "C1": "社会工作表现分数C1",
    "C2": "社会实践分数C2",
    "C3": "文体活动分数C3",
    "C4": "志愿服务分数C4",
    "academic": "学术成果名称",
}

SECTION_LIMITS = {
    "B1": 40.0,
    "B2": 100.0,
    "C1": 40.0,
    "C2": 20.0,
    "C3": 30.0,
    "C4": 10.0,
}

TOTAL_LIMITS = {
    "B": 100.0,
}

SECTION_COLUMNS = {
    "B1": {
        "primary": 3,
        "score": 13,
        "required": [(3, "实践创新赛事名称"), (5, "赛事开始时间"), (7, "竞赛类型"), (9, "完成情况"), (11, "得分"), (12, "证明材料")],
    },
    "B2": {
        "primary": 3,
        "score": 14,
        "required": [(3, "实践创新赛事名称"), (4, "赛事开始时间"), (5, "级别"), (7, "名次"), (10, "团队参与系数"), (11, "参与系数"), (12, "证明材料"), (13, "预计得分")],
    },
    "C1": {
        "primary": 3,
        "score": 13,
        "required": [(3, "组织/班号"), (5, "任职开始时间"), (6, "职务"), (9, "正副职"), (10, "得分"), (12, "证明材料")],
    },
    "C2": {
        "primary": 3,
        "score": 14,
        "required": [(3, "实践名称"), (5, "实践开始时间"), (6, "参与系数"), (7, "参与分"), (8, "获奖等级"), (11, "获奖分"), (12, "证明材料"), (13, "参与分+获奖分")],
    },
    "C3": {
        "primary": 3,
        "score": 14,
        "required": [(3, "活动名称"), (5, "活动举办时间"), (6, "参与分"), (7, "团队系数"), (8, "获奖等级"), (11, "获奖分"), (12, "证明材料"), (13, "参与分+获奖分")],
    },
    "C4": {
        "primary": 3,
        "score": 13,
        "required": [(3, "志愿服务活动名称"), (6, "活动时间"), (8, "志愿时长"), (10, "得分"), (12, "证明材料")],
    },
}

TEXT_FILE_TYPES = {".txt", ".docx", ".xlsx", ".xlsm", ".pdf"}
VISUAL_FILE_TYPES = {".jpg", ".jpeg", ".png", ".bmp"}


@dataclass
class Issue:
    student_key: str
    item_code: str
    section: str
    severity: str
    issue_type: str
    message: str
    evidence_file: str = ""
    table_cell: str = ""
    suggestion: str = ""
    review_source: str = "script"
    needs_visual_review: bool = False
    visual_question: str = ""


@dataclass
class TableItem:
    section: str
    index: int
    title: str
    row: int
    score: float | None = None
    proof_status: str = ""
    fields: dict[str, str] = field(default_factory=dict)
    source: str = ""

    @property
    def item_code(self) -> str:
        return f"{self.section}-{self.index}"

    @property
    def table_cell(self) -> str:
        return f"{Path(self.source).name}!C{self.row}" if self.source else f"C{self.row}"


@dataclass
class Table1Data:
    source: Path
    profile: dict[str, str]
    items: list[TableItem]
    totals: dict[str, float | None]

    @property
    def student_key(self) -> str:
        return self.profile.get("student_id") or self.profile.get("name") or self.source.parent.name


@dataclass
class Table2Record:
    source: Path
    row: int
    profile: dict[str, str]
    totals: dict[str, float | None]
    details: dict[str, list[str]]

    @property
    def student_key(self) -> str:
        return self.profile.get("student_id") or self.profile.get("name") or f"row:{self.row}"


@dataclass
class EventEntry:
    sheet: str
    name: str
    department: str = ""
    note: str = ""


@dataclass
class ProofRecord:
    file_path: str
    codes: list[str]
    kind: str
    searchable_text_found: bool
    contains_student_name: bool
    contains_student_id: bool
    likely_large_name_list: bool
    text_excerpt: str = ""


@dataclass
class VisualReviewTask:
    student_key: str
    item_code: str
    section: str
    item_title: str
    evidence_file: str
    reason: str
    visual_question: str
    task_id: str = ""
    evidence_type: str = ""
    review_images: list[str] = field(default_factory=list)


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    if text.lower() == "nan":
        return ""
    return text


def comparable_text(value: Any) -> str:
    text = normalize_text(value).lower().replace("（", "(").replace("）", ")")
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"[，,。;；:：·\-_/()\[\]{}<>《》“”\"'、！!？?]+", "", text)
    return text


def compact_event_name(value: Any) -> str:
    """去掉级别、奖项和届次等填表附加词，提升赛事名单匹配稳定性。"""

    text = comparable_text(value)
    text = re.sub(r"^(19|20)\d{2}年?", "", text)
    text = re.sub(r"(国际级|国家级|省部级|学校级|校级|院级|市级|区级)$", "", text)
    text = re.sub(r"(一等奖|二等奖|三等奖|优秀奖|优秀|参与)$", "", text)
    text = re.sub(r"第\d+届", "", text)
    return text


def normalize_student_id(value: Any) -> str:
    text = normalize_text(value)
    if re.fullmatch(r"\d+\.0+", text):
        return text.split(".", maxsplit=1)[0]
    return text


def to_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = normalize_text(value).replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def cell_text(ws: Worksheet, row: int, col: int) -> str:
    if row < 1 or col < 1 or row > ws.max_row or col > ws.max_column:
        return ""
    return normalize_text(ws.cell(row, col).value)


def excel_col_name(col: int) -> str:
    name = ""
    while col:
        col, rem = divmod(col - 1, 26)
        name = chr(65 + rem) + name
    return name


def add_issue(
    issues: list[Issue],
    *,
    student_key: str,
    item_code: str = "",
    section: str = "",
    severity: str,
    issue_type: str,
    message: str,
    evidence_file: str = "",
    table_cell: str = "",
    suggestion: str = "",
    review_source: str = "script",
    needs_visual_review: bool = False,
    visual_question: str = "",
) -> None:
    issues.append(
        Issue(
            student_key=student_key,
            item_code=item_code,
            section=section,
            severity=severity,
            issue_type=issue_type,
            message=message,
            evidence_file=evidence_file,
            table_cell=table_cell,
            suggestion=suggestion,
            review_source=review_source,
            needs_visual_review=needs_visual_review,
            visual_question=visual_question,
        )
    )


def iter_excel_files(path: Path) -> list[Path]:
    files = [path] if path.is_file() else list(path.rglob("*.xlsx")) + list(path.rglob("*.xlsm"))
    return sorted(file for file in files if not file.name.startswith("~$"))


def find_row_with_keyword(ws: Worksheet, keyword: str) -> int | None:
    target = comparable_text(keyword)
    for row in range(1, ws.max_row + 1):
        values = [cell_text(ws, row, col) for col in range(1, ws.max_column + 1)]
        if target and target in comparable_text(" ".join(values)):
            return row
    return None


def find_last_row_with_keyword(ws: Worksheet, keyword: str) -> int | None:
    target = comparable_text(keyword)
    for row in range(ws.max_row, 0, -1):
        values = [cell_text(ws, row, col) for col in range(1, ws.max_column + 1)]
        if target and target in comparable_text(" ".join(values)):
            return row
    return None


def find_value_by_label(ws: Worksheet, label: str, max_rows: int = 25, max_cols: int = 20) -> str:
    label_norm = comparable_text(label)
    best: tuple[int, int, int] | None = None
    for row in range(1, min(ws.max_row, max_rows) + 1):
        for col in range(1, min(ws.max_column, max_cols) + 1):
            value_norm = comparable_text(ws.cell(row, col).value)
            if not value_norm:
                continue
            score = 2 if value_norm == label_norm else 1 if label_norm in value_norm else 0
            if score and (best is None or score > best[0] or (score == best[0] and row < best[1])):
                best = (score, row, col)
    if best is None:
        return ""

    _, row, col = best
    for step in range(1, 7):
        value = cell_text(ws, row, col + step)
        if value and comparable_text(value) != label_norm:
            return value
    for step in range(1, 4):
        value = cell_text(ws, row + step, col)
        if value:
            return value
    return ""


def is_placeholder_primary(title: str, values: list[str]) -> bool:
    if not title:
        return True
    non_blank = [item for item in values if item and item not in {"0", "0.0"}]
    return bool(re.fullmatch(r"\d+", title) and len(non_blank) <= 1)


def extract_total_from_col(ws: Worksheet, start: int, end: int, col: int) -> float | None:
    values: list[float] = []
    for row in range(max(1, start), min(end, ws.max_row) + 1):
        value = to_number(ws.cell(row, col).value)
        if value is not None:
            values.append(value)
    return max(values) if values else None


def sum_present(values: list[float | None]) -> float | None:
    """只有所有参与求和的值都存在时才返回总和，避免空项误判。"""

    if any(value is None for value in values):
        return None
    return sum(value or 0 for value in values)


def capped_sum_present(values: list[float | None], limit: float) -> float | None:
    """按综测规则计算有总分上限的合计项，例如 B 项最高 100 分。"""

    raw_sum = sum_present(values)
    if raw_sum is None:
        return None
    return min(raw_sum, limit)


def file_sha256(path: Path) -> str:
    """计算文件哈希，用于后续增量审核判断证明材料是否变化。"""

    digest = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def relative_to_folder(path: Path, folder: Path) -> str:
    """生成稳定的相对路径；如果文件不在材料目录内则退回绝对路径。"""

    try:
        return str(path.resolve().relative_to(folder.resolve()))
    except ValueError:
        return str(path.resolve())


def parse_table1_file(path: Path, issues: list[Issue]) -> Table1Data | None:
    try:
        wb = load_workbook(path, data_only=True, read_only=False)
    except Exception as exc:  # noqa: BLE001
        add_issue(issues, student_key=path.parent.name, severity="明显错误", issue_type="表1无法读取", message=f"无法读取表1：{exc}", evidence_file=str(path), suggestion="重新导出为正常 xlsx 文件。")
        return None

    ws = wb["Sheet1"] if "Sheet1" in wb.sheetnames else wb[wb.sheetnames[0]]
    marker_rows: dict[str, int] = {}
    for key, marker in TABLE1_MARKERS.items():
        row = find_row_with_keyword(ws, marker)
        if row is not None:
            marker_rows[key] = row

    missing = [key for key in ("B1", "B2", "C1", "C2", "C3", "C4") if key not in marker_rows]
    if missing:
        add_issue(issues, student_key=path.parent.name, severity="明显错误", issue_type="表1结构异常", message=f"表1缺少模块标记：{', '.join(missing)}", evidence_file=str(path), suggestion="使用最新睿信书院综测表1模板重新填写。")
        return None

    profile = {
        "term": find_value_by_label(ws, "统计学期"),
        "grade": find_value_by_label(ws, "年级"),
        "class_name": find_value_by_label(ws, "班级"),
        "major": find_value_by_label(ws, "专业"),
        "name": find_value_by_label(ws, "姓名"),
        "student_id": normalize_student_id(find_value_by_label(ws, "学号")),
    }
    student_key = profile.get("student_id") or profile.get("name") or path.parent.name
    for field_name, display in [("term", "统计学期"), ("grade", "年级"), ("class_name", "班级"), ("major", "专业"), ("name", "姓名"), ("student_id", "学号")]:
        if not profile.get(field_name):
            add_issue(issues, student_key=student_key, severity="明显错误", issue_type="表1基础信息漏填", message=f"表1基础信息缺少：{display}", evidence_file=str(path), suggestion="补全表1首页基础信息。")

    summary_row = find_last_row_with_keyword(ws, "综合测评S") or find_last_row_with_keyword(ws, "个人签名") or ws.max_row
    ranges = {
        "B1": (marker_rows["B1"] + 1, marker_rows["B2"] - 1),
        "B2": (marker_rows["B2"] + 1, marker_rows.get("academic", marker_rows["C1"]) - 1),
        "C1": (marker_rows["C1"] + 1, marker_rows["C2"] - 1),
        "C2": (marker_rows["C2"] + 1, marker_rows["C3"] - 1),
        "C3": (marker_rows["C3"] + 1, marker_rows["C4"] - 1),
        "C4": (marker_rows["C4"] + 1, summary_row - 1),
    }

    items: list[TableItem] = []
    for section, (start, end) in ranges.items():
        config = SECTION_COLUMNS[section]
        index = 1
        for row in range(max(1, start), min(end, ws.max_row) + 1):
            title = cell_text(ws, row, config["primary"])
            required_values = [cell_text(ws, row, col) for col, _ in config["required"]]
            if is_placeholder_primary(title, required_values):
                continue
            fields = {name: cell_text(ws, row, col) for col, name in config["required"]}
            item = TableItem(section=section, index=index, title=title, row=row, score=to_number(ws.cell(row, config["score"]).value), proof_status=fields.get("证明材料", ""), fields=fields, source=str(path))
            items.append(item)
            for col, field_name in config["required"]:
                if not cell_text(ws, row, col):
                    add_issue(issues, student_key=student_key, item_code=item.item_code, section=section, severity="明显错误", issue_type="表1明细漏填", message=f"{section} 第 {row} 行缺少：{field_name}", evidence_file=str(path), table_cell=f"{excel_col_name(col)}{row}", suggestion="补齐该项目所有必填字段，或删除空白/误填项目行。")
            index += 1

    totals = {
        "B1": extract_total_from_col(ws, ranges["B1"][0], ranges["B1"][1], 13),
        "B2": extract_total_from_col(ws, ranges["B2"][0], ranges["B2"][1], 14),
        "C1": extract_total_from_col(ws, ranges["C1"][0], ranges["C1"][1], 13),
        "C2": extract_total_from_col(ws, ranges["C2"][0], ranges["C2"][1], 14),
        "C3": extract_total_from_col(ws, ranges["C3"][0], ranges["C3"][1], 14),
        "C4": extract_total_from_col(ws, ranges["C4"][0], ranges["C4"][1], 13),
        "B": extract_total_from_col(ws, marker_rows["B2"], marker_rows["C1"], 15),
        "C": extract_total_from_col(ws, marker_rows["C1"], summary_row, 15),
    }
    for section, limit in SECTION_LIMITS.items():
        value = totals.get(section)
        if value is not None and value > limit + 1e-6:
            add_issue(issues, student_key=student_key, section=section, severity="明显错误", issue_type="分数超过上限", message=f"{section} 总分 {value:g} 超过上限 {limit:g}", evidence_file=str(path), suggestion="按综测文件上限重新计算该项总分。")
    for section, limit in TOTAL_LIMITS.items():
        value = totals.get(section)
        if value is not None and value > limit + 1e-6:
            add_issue(issues, student_key=student_key, section=section, severity="明显错误", issue_type="分数超过上限", message=f"{section} 总分 {value:g} 超过上限 {limit:g}", evidence_file=str(path), suggestion="按综测文件上限重新计算该项总分。")

    b_sum = capped_sum_present([totals.get("B1"), totals.get("B2")], TOTAL_LIMITS["B"])
    if b_sum is not None and totals.get("B") is not None and abs((totals["B"] or 0) - b_sum) > 1e-6:
        add_issue(issues, student_key=student_key, section="B", severity="明显错误", issue_type="表1合计分不一致", message=f"B 项总分应为 min(B1+B2, 100)={b_sum:g}，当前为 {totals['B']:g}", evidence_file=str(path), suggestion="检查表1公式是否被破坏，按 B 项最高 100 分重新计算。")
    c_sum = sum_present([totals.get("C1"), totals.get("C2"), totals.get("C3"), totals.get("C4")])
    if c_sum is not None and totals.get("C") is not None and abs((totals["C"] or 0) - c_sum) > 1e-6:
        add_issue(issues, student_key=student_key, section="C", severity="明显错误", issue_type="表1合计分不一致", message=f"C 项总分应为 C1+C2+C3+C4={c_sum:g}，当前为 {totals['C']:g}", evidence_file=str(path), suggestion="检查表1公式是否被破坏，重新计算 C 项总分。")

    return Table1Data(source=path, profile=profile, items=items, totals=totals)


def detect_table2_header(ws: Worksheet) -> int:
    for row in range(1, min(30, ws.max_row) + 1):
        values = [comparable_text(ws.cell(row, col).value) for col in range(1, ws.max_column + 1)]
        if any("姓名" in value for value in values) and any("学号" in value for value in values):
            return row
    raise ValueError("无法识别表2表头行。")


def combined_headers(ws: Worksheet, header_row: int) -> list[str]:
    headers: list[str] = []
    for col in range(1, ws.max_column + 1):
        parts: list[str] = []
        for row in range(max(1, header_row - 2), header_row + 1):
            text = cell_text(ws, row, col)
            if text and text not in parts:
                parts.append(text)
        headers.append(" | ".join(parts))
    return headers


def find_col(headers: list[str], includes: list[str], excludes: list[str] | None = None, used: set[int] | None = None) -> int | None:
    used = used if used is not None else set()
    include_norm = [comparable_text(item) for item in includes]
    exclude_norm = [comparable_text(item) for item in (excludes or [])]
    for index, header in enumerate(headers, start=1):
        if index in used:
            continue
        header_norm = comparable_text(header)
        if all(token in header_norm for token in include_norm) and not any(token in header_norm for token in exclude_norm):
            used.add(index)
            return index
    return None


def extract_numbered_items(text: str) -> list[str]:
    raw = normalize_text(text)
    if not raw:
        return []
    # 只按真正的列表编号拆分，避免把“1.5分”这类小数误拆成“5分”。
    marker = r"(?<![\d.])\d{1,2}\s*(?:[、)]|\.(?!\d))\s*"
    if re.search(marker, raw):
        return [part.strip() for part in re.split(marker, raw) if part.strip()]
    return [raw]


def item_title(detail_text: str) -> str:
    return normalize_text(re.split(r"[，,；;。:\n]", detail_text, maxsplit=1)[0])


def is_template_sample_row(name: str, student_id: str, details: list[str]) -> bool:
    joined = comparable_text(" ".join(details))
    name_norm = comparable_text(name)
    sid_norm = comparable_text(student_id)
    if name_norm in {"示例姓名", "示例"}:
        return True
    if "xxxx" in sid_norm or sid_norm in {"0000000000", "112024xxxx"}:
        return True
    if name_norm == "张三" and any(token in joined for token in ["aaaa", "bbbb", "aaa大赛", "bbb比赛", "示例"]):
        return True
    if not name_norm and not sid_norm and not joined:
        return True
    return False


def parse_table2_file(path: Path, issues: list[Issue]) -> list[Table2Record]:
    try:
        wb = load_workbook(path, data_only=True, read_only=False)
    except Exception as exc:  # noqa: BLE001
        add_issue(issues, student_key=path.parent.name, severity="明显错误", issue_type="表2无法读取", message=f"无法读取表2：{exc}", evidence_file=str(path), suggestion="重新导出为正常 xlsx 文件。")
        return []
    ws = wb["Sheet1"] if "Sheet1" in wb.sheetnames else wb[wb.sheetnames[0]]
    try:
        header_row = detect_table2_header(ws)
    except ValueError as exc:
        add_issue(issues, student_key=path.parent.name, severity="明显错误", issue_type="表2结构异常", message=str(exc), evidence_file=str(path), suggestion="使用睿信书院表2模板重新汇总。")
        return []

    headers = combined_headers(ws, header_row)
    used: set[int] = set()
    cols = {
        "term": find_col(headers, ["统计学期"], used=used),
        "name": find_col(headers, ["姓名"], used=used),
        "student_id": find_col(headers, ["学号"], used=used),
        "grade": find_col(headers, ["书院年级"], used=used),
        "class_name": find_col(headers, ["行政班级"], used=used),
        "advisor": find_col(headers, ["辅导员"], used=used),
        "major": find_col(headers, ["专业"], excludes=["专业大类"], used=used),
        "B1_detail": find_col(headers, ["比赛详情", "活动名称"], used=used),
        "B1": find_col(headers, ["b1总分"], used=used),
        "B2_detail": find_col(headers, ["比赛详情", "赛事名称"], used=used),
        "B2": find_col(headers, ["b2总分"], used=used),
        "B": find_col(headers, ["b项总分"], used=used),
        "C1_detail": find_col(headers, ["社会工作详情"], used=used),
        "C1": find_col(headers, ["c1总分"], used=used),
        "C2_detail": find_col(headers, ["社会实践详情"], used=used),
        "C2": find_col(headers, ["c2总分"], used=used),
        "C3_detail": find_col(headers, ["文体活动详情"], used=used),
        "C3": find_col(headers, ["c3总分"], used=used),
        "C4_detail": find_col(headers, ["志愿服务详情"], used=used),
        "C4": find_col(headers, ["c4总分"], used=used),
        "C": find_col(headers, ["c项总分"], used=used),
    }

    records: list[Table2Record] = []
    seen: dict[str, int] = {}
    for row in range(header_row + 1, ws.max_row + 1):
        name = cell_text(ws, row, cols["name"] or 0)
        student_id = normalize_student_id(cell_text(ws, row, cols["student_id"] or 0))
        raw_details = [cell_text(ws, row, cols.get(f"{section}_detail") or 0) for section in ("B1", "B2", "C1", "C2", "C3", "C4")]
        if is_template_sample_row(name, student_id, raw_details):
            continue
        if not any([name, student_id, *raw_details]):
            continue

        profile = {
            "term": cell_text(ws, row, cols["term"] or 0),
            "name": name,
            "student_id": student_id,
            "grade": cell_text(ws, row, cols["grade"] or 0),
            "class_name": cell_text(ws, row, cols["class_name"] or 0),
            "advisor": cell_text(ws, row, cols["advisor"] or 0),
            "major": cell_text(ws, row, cols["major"] or 0),
        }
        totals = {section: to_number(ws.cell(row, cols[section]).value) if cols.get(section) else None for section in ("B1", "B2", "B", "C1", "C2", "C3", "C4", "C")}
        details = {section: [item_title(item) for item in extract_numbered_items(cell_text(ws, row, cols.get(f"{section}_detail") or 0))] for section in ("B1", "B2", "C1", "C2", "C3", "C4")}
        record = Table2Record(source=path, row=row, profile=profile, totals=totals, details=details)
        key = record.student_key
        if key in seen:
            add_issue(issues, student_key=key, severity="明显错误", issue_type="表2重复记录", message=f"表2存在重复学生记录：第 {seen[key]} 行和第 {row} 行", evidence_file=str(path), table_cell=f"row:{row}", suggestion="删除重复行，只保留该学生一条正式记录。")
        seen[key] = row
        records.append(record)
    return records


def find_table_files(folder: Path) -> tuple[list[Path], list[Path]]:
    excels = iter_excel_files(folder)
    table1 = [path for path in excels if "表1" in path.name]
    table2 = [path for path in excels if "表2" in path.name]
    return table1, table2


def discover_submission_dirs(input_path: Path) -> list[Path]:
    if input_path.is_file():
        return [input_path.parent]
    table1, table2 = find_table_files(input_path)
    if table1 or table2:
        return [input_path]
    candidates = []
    for child in sorted(input_path.iterdir()):
        if child.is_dir():
            c_table1, c_table2 = find_table_files(child)
            if c_table1 or c_table2:
                candidates.append(child)
    return candidates or [input_path]


def project_root_from_script() -> Path:
    current = Path(__file__).resolve()
    for parent in [current, *current.parents]:
        if (parent / "睿信书院B类综测赛事名单").exists():
            return parent
    return current.parents[4]


def load_event_entries(project_root: Path) -> list[EventEntry]:
    event_json = project_root / "睿信书院B类综测赛事名单" / "睿信书院B类综测赛事名单.json"
    if not event_json.exists():
        return []
    payload = json.loads(event_json.read_text(encoding="utf-8"))
    entries: list[EventEntry] = []
    for sheet in payload.get("sheets", []):
        sheet_name = sheet.get("name", "")
        for row in sheet.get("rows", []):
            if len(row) < 2:
                continue
            name = normalize_text(row[1])
            if not name or name in {"赛事", "竞赛", "科创"}:
                continue
            entries.append(EventEntry(sheet=sheet_name, name=name, department=normalize_text(row[2]) if len(row) > 2 else "", note=normalize_text(row[3]) if len(row) > 3 else ""))
    return entries


def best_event_match(title: str, entries: list[EventEntry]) -> tuple[EventEntry | None, float]:
    title_norm = compact_event_name(title)
    if not title_norm:
        return None, 0.0
    best: tuple[EventEntry | None, float] = (None, 0.0)
    for entry in entries:
        entry_norm = compact_event_name(entry.name)
        if not entry_norm:
            continue
        if title_norm == entry_norm:
            return entry, 1.0
        if title_norm in entry_norm or entry_norm in title_norm:
            # 赛事表常含系列赛后缀；较长名称包含较短赛事名时应视为强匹配。
            score = 0.9 if min(len(title_norm), len(entry_norm)) >= 5 else 0.75 * min(len(title_norm), len(entry_norm)) / max(len(title_norm), len(entry_norm))
        else:
            score = SequenceMatcher(None, title_norm, entry_norm).ratio()
        if score > best[1]:
            best = (entry, score)
    return best


def proof_codes_from_path(path: Path) -> list[str]:
    """一份证明可能同时服务多个编号，例如 C1-2&C2-3。"""

    text = path.name.upper()
    codes: list[str] = []
    explicit_matches = list(re.finditer(r"(B[12]|C[1-4])\s*[-_－— ]\s*(\d+)", text))
    for match in explicit_matches:
        code = f"{match.group(1)}-{int(match.group(2))}"
        if code not in codes:
            codes.append(code)
    for match in explicit_matches:
        prefix = match.group(1)[0]
        tail = text[match.end() : match.end() + 24]
        for short in re.finditer(r"[&+,，、]\s*([1-4])\s*[-_－— ]\s*(\d+)", tail):
            section = f"{prefix}{int(short.group(1))}"
            if (prefix == "B" and section not in {"B1", "B2"}) or (prefix == "C" and section not in {"C1", "C2", "C3", "C4"}):
                continue
            code = f"{section}-{int(short.group(2))}"
            if code not in codes:
                codes.append(code)
    return codes


def proof_code_from_path(path: Path) -> str:
    codes = proof_codes_from_path(path)
    return codes[0] if codes else ""


def absolute_path(path: Path) -> Path:
    """统一输出绝对路径，方便后续 agent 直接打开证明材料。"""

    return path.resolve()


def make_task_id(student_key: str, item_code: str, evidence_file: Path) -> str:
    raw = f"{student_key}|{item_code}|{absolute_path(evidence_file)}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    prefix = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{student_key}_{item_code}").strip("_")
    return f"{prefix}_{digest}"


def evidence_type_for_path(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return "pdf"
    if suffix in VISUAL_FILE_TYPES:
        return "image"
    if suffix in TEXT_FILE_TYPES:
        return "searchable_document"
    return "unknown"


def is_table_file(path: Path) -> bool:
    return path.suffix.lower() in {".xlsx", ".xlsm", ".xls"} and ("表1" in path.name or "表2" in path.name)


def is_visual_file(path: Path) -> bool:
    return path.suffix.lower() in VISUAL_FILE_TYPES


def collect_proof_files(folder: Path) -> list[Path]:
    allowed = TEXT_FILE_TYPES | VISUAL_FILE_TYPES
    files = []
    for path in folder.rglob("*"):
        if not path.is_file() or path.name.startswith("~$"):
            continue
        if path.suffix.lower() not in allowed:
            continue
        if is_table_file(path):
            continue
        files.append(absolute_path(path))
    return sorted(files)


def extract_text_from_xlsx(path: Path) -> str:
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        chunks: list[str] = []
        for ws in wb.worksheets:
            for idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                values = [normalize_text(value) for value in row if normalize_text(value)]
                if values:
                    chunks.append(" ".join(values))
                if idx > 300:
                    break
        return "\n".join(chunks)
    finally:
        # Windows 下未关闭只读工作簿会导致临时目录无法删除。
        wb.close()


def extract_text_from_docx(path: Path) -> str:
    try:
        from docx import Document  # type: ignore
    except Exception:
        return ""
    document = Document(path)
    chunks = [para.text for para in document.paragraphs if para.text.strip()]
    for table in document.tables:
        for row in table.rows:
            chunks.append(" ".join(cell.text for cell in row.cells if cell.text.strip()))
    return "\n".join(chunks)


def extract_text_from_pdf(path: Path) -> str:
    chunks: list[str] = []
    try:
        import pdfplumber  # type: ignore

        with pdfplumber.open(path) as pdf:
            for page in pdf.pages[:20]:
                chunks.append(page.extract_text() or "")
    except Exception:
        pass
    text = "\n".join(chunks).strip()
    if text:
        return text

    try:
        import fitz  # type: ignore

        doc = fitz.open(path)
        return "\n".join(doc[page_index].get_text() for page_index in range(min(20, len(doc)))).strip()
    except Exception:
        return ""


def extract_searchable_text(path: Path) -> str:
    suffix = path.suffix.lower()
    try:
        if suffix in {".xlsx", ".xlsm"}:
            return extract_text_from_xlsx(path)
        if suffix == ".docx":
            return extract_text_from_docx(path)
        if suffix == ".pdf":
            return extract_text_from_pdf(path)
        if suffix == ".txt":
            return path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        return f"[文本层读取失败: {exc}]"
    return ""


def contains_identity(text: str, name: str, student_id: str) -> tuple[bool, bool]:
    text_norm = comparable_text(text)
    name_hit = bool(name and comparable_text(name) in text_norm)
    sid_hit = bool(student_id and comparable_text(student_id) in text_norm)
    return name_hit, sid_hit


def likely_large_name_list(text: str) -> bool:
    """用数字学号和中文姓名密度粗略判断是否为多人名单。"""

    id_count = len(re.findall(r"\b\d{8,12}\b", text))
    chinese_name_like = len(re.findall(r"[\u4e00-\u9fff]{2,4}", text))
    return id_count > 10 or chinese_name_like > 40


def text_excerpt(text: str, name: str, student_id: str, max_len: int = 160) -> str:
    if not text:
        return ""
    keys = [key for key in [name, student_id] if key]
    for key in keys:
        pos = text.find(key)
        if pos >= 0:
            start = max(0, pos - max_len // 2)
            return re.sub(r"\s+", " ", text[start : start + max_len]).strip()
    return re.sub(r"\s+", " ", text[:max_len]).strip()


def build_proof_index(folder: Path, table1: Table1Data | None) -> tuple[dict[str, list[Path]], list[ProofRecord]]:
    by_code: dict[str, list[Path]] = {}
    records: list[ProofRecord] = []
    name = table1.profile.get("name", "") if table1 else ""
    student_id = table1.profile.get("student_id", "") if table1 else ""
    for file_path in collect_proof_files(folder):
        codes = proof_codes_from_path(file_path)
        for code in codes:
            by_code.setdefault(code, []).append(file_path)
        text = "" if is_visual_file(file_path) else extract_searchable_text(file_path)
        name_hit, sid_hit = contains_identity(text, name, student_id)
        kind = "visual" if is_visual_file(file_path) or (file_path.suffix.lower() == ".pdf" and not text.strip()) else "searchable_text"
        records.append(
            ProofRecord(
                file_path=str(file_path),
                codes=codes,
                kind=kind,
                searchable_text_found=bool(text.strip()),
                contains_student_name=name_hit,
                contains_student_id=sid_hit,
                likely_large_name_list=likely_large_name_list(text),
                text_excerpt=text_excerpt(text, name, student_id),
            )
        )
    return by_code, records


def proof_record_by_path(records: list[ProofRecord]) -> dict[str, ProofRecord]:
    return {record.file_path: record for record in records}


def make_visual_question(table1: Table1Data, item: TableItem, file_path: Path, reason: str) -> str:
    name = table1.profile.get("name", "")
    student_id = table1.profile.get("student_id", "")
    evidence_path = absolute_path(file_path)
    b_note = ""
    if item.section in {"B1", "B2"}:
        b_note = "B类项目必须先对照本地B类赛事名单；若证书字面“全国/国际/一等奖/二等奖”等与赛事名单口径冲突，以赛事名单和规则摘要为准，不要仅凭证书字面判定综测级别或名次错误。"
    large_list_note = ""
    if "超过10人名单" in reason:
        # 长名单文本命中只能说明“可能存在本人”，不能替代本人位置标记。
        large_list_note = "这是疑似超过10人的多人材料：只有文本层搜到姓名/学号不能判通过；必须看到另附截图、渲染页或原文件中对本人位置有圈出、框选、高亮、箭头等明显标记，否则应列为可能问题。"
    c4_note = ""
    if item.section == "C4":
        c4_note = "C4志愿服务重点核查本人身份、服务项目和服务时长；表1填报时长必须与证明材料一致，证明时长大于或小于表1填报时长都应提示核对修改。"
    c1_note = ""
    if item.section == "C1":
        c1_note = "C1中宿舍长/寝室长证明可对应表1“层长≤10”选项；表1没有单独宿舍长选项时，只要本人、职务和加分建议匹配，不要因“宿舍长”和“层长”字面不同判错。"
    c2_note = ""
    if item.section == "C2":
        c2_note = "C2团队社会实践普通参与项可由结项/成果上报截图加团队队员名单共同支持；结项页显示队长或团长姓名是正常情况，只要本人出现在同一项目团队名单中即可。若填报获奖分，还要核对获奖证书与结项项目名称对应。"
    return (
        f"请直接查看证明材料，判断它是否支持 {item.item_code}「{item.title}」。"
        f"重点看是否出现本人姓名“{name}”或学号“{student_id}”，多人名单中本人位置是否有明显标记，"
        "以及材料中的活动/赛事/职务/志愿时长/获奖等级是否与表1填写一致。"
        f"{b_note}"
        f"{large_list_note}"
        f"{c1_note}"
        f"{c2_note}"
        f"{c4_note}"
        f"触发原因：{reason}。文件：{evidence_path}"
    )


def visual_review_suggestion(task: VisualReviewTask) -> str:
    """根据视觉审核原因给出更具体的填写建议，减少 agent 复核时的漏判和误判。"""

    suggestions: list[str] = []
    if "超过10人名单" in task.reason:
        suggestions.append("若没有另附本人位置截图或原件中没有明显标记，不要判为通过；要求补充本人所在处截图并框选/高亮。")
    if task.section == "C1":
        suggestions.append("宿舍长/寝室长证明可对应表1“层长≤10”选项；重点核对本人、职务和加分建议是否匹配。")
    if task.section == "C2":
        suggestions.append("团队社会实践普通参与项可用结项/成果截图加团队名单共同证明；若填报获奖分，还需核对获奖证书与项目名称。")
    if task.section == "C4":
        suggestions.append("核查本人身份、服务项目和服务时长；表1填报时长必须与证明材料一致，证明多于或少于表1都应提示修改。")
    if not suggestions:
        suggestions.append("由 AI 直接查看原始图片/截图/PDF页面后给出判断。")
    return " ".join(suggestions)


def build_visual_review_queue(table1: Table1Data, proof_by_code: dict[str, list[Path]], proof_records: list[ProofRecord]) -> list[VisualReviewTask]:
    records = proof_record_by_path(proof_records)
    tasks: list[VisualReviewTask] = []
    for item in table1.items:
        for file_path in proof_by_code.get(item.item_code, []):
            record = records.get(str(file_path))
            if record is None:
                continue
            reasons: list[str] = []
            if record.kind == "visual":
                reasons.append("图片/截图或无文本层PDF，需要AI直接看原件")
            if record.likely_large_name_list:
                reasons.append("文本层疑似包含超过10人名单，需要确认是否另附本人位置截图且明显标记")
            if record.searchable_text_found and not (record.contains_student_name or record.contains_student_id):
                reasons.append("文本层未搜索到本人姓名或学号，需要视觉确认")
            if reasons:
                reason = "；".join(reasons)
                evidence_path = absolute_path(file_path)
                tasks.append(
                    VisualReviewTask(
                        student_key=table1.student_key,
                        item_code=item.item_code,
                        section=item.section,
                        item_title=item.title,
                        evidence_file=str(evidence_path),
                        reason=reason,
                        visual_question=make_visual_question(table1, item, evidence_path, reason),
                        task_id=make_task_id(table1.student_key, item.item_code, evidence_path),
                        evidence_type=evidence_type_for_path(evidence_path),
                        review_images=[str(evidence_path)] if evidence_type_for_path(evidence_path) == "image" else [],
                    )
                )
    return tasks


def has_addition_proof_text(records: list[ProofRecord], files: list[Path]) -> bool:
    by_path = proof_record_by_path(records)
    joined = comparable_text(" ".join(by_path.get(str(file), ProofRecord(str(file), [], "", False, False, False, False)).text_excerpt for file in files))
    tokens = ["赛事综测加分证明", "比赛类别", "比赛级别", "负责人", "签字", "公章", "证明部门"]
    return sum(1 for token in tokens if comparable_text(token) in joined) >= 2


def event_entry_is_b_category(match: EventEntry) -> bool:
    """判断赛事名单命中项是否属于 B 类口径，而不是 C3 或不加综测清单。"""

    return match.sheet not in {"目前不加综测", "计入C3文体加分"}


def check_c_item_against_b_event_list(table1: Table1Data, item: TableItem, match: EventEntry, score: float, proof_by_code: dict[str, list[Path]], issues: list[Issue]) -> None:
    """C 类项目也要反查 B 类赛事名单，避免把竞赛误填为文体或实践项目。"""

    if not item.section.startswith("C") or score < 0.65:
        return
    proof_files = proof_by_code.get(item.item_code, [])
    evidence = "; ".join(str(file) for file in proof_files)
    if match.sheet == "目前不加综测":
        add_issue(
            issues,
            student_key=table1.student_key,
            item_code=item.item_code,
            section=item.section,
            severity="明显错误",
            issue_type="赛事不加综测",
            message=f"“{item.title}”匹配到“目前不加综测”名单：{match.name}",
            evidence_file=evidence,
            table_cell=item.table_cell,
            suggestion="删除该项加分，或提供学院/书院明确认定材料。",
        )
        return
    if match.sheet == "计入C3文体加分":
        if item.section != "C3":
            add_issue(
                issues,
                student_key=table1.student_key,
                item_code=item.item_code,
                section=item.section,
                severity="可能错误",
                issue_type="C类项目疑似填错模块",
                message=f"“{item.title}”匹配到赛事名单中的 C3 文体加分项目：{match.name}",
                evidence_file=evidence,
                table_cell=item.table_cell,
                suggestion="核对该项目是否应移至 C3，并按 C3 规则重算。",
                review_source="ai_judgement",
            )
        return
    if event_entry_is_b_category(match):
        add_issue(
            issues,
            student_key=table1.student_key,
            item_code=item.item_code,
            section=item.section,
            severity="明显错误",
            issue_type="C类项目疑似应填B类",
            message=f"“{item.title}”匹配到 B 类赛事名单：{match.name}（{match.sheet}；备注：{match.note or '无'}），不应按 {item.section} 填报。",
            evidence_file=evidence,
            table_cell=item.table_cell,
            suggestion="移至 B1/B2 并按 B 类规则重算；如确需按 C 类计分，应补充书院明确依据。",
            review_source="script",
        )


def event_list_checks(table1: Table1Data, events: list[EventEntry], proof_by_code: dict[str, list[Path]], proof_records: list[ProofRecord], issues: list[Issue]) -> None:
    if not events:
        add_issue(issues, student_key=table1.student_key, severity="较小风险", issue_type="赛事名单缺失", message="未找到本地缓存的睿信书院B类综测赛事名单。", suggestion="确认项目根目录存在“睿信书院B类综测赛事名单/睿信书院B类综测赛事名单.json”。")
        return

    for item in table1.items:
        c_match, c_score = best_event_match(item.title, events)
        if c_match is not None:
            check_c_item_against_b_event_list(table1, item, c_match, c_score, proof_by_code, issues)
        if item.section not in {"B1", "B2"}:
            continue
        match, score = c_match, c_score
        proof_files = proof_by_code.get(item.item_code, [])
        evidence = "; ".join(str(file) for file in proof_files)
        if match and score >= 0.55:
            if match.sheet == "目前不加综测":
                add_issue(issues, student_key=table1.student_key, item_code=item.item_code, section=item.section, severity="明显错误", issue_type="赛事不加综测", message=f"“{item.title}”匹配到“目前不加综测”名单：{match.name}", evidence_file=evidence, table_cell=item.table_cell, suggestion="删除该项加分，或提供学院/书院明确认定材料。")
            elif match.sheet == "计入C3文体加分":
                add_issue(issues, student_key=table1.student_key, item_code=item.item_code, section=item.section, severity="可能错误", issue_type="赛事疑似填错模块", message=f"“{item.title}”更像 C3 文体项目：{match.name}", evidence_file=evidence, table_cell=item.table_cell, suggestion="核对该项目应填 B 类还是 C3，必要时移动到正确模块并重算分数。", review_source="ai_judgement")
            check_b2_level(item, match, evidence, issues, table1.student_key)
            continue

        if not has_addition_proof_text(proof_records, proof_files):
            add_issue(issues, student_key=table1.student_key, item_code=item.item_code, section=item.section, severity="可能错误", issue_type="赛事未在B类名单中", message=f"“{item.title}”未可靠匹配到 B 类赛事名单，且可搜索文本中未发现完整赛事综测加分证明要素。", evidence_file=evidence, table_cell=item.table_cell, suggestion="补充赛事综测加分证明；若证明是图片，请在视觉审核中确认类别/级别建议、负责人签字和公章。", review_source="ai_judgement", needs_visual_review=True, visual_question=f"请查看 {item.item_code} 的证明材料，判断是否有赛事综测加分证明、比赛类别/级别建议、负责人签字和公章。")


def check_b2_level(item: TableItem, match: EventEntry, evidence: str, issues: list[Issue], student_key: str) -> None:
    if item.section != "B2":
        return
    level = item.fields.get("级别", "")
    expected_levels = [level_name for level_name in ["国际级", "国家级", "省部级", "学校级", "校级", "院级"] if level_name in (match.note + match.department + match.name)]
    if not expected_levels or not level:
        return
    if not any(comparable_text(expected) in comparable_text(level) for expected in expected_levels):
        add_issue(issues, student_key=student_key, item_code=item.item_code, section=item.section, severity="可能错误", issue_type="B2赛事级别疑似不一致", message=f"“{item.title}”表1级别为“{level}”，赛事名单备注/证明部门提示可能为：{'/'.join(expected_levels)}。", evidence_file=evidence, table_cell=item.table_cell, suggestion="人工核对证书或赛事名单备注；只要级别输入正确，后续分数由表格自动生成，无需重复核分。", review_source="ai_judgement")


def compare_lists(left: list[str], right: list[str]) -> tuple[list[str], list[str]]:
    right_used: set[int] = set()
    missing: list[str] = []
    for item in left:
        item_norm = comparable_text(item)
        best_idx = None
        best_score = 0.0
        for idx, other in enumerate(right):
            if idx in right_used:
                continue
            other_norm = comparable_text(other)
            score = 1.0 if item_norm == other_norm else SequenceMatcher(None, item_norm, other_norm).ratio()
            if item_norm and other_norm and (item_norm in other_norm or other_norm in item_norm):
                score = max(score, 0.85)
            if score > best_score:
                best_score = score
                best_idx = idx
        if best_idx is not None and best_score >= 0.45:
            right_used.add(best_idx)
        else:
            missing.append(item)
    extra = [item for idx, item in enumerate(right) if idx not in right_used]
    return missing, extra


def compare_table1_table2(table1: Table1Data, table2_records: list[Table2Record], issues: list[Issue]) -> None:
    if not table2_records:
        add_issue(issues, student_key=table1.student_key, severity="较小风险", issue_type="未提交表2", message="未找到可审核的表2正式记录；应使用表1生成参考表2。", evidence_file=str(table1.source.parent), suggestion="用 zongce-table2-generator 生成参考表2，不直接判错。")
        return

    target = None
    for record in table2_records:
        if table1.profile.get("student_id") and record.profile.get("student_id") == table1.profile.get("student_id"):
            target = record
            break
    target = target or table2_records[0]

    for field_name, display in [("term", "统计学期"), ("name", "姓名"), ("student_id", "学号"), ("grade", "年级"), ("class_name", "班级"), ("major", "专业")]:
        left = table1.profile.get(field_name, "")
        right = target.profile.get(field_name, "")
        if field_name == "student_id":
            left = normalize_student_id(left)
            right = normalize_student_id(right)
        if comparable_text(left) != comparable_text(right):
            add_issue(issues, student_key=table1.student_key, severity="明显错误", issue_type="表1表2基础信息不一致", message=f"{display} 不一致：表1='{left}'，表2='{right}'", evidence_file=f"{table1.source}; {target.source}", table_cell=f"表2 row:{target.row}", suggestion="以表1和学籍信息为准修正表2。")

    for section in ("B1", "B2", "C1", "C2", "C3", "C4"):
        left_score = table1.totals.get(section)
        right_score = target.totals.get(section)
        if left_score is not None and right_score is not None and abs(left_score - right_score) > 1e-6:
            add_issue(issues, student_key=table1.student_key, section=section, severity="可能错误", issue_type="表1表2分数差异", message=f"{section} 总分不同：表1={left_score:g}，表2={right_score:g}", evidence_file=f"{table1.source}; {target.source}", table_cell=f"表2 row:{target.row}", suggestion="先用表1生成参考表2，再由 AI 判断该差异是否可忽略。", review_source="ai_judgement")

        left_items = [item.title for item in table1.items if item.section == section]
        right_items = target.details.get(section, [])
        missing, extra = compare_lists(left_items, right_items)
        if missing or extra:
            parts = []
            if missing:
                parts.append("表2缺少：" + "、".join(missing[:5]))
            if extra:
                parts.append("表2多填：" + "、".join(extra[:5]))
            add_issue(issues, student_key=table1.student_key, section=section, severity="可能错误", issue_type="表1表2明细差异", message=f"{section} 明细不同；{'；'.join(parts)}", evidence_file=f"{table1.source}; {target.source}", table_cell=f"表2 row:{target.row}", suggestion="用生成表2作为参考，人工判断差异是否可忽略。", review_source="ai_judgement")


def folder_naming_checks(folder: Path, table1: Table1Data | None, proof_files: list[Path], issues: list[Issue]) -> None:
    student_key = table1.student_key if table1 else folder.name
    if table1:
        name = table1.profile.get("name", "")
        sid = table1.profile.get("student_id", "")
        folder_norm = comparable_text(folder.name)
        if name and comparable_text(name) not in folder_norm:
            add_issue(issues, student_key=student_key, severity="较小风险", issue_type="文件夹命名风险", message="提交文件夹名称未包含表1姓名。", evidence_file=str(folder), suggestion="建议按“姓名+学号”或“姓名+学号+证明材料”命名。")
        if sid and comparable_text(sid) not in folder_norm:
            add_issue(issues, student_key=student_key, severity="较小风险", issue_type="文件夹命名风险", message="提交文件夹名称未包含表1学号。", evidence_file=str(folder), suggestion="建议按“姓名+学号”或“姓名+学号+证明材料”命名。")

    for file_path in proof_files:
        if not proof_code_from_path(file_path):
            add_issue(issues, student_key=student_key, severity="较小风险", issue_type="证明材料命名不规范", message=f"证明材料未按 B1-1/C4-1 等编号命名：{file_path.name}", evidence_file=str(file_path), suggestion="按表1项目顺序重命名证明材料，便于自动和人工复核。")


def proof_existence_checks(table1: Table1Data, proof_by_code: dict[str, list[Path]], issues: list[Issue]) -> None:
    for item in table1.items:
        if item.item_code not in proof_by_code:
            add_issue(issues, student_key=table1.student_key, item_code=item.item_code, section=item.section, severity="可能错误", issue_type="证明材料缺失或命名不规范", message=f"{item.item_code} 未找到按编号命名的证明材料。", table_cell=item.table_cell, suggestion=f"补充或重命名证明材料为 {item.item_code}，并确保能对应“{item.title}”。")


def table_item_manifest(item: TableItem) -> dict[str, Any]:
    return {
        "item_code": item.item_code,
        "section": item.section,
        "index": item.index,
        "title": item.title,
        "row": item.row,
        "score": item.score,
        "proof_status": item.proof_status,
        "fields": item.fields,
        "table_cell": item.table_cell,
    }


def table2_record_manifest(record: Table2Record) -> dict[str, Any]:
    return {
        "student_key": record.student_key,
        "source": str(record.source.resolve()),
        "row": record.row,
        "profile": record.profile,
        "totals": record.totals,
        "details": record.details,
    }


def proof_manifest(record: ProofRecord, folder: Path) -> dict[str, Any]:
    path = Path(record.file_path)
    stat = path.stat() if path.exists() else None
    return {
        "relative_path": relative_to_folder(path, folder),
        "file_path": str(path.resolve()),
        "codes": record.codes,
        "kind": record.kind,
        "suffix": path.suffix.lower(),
        "size": stat.st_size if stat else None,
        "sha256": file_sha256(path) if path.exists() else "",
        "searchable_text_found": record.searchable_text_found,
        "contains_student_name": record.contains_student_name,
        "contains_student_id": record.contains_student_id,
        "likely_large_name_list": record.likely_large_name_list,
    }


def build_submission_manifest(folder: Path, table1: Table1Data | None, table2_records: list[Table2Record], proof_records: list[ProofRecord]) -> dict[str, Any]:
    """保存本次提交快照，供下一次增量审核直接对比。"""

    student_key = table1.student_key if table1 else folder.name
    return {
        "schema_version": 1,
        "student_key": student_key,
        "source_folder": str(folder.resolve()),
        "profile": table1.profile if table1 else {},
        "totals": table1.totals if table1 else {},
        "table1_file": str(table1.source.resolve()) if table1 else "",
        "table1_items": [table_item_manifest(item) for item in table1.items] if table1 else [],
        "table2_records": [table2_record_manifest(record) for record in table2_records],
        "proof_files": [proof_manifest(record, folder) for record in proof_records],
    }


def audit_folder(folder: Path, events: list[EventEntry]) -> tuple[list[Issue], list[ProofRecord], list[VisualReviewTask], dict[str, Any]]:
    issues: list[Issue] = []
    table1_files, table2_files = find_table_files(folder)
    if not table1_files:
        add_issue(issues, student_key=folder.name, severity="明显错误", issue_type="缺少表1", message="未找到表1文件。", evidence_file=str(folder), suggestion="补充个人表1。")
    if not table2_files:
        add_issue(issues, student_key=folder.name, severity="较小风险", issue_type="未提交表2", message="未找到表2文件。", evidence_file=str(folder), suggestion="用表1生成参考表2，不直接判错。")

    table1 = parse_table1_file(table1_files[0], issues) if table1_files else None
    table2_records = parse_table2_file(table2_files[0], issues) if table2_files else []
    proof_files = collect_proof_files(folder)
    folder_naming_checks(folder, table1, proof_files, issues)
    proof_by_code, proof_records = build_proof_index(folder, table1)
    visual_tasks: list[VisualReviewTask] = []

    if table1:
        compare_table1_table2(table1, table2_records, issues)
        event_list_checks(table1, events, proof_by_code, proof_records, issues)
        proof_existence_checks(table1, proof_by_code, issues)
        visual_tasks = build_visual_review_queue(table1, proof_by_code, proof_records)
        for task in visual_tasks:
            add_issue(issues, student_key=task.student_key, item_code=task.item_code, section=task.section, severity="较小风险", issue_type="需要AI视觉审核", message=task.reason, evidence_file=task.evidence_file, suggestion=visual_review_suggestion(task), review_source="ai_visual", needs_visual_review=True, visual_question=task.visual_question)

    manifest = build_submission_manifest(folder, table1, table2_records, proof_records)
    return issues, proof_records, visual_tasks, manifest


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def write_visual_queue_md(path: Path, tasks: list[VisualReviewTask]) -> None:
    lines = ["# AI 视觉审核队列", ""]
    if not tasks:
        lines.append("无需要 AI 直接查看的证明材料。")
    for idx, task in enumerate(tasks, start=1):
        lines.append(f"{idx}. {task.student_key} {task.item_code} {task.item_title}")
        lines.append(f"   - 任务ID：{task.task_id}")
        lines.append(f"   - 文件：{task.evidence_file}")
        lines.append(f"   - 类型：{task.evidence_type or 'unknown'}")
        if task.review_images:
            lines.append("   - 可直接查看图片：")
            for image_path in task.review_images:
                lines.append(f"     - {image_path}")
        lines.append(f"   - 原因：{task.reason}")
        lines.append(f"   - 问题：{task.visual_question}")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_visual_findings_template(path: Path, tasks: list[VisualReviewTask]) -> None:
    rows = []
    for task in tasks:
        rows.append(
            {
                "task_id": task.task_id,
                "student_key": task.student_key,
                "item_code": task.item_code,
                "section": task.section,
                "evidence_file": task.evidence_file,
                "visual_result": "",
                "severity": "",
                "conclusion": "",
                "confidence": "",
                "suggestion": "",
            }
        )
    write_csv(path, rows, VISUAL_FINDING_FIELDS)


def submission_manifest_payload(manifests: list[dict[str, Any]]) -> dict[str, Any]:
    if len(manifests) == 1:
        return manifests[0]
    return {"schema_version": 1, "submissions": manifests}


def write_outputs(output_dir: Path, issues: list[Issue], proof_records: list[ProofRecord], visual_tasks: list[VisualReviewTask], audited_dirs: list[Path], rules_path: Path | None, submission_manifests: list[dict[str, Any]]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    issue_rows = [asdict(issue) for issue in issues]
    write_csv(output_dir / "issues.csv", issue_rows, ISSUE_FIELDS)
    write_csv(output_dir / "table_findings.csv", [row for row in issue_rows if row.get("review_source") == "script"], ISSUE_FIELDS)

    (output_dir / "proof_index.json").write_text(json.dumps([asdict(record) for record in proof_records], ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "visual_review_queue.json").write_text(json.dumps([asdict(task) for task in visual_tasks], ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "submission_manifest.json").write_text(json.dumps(submission_manifest_payload(submission_manifests), ensure_ascii=False, indent=2), encoding="utf-8")
    write_visual_queue_md(output_dir / "visual_review_queue.md", visual_tasks)
    write_visual_findings_template(output_dir / "visual_findings_template.csv", visual_tasks)

    counts: dict[str, int] = {}
    for issue in issues:
        counts[issue.severity] = counts.get(issue.severity, 0) + 1
    lines = [
        "# 综测材料审核准备报告",
        "",
        f"- 审核目录数：{len(audited_dirs)}",
        f"- 问题/待审项总数：{len(issues)}",
        f"- 明显错误：{counts.get('明显错误', 0)}",
        f"- 可能错误：{counts.get('可能错误', 0)}",
        f"- 较小风险：{counts.get('较小风险', 0)}",
        f"- AI视觉审核项：{len(visual_tasks)}",
        f"- 规则摘要：{rules_path if rules_path else '未找到'}",
        "",
        "## 审核目录",
        "",
    ]
    lines.extend(f"- {path}" for path in audited_dirs)
    lines.extend(["", "## 问题明细", ""])
    if not issues:
        lines.append("未发现脚本可确定问题，也没有待视觉审核项。")
    else:
        severity_order = {"明显错误": 0, "可能错误": 1, "较小风险": 2}
        for idx, issue in enumerate(sorted(issues, key=lambda item: (severity_order.get(item.severity, 9), item.student_key, item.section, item.item_code)), start=1):
            lines.append(f"{idx}. [{issue.severity}] {issue.student_key} {issue.item_code or issue.section or '-'}：{issue.message}")
            if issue.evidence_file:
                lines.append(f"   - 证据：{issue.evidence_file}")
            if issue.table_cell:
                lines.append(f"   - 表格位置：{issue.table_cell}")
            if issue.needs_visual_review and issue.visual_question:
                lines.append(f"   - 视觉审核问题：{issue.visual_question}")
            if issue.suggestion:
                lines.append(f"   - 建议：{issue.suggestion}")
    (output_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")


def default_rules_path() -> Path | None:
    path = Path(__file__).resolve().parents[1] / "references" / "rules_summary.md"
    return path if path.exists() else None


def main() -> None:
    parser = argparse.ArgumentParser(description="准备综测材料审核证据和 AI 视觉审核队列。")
    parser.add_argument("--input", required=True, help="学生材料文件夹或班级材料文件夹。")
    parser.add_argument("--output", required=True, help="审核输出目录。")
    parser.add_argument("--events", default=None, help="可选：B类赛事名单 JSON 路径。")
    parser.add_argument("--rules", default=None, help="可选：规则摘要 Markdown 路径。")
    args = parser.parse_args()

    input_path = Path(args.input)
    output_dir = Path(args.output)
    project_root = project_root_from_script()
    if args.events:
        event_payload = json.loads(Path(args.events).read_text(encoding="utf-8"))
        events = [
            EventEntry(sheet=sheet.get("name", ""), name=normalize_text(row[1]), department=normalize_text(row[2]) if len(row) > 2 else "", note=normalize_text(row[3]) if len(row) > 3 else "")
            for sheet in event_payload.get("sheets", [])
            for row in sheet.get("rows", [])
            if len(row) >= 2 and normalize_text(row[1]) and normalize_text(row[1]) != "赛事"
        ]
    else:
        events = load_event_entries(project_root)

    audited_dirs = discover_submission_dirs(input_path)
    all_issues: list[Issue] = []
    all_proof_records: list[ProofRecord] = []
    all_visual_tasks: list[VisualReviewTask] = []
    all_submission_manifests: list[dict[str, Any]] = []
    rules_path = Path(args.rules) if args.rules else default_rules_path()
    if rules_path is None or not rules_path.exists():
        add_issue(all_issues, student_key=str(input_path), severity="较小风险", issue_type="规则摘要缺失", message="未找到 rules_summary.md，本次仅使用脚本内置规则。", suggestion="先运行 zongce-rules-refresh 生成本学期规则摘要。")

    for folder in audited_dirs:
        issues, proof_records, visual_tasks, manifest = audit_folder(folder, events)
        all_issues.extend(issues)
        all_proof_records.extend(proof_records)
        all_visual_tasks.extend(visual_tasks)
        all_submission_manifests.append(manifest)

    write_outputs(output_dir, all_issues, all_proof_records, all_visual_tasks, audited_dirs, rules_path, all_submission_manifests)
    print(f"审核目录数: {len(audited_dirs)}")
    print(f"问题/待审项总数: {len(all_issues)}")
    print(f"AI视觉审核项: {len(all_visual_tasks)}")
    print(f"报告: {output_dir / 'report.md'}")
    print(f"CSV: {output_dir / 'issues.csv'}")


if __name__ == "__main__":
    main()
