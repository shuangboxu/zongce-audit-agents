#!/usr/bin/env python
"""提取腾讯文档中的“睿信书院B类综测赛事名单”并保存为本地表格文件。"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


SOURCE_URL = "https://docs.qq.com/sheet/DTU1ZVXpsTXZZSW9v?tab=000002"
DEFAULT_DOC_TITLE = "睿信书院B类综测赛事名单"
DEFAULT_GLOBAL_PAD_ID = "300000000$MMYUzlMvYIoo"
DEFAULT_SHEETS = [
    ("000001", "固定赛事"),
    ("000002", "动态赛事—竞赛"),
    ("000003", "动态赛事—科创"),
    ("000004", "计入C3文体加分"),
    ("000005", "目前不加综测"),
]
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
)


@dataclass
class ProtoField:
    """protobuf wire format 中的一个字段。"""

    number: int
    wire_type: int
    value: int | bytes


def fetch_text(url: str, referer: str | None = None, timeout: int = 30) -> str:
    headers = {"User-Agent": USER_AGENT}
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(url, headers=headers)

    # 腾讯文档接口偶尔会出现握手超时，重试可以避免一次网络抖动导致刷新失败。
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read().decode("utf-8", errors="replace")
        except Exception as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1 + attempt)
    raise RuntimeError(f"failed to fetch {url}") from last_error


def fetch_page_context(source_url: str) -> tuple[str, str, list[tuple[str, str]]]:
    """从页面脚本中读取文档标题和 padId；失败时使用已知默认值。"""

    try:
        html = fetch_text(source_url)
    except Exception:
        return DEFAULT_DOC_TITLE, DEFAULT_GLOBAL_PAD_ID, DEFAULT_SHEETS

    title = DEFAULT_DOC_TITLE
    global_pad_id = DEFAULT_GLOBAL_PAD_ID

    match = re.search(r"window\.basicClientVars=.*?atob\('([^']+)'\)", html)
    if match:
        try:
            payload = base64.b64decode(match.group(1)).decode("utf-8")
            basic_vars = json.loads(payload)
            pad_info = basic_vars.get("docInfo", {}).get("padInfo", {})
            title = pad_info.get("padTitle") or title
            domain_id = pad_info.get("domainId") or DEFAULT_GLOBAL_PAD_ID.split("$", 1)[0]
            pad_id = pad_info.get("padId") or DEFAULT_GLOBAL_PAD_ID.split("$", 1)[1]
            global_pad_id = f"{domain_id}${pad_id}"
        except Exception:
            pass

    # 该公开页面不会稳定暴露全部 sheet id，因此使用当前文档已知的 5 个工作表。
    return title, global_pad_id, DEFAULT_SHEETS


def read_varint(buffer: bytes, pos: int, end: int) -> tuple[int, int]:
    """读取 protobuf varint。腾讯文档单元格索引和数字都用这种编码。"""

    shift = 0
    value = 0
    while pos < end:
        current = buffer[pos]
        pos += 1
        value |= (current & 0x7F) << shift
        if not current & 0x80:
            return value, pos
        shift += 7
        if shift > 70:
            raise ValueError("varint is too long")
    raise ValueError("unexpected end while reading varint")


def parse_fields(buffer: bytes) -> list[ProtoField]:
    """解析一层 protobuf 字段；只实现本接口会用到的 wire type。"""

    pos = 0
    end = len(buffer)
    fields: list[ProtoField] = []
    while pos < end:
        key, pos = read_varint(buffer, pos, end)
        field_number = key >> 3
        wire_type = key & 7

        if wire_type == 0:
            value, pos = read_varint(buffer, pos, end)
        elif wire_type == 1:
            value = buffer[pos : pos + 8]
            pos += 8
        elif wire_type == 2:
            length, pos = read_varint(buffer, pos, end)
            value = buffer[pos : pos + length]
            pos += length
        elif wire_type == 5:
            value = buffer[pos : pos + 4]
            pos += 4
        else:
            raise ValueError(f"unsupported protobuf wire type: {wire_type}")

        if pos > end:
            raise ValueError("protobuf field length exceeds buffer")
        fields.append(ProtoField(field_number, wire_type, value))
    return fields


def child_messages(buffer: bytes, path: list[int]) -> list[bytes]:
    """按字段路径取嵌套 message。"""

    current = [buffer]
    for field_number in path:
        next_messages: list[bytes] = []
        for message in current:
            for field in parse_fields(message):
                if field.number == field_number and field.wire_type == 2:
                    next_messages.append(field.value)  # type: ignore[arg-type]
        current = next_messages
    return current


def first_varint(message: bytes, field_number: int, default: int | None = 0) -> int | None:
    for field in parse_fields(message):
        if field.number == field_number and field.wire_type == 0:
            return int(field.value)
    return default


def first_message(message: bytes, field_number: int) -> bytes | None:
    for field in parse_fields(message):
        if field.number == field_number and field.wire_type == 2:
            return field.value  # type: ignore[return-value]
    return None


def nested_varint(message: bytes, path: list[int]) -> int | None:
    current = message
    for field_number in path[:-1]:
        next_message = first_message(current, field_number)
        if next_message is None:
            return None
        current = next_message
    return first_varint(current, path[-1], None)


def text_value_from_cell(cell: bytes, cell_type: int, texts: list[str]) -> str:
    """根据单元格类型还原文本。type=4 缺省索引表示第 0 个文本，type=6 缺省表示空。"""

    text_index = nested_varint(cell, [2, 1])
    if text_index is None:
        if cell_type == 4:
            text_index = 0
        else:
            return ""
    if 0 <= text_index < len(texts):
        return texts[text_index].strip()
    return f"<text#{text_index}>"


def extract_sheet(global_pad_id: str, sub_id: str, source_url: str) -> list[list[str]]:
    query = urllib.parse.urlencode(
        {
            "padId": global_pad_id,
            "subId": sub_id,
            "startrow": "0",
            "endrow": "-1",
            "outformat": "1",
            "nowb": "1",
            "_r": f"{time.time():.6f}",
        }
    )
    api_url = f"https://docs.qq.com/dop-api/get/sheet?{query}"
    payload = json.loads(fetch_text(api_url, referer=source_url))
    if payload.get("retcode") != 0:
        raise RuntimeError(f"sheet {sub_id} api failed: {payload}")

    related_sheet = None
    for item in payload.get("data", {}).get("initialAttributedText", {}).get("text", []):
        if "related_sheet" in item:
            related_sheet = item["related_sheet"]
            break
    if not related_sheet:
        return []

    # related_sheet 是 base64(zlib(protobuf))，解开后再按字段路径取文本池和单元格记录。
    buffer = zlib.decompress(base64.b64decode(related_sheet))
    text_messages = child_messages(buffer, [1, 5, 19, 5, 1])
    texts: list[str] = []
    for message in text_messages:
        raw_text = first_message(message, 1)
        texts.append(raw_text.decode("utf-8", errors="replace") if raw_text is not None else "")

    grid: dict[tuple[int, int], str] = {}
    max_row = 0
    max_col = 0
    for record in child_messages(buffer, [1, 5, 19, 6]):
        row = first_varint(record, 1, 0) or 0
        col = first_varint(record, 2, 0) or 0
        cell = first_message(record, 3)
        if cell is None:
            continue

        cell_type = first_varint(cell, 1, 0) or 0
        value = ""
        if cell_type == 2:
            numeric_value = nested_varint(cell, [2, 1])
            value = "" if numeric_value is None else str(numeric_value)
        elif cell_type in (4, 6):
            value = text_value_from_cell(cell, cell_type, texts)

        if value:
            grid[(row, col)] = value
            max_row = max(max_row, row)
            max_col = max(max_col, col)

    rows: list[list[str]] = []
    for row_index in range(max_row + 1):
        row = [grid.get((row_index, col_index), "") for col_index in range(max_col + 1)]
        while row and row[-1] == "":
            row.pop()
        if any(cell != "" for cell in row):
            rows.append(row)
    return rows


def safe_filename(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\r\n]+', "_", name).strip()


def write_xlsx(path: Path, sheets: list[dict[str, Any]]) -> None:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise RuntimeError("缺少 openpyxl，无法生成 xlsx；请先安装 openpyxl。") from exc

    workbook = Workbook()
    workbook.remove(workbook.active)

    for sheet_info in sheets:
        worksheet = workbook.create_sheet(sheet_info["name"][:31])
        rows = sheet_info["rows"]
        for row in rows:
            worksheet.append(row)

        if rows:
            header_fill = PatternFill("solid", fgColor="D9EAF7")
            for cell in worksheet[1]:
                cell.font = Font(bold=True)
                cell.fill = header_fill
                cell.alignment = Alignment(wrap_text=True, vertical="center")

        for row_cells in worksheet.iter_rows():
            for cell in row_cells:
                cell.alignment = Alignment(wrap_text=True, vertical="top")

        max_cols = max((len(row) for row in rows), default=0)
        for col_index in range(1, max_cols + 1):
            values = [str(worksheet.cell(row=row_index, column=col_index).value or "") for row_index in range(1, worksheet.max_row + 1)]
            width = min(max([len(line) for value in values for line in value.splitlines()] + [8]) + 2, 48)
            worksheet.column_dimensions[get_column_letter(col_index)].width = width
        worksheet.freeze_panes = "A2"

    workbook.save(path)


def remove_legacy_csv_outputs(output_dir: Path, sheet_defs: list[tuple[str, str]]) -> None:
    """清理旧版脚本生成的分表 CSV，确保输出目录只保留核心三类文件。"""

    for sub_id, name in sheet_defs:
        legacy_path = output_dir / f"{sub_id}_{safe_filename(name)}.csv"
        if legacy_path.exists():
            legacy_path.unlink()


def run(output_dir: Path, source_url: str) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    title, global_pad_id, sheet_defs = fetch_page_context(source_url)
    remove_legacy_csv_outputs(output_dir, sheet_defs)

    extracted_sheets: list[dict[str, Any]] = []
    for sub_id, name in sheet_defs:
        rows = extract_sheet(global_pad_id, sub_id, source_url)
        extracted_sheets.append(
            {
                "id": sub_id,
                "name": name,
                "rows": rows,
                "row_count": len(rows),
                "column_count": max((len(row) for row in rows), default=0),
            }
        )

    workbook_path = output_dir / f"{safe_filename(title)}.xlsx"
    write_xlsx(workbook_path, extracted_sheets)

    json_path = output_dir / f"{safe_filename(title)}.json"
    json_path.write_text(
        json.dumps({"source_url": source_url, "title": title, "sheets": extracted_sheets}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    manifest = {
        "source_url": source_url,
        "title": title,
        "global_pad_id": global_pad_id,
        "extracted_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "outputs": {
            "xlsx": workbook_path.name,
            "json": json_path.name,
        },
        "sheets": [
            {
                "id": sheet["id"],
                "name": sheet["name"],
                "row_count": sheet["row_count"],
                "column_count": sheet["column_count"],
            }
            for sheet in extracted_sheets
        ],
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="提取睿信书院B类综测赛事名单。")
    parser.add_argument("--output", required=True, help="输出目录")
    parser.add_argument("--source-url", default=SOURCE_URL, help="腾讯文档链接")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    manifest = run(Path(args.output), args.source_url)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
