from __future__ import annotations

from pathlib import Path

from .factories import build_table1, build_table2_template
from zongce_audit.auditor import run_audit
from zongce_audit.config import load_config
from zongce_audit.parsers.table1_parser import parse_table1_source
from zongce_audit.parsers.table2_parser import parse_table2_file
from zongce_fill_table2.table1_reader import parse_table1_source as parse_fill_records
from zongce_fill_table2.template_writer import fill_template_with_records


def test_deidentified_table1_and_generated_table2_have_no_audit_differences(tmp_path: Path) -> None:
    """回归审核链路，确保表1解析结果可与生成的表2相互匹配。"""
    table1 = build_table1(tmp_path / "valid-table1.xlsx")
    template = build_table2_template(tmp_path / "table2-template.xlsx")
    table2 = tmp_path / "generated-table2.xlsx"
    config = load_config()

    fill_records, fill_logs = parse_fill_records(table1)
    assert fill_logs == []
    fill_template_with_records(template_path=template, output_path=table2, records=fill_records)

    table1_records, table1_issues = parse_table1_source(table1, config)
    table2_records, table2_issues = parse_table2_file(table2, config)
    issues = run_audit(table1_records, table2_records, config)

    assert len(table1_records) == 1
    assert len(table2_records) == 1
    assert table1_issues == []
    assert table2_issues == []
    assert issues == []
