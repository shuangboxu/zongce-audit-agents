from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook

from .factories import build_table1, build_table2_template
from zongce_fill_table2.table1_completeness import check_table1_completeness
from zongce_fill_table2.table1_reader import parse_table1_source
from zongce_fill_table2.table1_repair import patch_workbook_cell
from zongce_fill_table2.template_writer import fill_template_with_records


def test_table1_can_fill_deidentified_table2_template(tmp_path: Path) -> None:
    """回归解析、完整性检查与模板写入，测试不读取本地学生材料。"""
    table1 = build_table1(tmp_path / "valid-table1.xlsx")
    template = build_table2_template(tmp_path / "table2-template.xlsx")
    output = tmp_path / "generated-table2.xlsx"

    assert check_table1_completeness(table1) == []

    records, logs = parse_table1_source(table1)
    assert logs == []
    assert len(records) == 1
    assert records[0].name == "测试甲"
    assert records[0].b1_detail == "1、测试赛事，2025年9月，校级，已完成，证明.pdf，2分"
    assert records[0].b_total == 2
    assert records[0].c_total == 0

    fill_template_with_records(template_path=template, output_path=output, records=records)

    workbook = load_workbook(output, data_only=False)
    worksheet = workbook["Sheet1"]
    assert worksheet.cell(4, 1).value == 1
    assert worksheet.cell(4, 3).value == "测试甲"
    assert worksheet.cell(4, 4).value == "900000001"
    assert worksheet.cell(4, 9).value == "1、测试赛事，2025年9月，校级，已完成，证明.pdf，2分"
    assert worksheet.cell(4, 10).value == 2
    assert worksheet.cell(4, 13).value == 2
    assert worksheet.cell(4, 22).value == "=SUM(O4,Q4,S4,U4)"
    assert worksheet.cell(5, 22).value == "=SUM(O5,Q5,S5,U5)"
    assert all(worksheet.cell(4, column).value != "示例" for column in range(1, worksheet.max_column + 1))
    assert workbook.active.title == "Sheet1"
    assert worksheet.sheet_view.pane.topLeftCell == "A4"
    assert [(selection.activeCell, selection.sqref) for selection in worksheet.sheet_view.selection] == [("A4", "A4")]
    assert workbook["Sheet3"].cell(2, 4).value == "2025-2026-1"


def test_partial_row_is_checked_when_primary_name_is_missing(tmp_path: Path) -> None:
    table1 = build_table1(tmp_path / "partial-row-table1.xlsx")
    workbook = load_workbook(table1)
    worksheet = workbook["Sheet1"]
    worksheet.cell(19, 6).value = 3
    worksheet.cell(19, 7).value = "团队队长/系数1"
    worksheet.cell(19, 8).value = "校级一等奖"
    worksheet.cell(19, 12).value = "证明.pdf"
    workbook.save(table1)

    issues = check_table1_completeness(table1)

    assert "C3文体活动 第19行缺少：活动名称" in issues
    assert "C3文体活动 第19行缺少：活动举办时间" in issues


def test_required_value_in_merged_anchor_is_not_reported_missing(tmp_path: Path) -> None:
    table1 = build_table1(tmp_path / "merged-field-table1.xlsx")
    workbook = load_workbook(table1)
    worksheet = workbook["Sheet1"]
    worksheet["B11"] = worksheet["C11"].value
    worksheet["C11"] = None
    worksheet.merge_cells("B11:C11")
    workbook.save(table1)

    assert check_table1_completeness(table1) == []


def test_patching_empty_merged_anchor_preserves_neighboring_cells(tmp_path: Path) -> None:
    table1 = build_table1(tmp_path / "merged-patch-table1.xlsx")
    workbook = load_workbook(table1)
    worksheet = workbook["Sheet1"]
    worksheet["C11"] = None
    worksheet.merge_cells("C11:D11")
    workbook.save(table1)

    patch_workbook_cell(table1, "Sheet1", "C11", "补充后的赛事", "text")

    repaired = load_workbook(table1, data_only=False)["Sheet1"]
    assert repaired["C11"].value == "补充后的赛事"
    assert repaired["E11"].value == "2025-09-01"
    assert repaired["G11"].value == "校级"
    assert repaired["I11"].value == "已完成"
    assert repaired["K11"].value == 2
    assert repaired["L11"].value == "证明.pdf"
