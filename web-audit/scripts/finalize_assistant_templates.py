from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.workbook.properties import CalcProperties
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.views import Selection


ROOT = Path(__file__).resolve().parents[1]
RESOURCE_DIR = ROOT / "backend" / "app" / "resources" / "templates" / "2025-v1"
SOURCE_TABLE1 = Path(os.getenv("ASSISTANT_TABLE1_SOURCE", ROOT / "raw" / "source-table1.xlsx"))
sys.path.insert(0, str(ROOT))

from zongce_fill_table2.workbook_protection import (  # noqa: E402
    ensure_profile_data_validations,
    protect_table1_workbook,
    protect_table2_workbook,
)


def _update_manifest_hash(kind: str, path: Path) -> None:
    manifest_path = RESOURCE_DIR / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][kind]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _remove_broken_defined_names(workbook: Workbook) -> None:
    has_external_links = bool(getattr(workbook, "_external_links", None))
    for name, defined_name in list(workbook.defined_names.items()):
        expression = str(defined_name.attr_text or "")
        missing_external_target = (
            not has_external_links
            and re.search(r"\[\d+\][^!]*!", expression) is not None
        )
        if "#REF!" in expression or missing_external_target:
            del workbook.defined_names[name]


def _replace_validation(worksheet, formula: str, ranges: str) -> None:
    kept = []
    for validation in worksheet.data_validations.dataValidation:
        if str(validation.formula1 or "") != formula:
            kept.append(validation)
    worksheet.data_validations.dataValidation = kept
    validation = DataValidation(type="list", formula1=formula, allow_blank=False)
    validation.error = "请从下拉选项中选择。"
    validation.errorTitle = "选项无效"
    validation.prompt = "请选择表格规定的选项。"
    validation.promptTitle = "填写提示"
    validation.showErrorMessage = True
    validation.showInputMessage = True
    worksheet.add_data_validation(validation)
    for cell_range in ranges.split():
        validation.add(cell_range)


def _replace_validation_at(worksheet, anchor: str, formula: str, cell_range: str) -> None:
    worksheet.data_validations.dataValidation = [
        validation
        for validation in worksheet.data_validations.dataValidation
        if anchor not in validation.sqref
    ]
    validation = DataValidation(type="list", formula1=formula, allow_blank=False)
    validation.error = "请从下拉选项中选择。"
    validation.errorTitle = "选项无效"
    validation.prompt = "请选择表格规定的选项。"
    validation.promptTitle = "填写提示"
    validation.showErrorMessage = True
    validation.showInputMessage = True
    worksheet.add_data_validation(validation)
    validation.add(cell_range)


def finalize_table1() -> None:
    path = RESOURCE_DIR / "table1.xlsx"
    schema = json.loads((RESOURCE_DIR / "schema.json").read_text(encoding="utf-8"))
    # 始终从书院正式2025版表1重建，避免中间导入/导出丢失保护矩阵。
    workbook = load_workbook(SOURCE_TABLE1, data_only=False)
    worksheet = workbook["Sheet1"]
    for coordinate in ("M2", "C3", "E3", "H3", "K3", "N3"):
        worksheet[coordinate].value = None
    blocks = (
        (6, 17, (3, 5, 7, 9, 12)),
        (19, 29, (3, 4, 5, 7, 10, 12)),
        (31, 36, (3, 5, 7, 10, 12)),
        (38, 43, (3, 5, 6, 9, 10, 12)),
        (45, 54, (3, 5, 6, 8, 12)),
        (56, 70, (3, 5, 6, 7, 8, 12)),
        (72, 79, (3, 6, 8, 12)),
    )
    for start_row, end_row, columns in blocks:
        for row in range(start_row, end_row + 1):
            for column in columns:
                cell = worksheet.cell(row, column)
                cell.value = None
                cell.comment = None
    _replace_validation(
        worksheet,
        "证明材料",
        "L6:L17 L19:L29 L31:L36 L38:L43 L45:L54 L56:L70 L72:L79",
    )
    _replace_validation(worksheet, "团队系数", "F45:F54")
    _replace_validation(worksheet, "职位", "F38:H43")
    _replace_validation(worksheet, "文体活动获奖等级", "H56:H70")
    worksheet.sheet_view.topLeftCell = "A1"
    worksheet.sheet_view.selection = [Selection(activeCell="A1", sqref="A1")]
    if workbook.calculation is None:
        workbook.calculation = CalcProperties()
    workbook.calculation.calcMode = "auto"
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.properties.creator = "综测表格工具"
    workbook.properties.lastModifiedBy = "综测表格工具"
    ensure_profile_data_validations(workbook, schema)
    protect_table1_workbook(workbook, schema)
    workbook.save(path)
    _update_manifest_hash("table1", path)


def finalize_table2() -> None:
    path = RESOURCE_DIR / "table2.xlsx"
    workbook = load_workbook(path, data_only=False)
    worksheet = workbook["Sheet1"]
    profile = workbook["Sheet3"]
    class_last_row = max(
        row for row in range(2, profile.max_row + 1)
        if str(profile.cell(row, 1).value or "").strip()
    )
    major_last_row = max(
        row for row in range(2, profile.max_row + 1)
        if str(profile.cell(row, 3).value or "").strip()
    )
    data_last_row = worksheet.max_row
    _replace_validation_at(worksheet, "E4", "Sheet3!$A$1", f"E4:E{data_last_row}")
    _replace_validation_at(
        worksheet,
        "F4",
        f"Sheet3!$A$2:$A${class_last_row}",
        f"F4:F{data_last_row}",
    )
    _replace_validation_at(
        worksheet,
        "H4",
        f"Sheet3!$C$2:$C${major_last_row}",
        f"H4:H{data_last_row}",
    )
    worksheet.data_validations.dataValidation = [
        validation
        for validation in worksheet.data_validations.dataValidation
        if "G4" not in validation.sqref
    ]
    for row in range(4, data_last_row + 1):
        worksheet.cell(row, 7).value = (
            f'=IFERROR(VLOOKUP(F{row},Sheet3!$A$2:$B${class_last_row},2,FALSE),"")'
        )
    worksheet["V4"] = "=SUM(O4,Q4,S4,U4)"
    worksheet.sheet_view.topLeftCell = "A1"
    worksheet.sheet_view.selection = [Selection(activeCell="A1", sqref="A1")]
    if workbook.calculation is None:
        workbook.calculation = CalcProperties()
    workbook.calculation.calcMode = "auto"
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    _remove_broken_defined_names(workbook)
    columns = {
        "serial": 1, "term": 2, "name": 3, "student_id": 4, "grade": 5,
        "class_name": 6, "advisor": 7, "major": 8, "b1_detail": 9,
        "b1_total": 10, "b2_detail": 11, "b2_total": 12, "b_total": 13,
        "c1_detail": 14, "c1_total": 15, "c2_detail": 16, "c2_total": 17,
        "c3_detail": 18, "c3_total": 19, "c4_detail": 20, "c4_total": 21,
        "c_total": 22,
    }
    protect_table2_workbook(workbook, worksheet, data_start_row=4, columns=columns)
    workbook.save(path)
    _update_manifest_hash("table2", path)


if __name__ == "__main__":
    finalize_table1()
    finalize_table2()
