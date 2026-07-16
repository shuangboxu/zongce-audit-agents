from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from .auditor import run_audit
from .config import load_config
from .parsers.table1_parser import parse_table1_source
from .parsers.table2_parser import parse_table2_file
from .reporting import write_reports


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="综测审核程序：检查表1与表2是否漏填或信息不对应。")
    parser.add_argument("--table1", required=True, help="表1文件路径，或包含多个表1文件的目录。")
    parser.add_argument("--table2", required=True, help="表2文件路径。")
    parser.add_argument("--config", default=None, help="可选配置文件(JSON)路径。")
    parser.add_argument("--table1-sheet", default=None, help="可选：覆盖表1 sheet 名称。")
    parser.add_argument("--table2-sheet", default=None, help="可选：覆盖表2 sheet 名称。")
    parser.add_argument(
        "--output",
        default=None,
        help="输出目录。默认 output/audit_YYYYMMDD_HHMMSS",
    )
    parser.add_argument(
        "--fail-on-error",
        action="store_true",
        help="若存在 error 级别问题，则进程返回非0退出码。",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    config = load_config(args.config)
    if args.table1_sheet:
        config["table1"]["sheet_name"] = args.table1_sheet
    if args.table2_sheet:
        config["table2"]["sheet_name"] = args.table2_sheet

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = Path(args.output) if args.output else Path("output") / f"audit_{timestamp}"

    table1_records, table1_issues = parse_table1_source(args.table1, config)
    table2_records, table2_issues = parse_table2_file(args.table2, config)
    compare_issues = run_audit(table1_records, table2_records, config)
    all_issues = table1_issues + table2_issues + compare_issues

    report_paths = write_reports(
        issues=all_issues,
        table1_records=table1_records,
        table2_records=table2_records,
        output_dir=output_dir,
    )

    error_count = sum(1 for issue in all_issues if issue.level == "error")
    warning_count = sum(1 for issue in all_issues if issue.level == "warning")

    print(f"表1记录数: {len(table1_records)}")
    print(f"表2记录数: {len(table2_records)}")
    print(f"问题总数: {len(all_issues)} (error={error_count}, warning={warning_count})")
    print(f"Issues CSV: {report_paths['issues_csv']}")
    print(f"Summary MD: {report_paths['summary_md']}")

    if args.fail_on_error and error_count > 0:
        sys.exit(2)


if __name__ == "__main__":
    main()
