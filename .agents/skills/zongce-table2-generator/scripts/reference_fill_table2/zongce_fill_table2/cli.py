from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from .table1_reader import parse_table1_source
from .template_writer import fill_template_with_records


def _auto_detect_template() -> Path | None:
    raw = Path("raw")
    if not raw.exists():
        return None
    candidates = sorted(raw.glob("*.xlsx"))
    for p in candidates:
        name = p.name
        if "表2" in name and "张三" in name:
            return p
    for p in candidates:
        if "表2" in p.name:
            return p
    return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="根据表1自动填充表2模板。")
    parser.add_argument("--table1", required=True, help="表1文件路径，或包含多个表1文件的目录。")
    parser.add_argument(
        "--template",
        default=None,
        help="表2模板路径。若不传，自动在 raw 目录优先寻找包含“张三”和“表2”的文件。",
    )
    parser.add_argument("--table1-sheet", default="Sheet1", help="表1sheet名称，默认 Sheet1。")
    parser.add_argument("--table2-sheet", default="Sheet1", help="表2模板主sheet名称，默认 Sheet1。")
    parser.add_argument("--meta-sheet", default="Sheet3", help="表2模板班级映射sheet名称，默认 Sheet3。")
    parser.add_argument(
        "--output",
        default=None,
        help="输出文件路径。默认 output/filled_table2_时间戳.xlsx",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    template = Path(args.template) if args.template else _auto_detect_template()
    if template is None:
        raise FileNotFoundError("未找到表2模板，请通过 --template 明确传入。")

    records, logs = parse_table1_source(args.table1, sheet_name=args.table1_sheet)
    if not records:
        raise ValueError("未解析到任何有效表1记录，请检查路径和表1模板结构。")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output = Path(args.output) if args.output else Path("output") / f"filled_table2_{timestamp}.xlsx"
    out_file = fill_template_with_records(
        template_path=template,
        output_path=output,
        records=records,
        sheet1_name=args.table2_sheet,
        sheet3_name=args.meta_sheet,
    )

    print(f"已解析表1记录: {len(records)}")
    print(f"模板文件: {template}")
    print(f"输出文件: {out_file}")
    if logs:
        print("解析日志:")
        for line in logs:
            print(f"  - {line}")


if __name__ == "__main__":
    main()
