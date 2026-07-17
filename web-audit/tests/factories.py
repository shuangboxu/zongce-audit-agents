from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook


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
    "占位列",
    "占位列2",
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
