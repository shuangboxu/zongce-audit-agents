from __future__ import annotations

from pathlib import Path

from zongce_fill_table2.table1_reader import parse_table1_source
from zongce_fill_table2.template_writer import fill_template_with_records


def test_fill_table2_smoke() -> None:
    raw = Path("raw")
    if not raw.exists():
        return

    template_candidates = sorted(raw.glob("*表2*.xlsx"))
    if not template_candidates:
        return

    records, _logs = parse_table1_source(raw)
    if not records:
        return

    out = Path("output/test_fill_table2_smoke.xlsx")
    out.parent.mkdir(parents=True, exist_ok=True)
    fill_template_with_records(template_path=template_candidates[0], output_path=out, records=records)
    assert out.exists()
