from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.views import Selection

from zongce_fill_table2.table2_merger import merge_table2_files


def _build_table2(path: Path, rows: list[dict]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"

    headers = ["序号", "统计学期", "姓名", "学号", "行政班级", "专业", "B项总分", "C项总分"]
    for c, title in enumerate(headers, start=1):
        ws.cell(3, c).value = title

    # Keep a sample row at row 4, aligning with merger's expected data start.
    ws.cell(4, 1).value = "示例"
    ws.cell(4, 3).value = "示例姓名"
    ws.cell(4, 4).value = "0000000000"
    ws.freeze_panes = "A4"
    ws.sheet_view.pane.topLeftCell = "A29"
    ws.sheet_view.selection = [Selection(pane="bottomLeft", activeCell="H30", sqref="H30")]

    for r, item in enumerate(rows, start=5):
        ws.cell(r, 1).value = item["serial"]
        ws.cell(r, 2).value = "2025-2026-1"
        ws.cell(r, 3).value = item["name"]
        ws.cell(r, 4).value = item["student_id"]
        ws.cell(r, 5).value = item["class_name"]
        ws.cell(r, 6).value = item["major"]
        ws.cell(r, 7).value = item["b_total"]
        ws.cell(r, 8).value = item["c_total"]

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def _read_names_and_serials(path: Path, row_count: int) -> tuple[list[str], list[int]]:
    wb = load_workbook(path)
    ws = wb["Sheet1"]
    names: list[str] = []
    serials: list[int] = []
    for r in range(4, 4 + row_count):
        names.append(str(ws.cell(r, 3).value))
        serials.append(int(ws.cell(r, 1).value))
    return names, serials


def test_single_file_can_reorder_by_b_total(tmp_path: Path) -> None:
    src = tmp_path / "single.xlsx"
    out = tmp_path / "out_single.xlsx"
    _build_table2(
        src,
        [
            {"serial": 1, "name": "张三", "student_id": "2025003", "class_name": "1班", "major": "计科", "b_total": 12, "c_total": 2},
            {"serial": 2, "name": "李四", "student_id": "2025001", "class_name": "2班", "major": "软工", "b_total": 5, "c_total": 8},
            {"serial": 3, "name": "王五", "student_id": "2025002", "class_name": "1班", "major": "自动化", "b_total": 8, "c_total": 6},
        ],
    )

    _, row_count = merge_table2_files([src], out, sort_by="b_total")

    assert row_count == 3
    names, serials = _read_names_and_serials(out, row_count)
    assert names == ["李四", "王五", "张三"]
    assert serials == [1, 2, 3]
    workbook = load_workbook(out)
    worksheet = workbook["Sheet1"]
    assert worksheet.cell(4, 1).value != "示例"
    assert worksheet.sheet_view.pane.topLeftCell == "A4"
    assert [(selection.activeCell, selection.sqref) for selection in worksheet.sheet_view.selection] == [("A4", "A4")]


def test_multi_file_merge_can_sort_by_student_id(tmp_path: Path) -> None:
    src1 = tmp_path / "input_1.xlsx"
    src2 = tmp_path / "input_2.xlsx"
    out = tmp_path / "out_merged.xlsx"

    _build_table2(
        src1,
        [
            {"serial": 1, "name": "张三", "student_id": "2025003", "class_name": "2班", "major": "计科", "b_total": 12, "c_total": 2},
        ],
    )
    _build_table2(
        src2,
        [
            {"serial": 1, "name": "王五", "student_id": "2025002", "class_name": "1班", "major": "自动化", "b_total": 8, "c_total": 6},
            {"serial": 2, "name": "李四", "student_id": "2025001", "class_name": "2班", "major": "软工", "b_total": 5, "c_total": 8},
        ],
    )

    _, row_count = merge_table2_files([src1, src2], out, sort_by="student_id")

    assert row_count == 3
    names, serials = _read_names_and_serials(out, row_count)
    assert names == ["李四", "王五", "张三"]
    assert serials == [1, 2, 3]


def test_single_file_can_reorder_by_name_pinyin(tmp_path: Path) -> None:
    src = tmp_path / "name_sort.xlsx"
    out = tmp_path / "out_name_sort.xlsx"

    _build_table2(
        src,
        [
            {"serial": 1, "name": "张三", "student_id": "2025003", "class_name": "2班", "major": "计科", "b_total": 12, "c_total": 2},
            {"serial": 2, "name": "李四", "student_id": "2025001", "class_name": "2班", "major": "软工", "b_total": 5, "c_total": 8},
            {"serial": 3, "name": "王五", "student_id": "2025002", "class_name": "1班", "major": "自动化", "b_total": 8, "c_total": 6},
        ],
    )

    _, row_count = merge_table2_files([src], out, sort_by="name_pinyin")

    assert row_count == 3
    names, _serials = _read_names_and_serials(out, row_count)
    assert names == ["李四", "王五", "张三"]


def test_invalid_sort_by_raises_error(tmp_path: Path) -> None:
    src = tmp_path / "invalid_sort.xlsx"
    out = tmp_path / "out_invalid_sort.xlsx"
    _build_table2(
        src,
        [
            {"serial": 1, "name": "张三", "student_id": "2025003", "class_name": "2班", "major": "计科", "b_total": 12, "c_total": 2},
        ],
    )

    with pytest.raises(ValueError, match="不支持的排序方式"):
        merge_table2_files([src], out, sort_by="unknown_sort")
