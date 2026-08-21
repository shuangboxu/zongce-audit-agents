from __future__ import annotations

import json
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.views import Selection


TABLE2_HEADERS = [
    "序号",
    "统计学期",
    "姓名",
    "学号",
    "书院年级",
    "行政班级",
    "辅导员",
    "专业",
    "比赛详情活动名称",
    "B1总分",
    "比赛详情赛事名称",
    "B2总分",
    "B项总分",
    "社会工作详情",
    "C1总分",
    "社会实践详情",
    "C2总分",
    "文体活动详情",
    "C3总分",
    "志愿服务详情",
    "C4总分",
    "C项总分",
]


def build_table1(path: Path) -> Path:
    """创建无个人信息的最小表1，用于解析与完整性回归测试。"""
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Sheet1"

    profile = [
        ("统计学期", "2025-2026-1"),
        ("年级", "2025级"),
        ("班级", "测试班"),
        ("专业", "测试专业"),
        ("姓名", "测试甲"),
        ("学号", "900000001"),
    ]
    for row, (label, value) in enumerate(profile, start=1):
        worksheet.cell(row, 1).value = label
        worksheet.cell(row, 2).value = value

    # 各模块按真实解析器的列索引预留，B1 放入一条完整的脱敏记录。
    sections = [
        "实践创新参与分B1",
        "创新成果分B2",
        "社会工作表现分数C1",
        "社会实践分数C2",
        "文体活动分数C3",
        "志愿服务分数C4",
    ]
    for index, marker in enumerate(sections):
        row = 10 + index * 2
        worksheet.cell(row, 1).value = marker

    b1_row = 11
    worksheet.cell(b1_row, 3).value = "测试赛事"
    worksheet.cell(b1_row, 5).value = "2025-09-01"
    worksheet.cell(b1_row, 7).value = "校级"
    worksheet.cell(b1_row, 9).value = "已完成"
    worksheet.cell(b1_row, 11).value = 2
    worksheet.cell(b1_row, 12).value = "证明.pdf"
    worksheet.cell(b1_row, 13).value = 2
    worksheet.cell(b1_row, 15).value = 2

    # 空模块在真实表单中由公式显示为 0；显式写入以覆盖正常完成表单。
    worksheet.cell(13, 14).value = 0
    worksheet.cell(13, 15).value = 2
    worksheet.cell(15, 13).value = 0
    worksheet.cell(15, 15).value = 0
    worksheet.cell(17, 14).value = 0
    worksheet.cell(17, 15).value = 0
    worksheet.cell(19, 14).value = 0
    worksheet.cell(19, 15).value = 0
    worksheet.cell(21, 13).value = 0
    worksheet.cell(21, 15).value = 0
    worksheet.cell(22, 1).value = "综合测评S"

    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path


def build_table2_template(path: Path) -> Path:
    """创建与表2读写器字段映射一致的脱敏模板。"""
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Sheet1"
    for column, header in enumerate(TABLE2_HEADERS, start=1):
        worksheet.cell(3, column).value = header
    worksheet.cell(4, 1).value = "示例"
    worksheet.cell(4, 3).value = "示例姓名"
    worksheet.cell(4, 22).value = "=SUM(O4,Q4,S4,U4)"
    worksheet.cell(5, 22).value = "=SUM(O5,Q5,S5,U5)"
    worksheet.freeze_panes = "A4"
    worksheet.sheet_view.pane.topLeftCell = "A29"
    worksheet.sheet_view.selection = [Selection(pane="bottomLeft", activeCell="H30", sqref="H30")]

    sheet3 = workbook.create_sheet("Sheet3")
    sheet3.cell(1, 1).value = "睿信行政班级"
    sheet3.cell(1, 2).value = "辅导员"
    sheet3.cell(1, 3).value = "专业"
    sheet3.cell(1, 4).value = "统计学期"
    sheet3.cell(2, 1).value = "测试班"
    sheet3.cell(2, 2).value = "测试辅导员"
    sheet3.cell(2, 3).value = "测试专业"

    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path


def build_b_event_catalog(path: Path) -> Path:
    """Create a small deidentified catalog covering B, C3 and no-credit decisions."""

    payload = {
        "title": "测试赛事名单",
        "extracted_at": "2026-01-01T00:00:00+08:00",
        "sheets": [
            {
                "name": "固定赛事",
                "rows": [
                    ["1", "全国大学生数学竞赛", "竞赛", "国家级"],
                    ["2", "全国大学生创新实践赛", "科创", "按证明材料认定"],
                    ["3", "冲突级别赛事", "竞赛", "国家级"],
                    ["4", "冲突级别赛事", "竞赛", "省部级"],
                    ["5", "<text#48>", "竞赛", ""],
                ],
            },
            {"name": "计入C3文体加分", "rows": [["1", "校园文化艺术赛事"]]},
            {"name": "目前不加综测", "rows": [["1", "测试训练营"]]},
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def build_event_table1(
    path: Path,
    title: str = "2025年全国大学生数学竞赛",
    *,
    formula_scores: bool = True,
) -> Path:
    """Add paired B1/B2 rows and formula-bearing C3 cells to the minimal Table1."""

    build_table1(path)
    workbook = load_workbook(path)
    worksheet = workbook["Sheet1"]
    worksheet["C11"] = title
    worksheet["E11"] = "2025-09-01"
    worksheet["G11"] = "科创活动（10分/次）"
    worksheet["I11"] = "已完成"
    worksheet["K11"] = "=2" if formula_scores else 2
    worksheet["L11"] = "B1证明.pdf"
    worksheet["M11"] = "=K11"

    worksheet["C13"] = title
    worksheet["D13"] = "2025-09-01"
    worksheet["E13"] = "省部级"
    worksheet["G13"] = "一等奖"
    worksheet["J13"] = 1
    worksheet["K13"] = 1
    worksheet["L13"] = "B2证明.pdf"
    worksheet["M13"] = "=5" if formula_scores else 5
    worksheet["N13"] = "=M13"

    for coordinate, formula in {
        "G19": "=1",
        "J19": "=0",
        "K19": "=0",
        "M19": "=F19+K19",
        "N19": "=M19",
    }.items():
        worksheet[coordinate] = formula
    workbook.save(path)
    return path
