from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from .models import Issue, StudentRecord


def _issue_rows(issues: list[Issue]) -> list[dict[str, Any]]:
    return [issue.to_dict() for issue in issues]


def write_reports(
    *,
    issues: list[Issue],
    table1_records: list[StudentRecord],
    table2_records: list[StudentRecord],
    output_dir: str | Path,
) -> dict[str, Path]:
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    issue_rows = _issue_rows(issues)
    issues_csv = out_dir / "issues.csv"
    pd.DataFrame(issue_rows).to_csv(issues_csv, index=False, encoding="utf-8-sig")

    level_counts = Counter(issue.level for issue in issues)
    code_counts = Counter(issue.code for issue in issues)
    summary_md = out_dir / "summary.md"

    lines: list[str] = []
    lines.append("# 综测审核结果")
    lines.append("")
    lines.append(f"- 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"- 表1记录数: {len(table1_records)}")
    lines.append(f"- 表2记录数: {len(table2_records)}")
    lines.append(f"- 问题总数: {len(issues)}")
    lines.append("")
    lines.append("## 按级别统计")
    lines.append("")
    if level_counts:
        for level, count in sorted(level_counts.items()):
            lines.append(f"- {level}: {count}")
    else:
        lines.append("- 无")
    lines.append("")
    lines.append("## 按问题类型统计")
    lines.append("")
    if code_counts:
        for code, count in sorted(code_counts.items()):
            lines.append(f"- {code}: {count}")
    else:
        lines.append("- 无")
    lines.append("")
    lines.append("## 问题明细预览（前50条）")
    lines.append("")
    preview = issues[:50]
    if preview:
        for idx, issue in enumerate(preview, start=1):
            lines.append(
                f"{idx}. [{issue.level}] {issue.code} | student={issue.student_key or '-'} | "
                f"field={issue.field or '-'} | message={issue.message}"
            )
    else:
        lines.append("1. 未发现问题")

    summary_md.write_text("\n".join(lines), encoding="utf-8")

    return {"issues_csv": issues_csv, "summary_md": summary_md}
