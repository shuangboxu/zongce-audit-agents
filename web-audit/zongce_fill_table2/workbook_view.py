from __future__ import annotations

from openpyxl import Workbook
from openpyxl.worksheet.views import Selection
from openpyxl.worksheet.worksheet import Worksheet


def reset_sheet_view_to_top(ws: Worksheet, target_cell: str = "A1") -> None:
    """保留冻结窗格，但将打开时的滚动位置和活动单元格重置到顶部。"""
    view = ws.sheet_view
    view.topLeftCell = "A1"
    pane = view.pane
    if pane is not None and pane.state in {"frozen", "frozenSplit"}:
        pane.topLeftCell = target_cell
        active_pane = pane.activePane or "bottomLeft"
        view.selection = [Selection(pane=active_pane, activeCell=target_cell, sqref=target_cell)]
        return
    view.selection = [Selection(activeCell=target_cell, sqref=target_cell)]


def reset_workbook_view(wb: Workbook, primary_sheet: str, first_data_row: int) -> None:
    wb.active = wb.sheetnames.index(primary_sheet)
    for ws in wb.worksheets:
        is_primary = ws.title == primary_sheet
        ws.sheet_view.tabSelected = is_primary
        reset_sheet_view_to_top(ws, f"A{first_data_row}" if is_primary else "A1")
