from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook

from .factories import build_table1, build_table2_template
from zongce_fill_table2.table1_completeness import check_table1_completeness
from zongce_fill_table2.table1_reader import parse_table1_source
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

    workbook = load_workbook(output, data_only=True)
    worksheet = workbook["Sheet1"]
    assert worksheet.cell(5, 1).value == 1
    assert worksheet.cell(5, 3).value == "测试甲"
    assert worksheet.cell(5, 4).value == "900000001"
    assert worksheet.cell(5, 9).value == "1、测试赛事，2025年9月，校级，已完成，证明.pdf，2分"
    assert worksheet.cell(5, 10).value == 2
    assert worksheet.cell(5, 13).value == 2
    assert worksheet.cell(5, 24).value == 0
    assert workbook["Sheet3"].cell(2, 4).value == "2025-2026-1"
