from __future__ import annotations

from pathlib import Path

from zongce_audit.auditor import run_audit
from zongce_audit.config import load_config
from zongce_audit.parsers.table1_parser import parse_table1_source
from zongce_audit.parsers.table2_parser import parse_table2_file


def test_sample_raw_can_be_parsed() -> None:
    raw_dir = Path("raw")
    if not raw_dir.exists():
        return

    files = sorted(raw_dir.glob("*.xlsx"))
    if len(files) < 2:
        return

    table2_file = files[1]
    config = load_config()

    table1_records, table1_issues = parse_table1_source(raw_dir, config)
    table2_records, table2_issues = parse_table2_file(table2_file, config)
    issues = run_audit(table1_records, table2_records, config)

    assert len(table2_records) >= 1
    assert len(table1_records) >= 1
    assert isinstance(table1_issues, list)
    assert isinstance(table2_issues, list)
    assert isinstance(issues, list)
