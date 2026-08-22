from __future__ import annotations

from copy import copy
from typing import Any

from openpyxl.utils import quote_sheetname
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.styles import Protection
from openpyxl.worksheet.datavalidation import DataValidation


# 与书院 2025 版表1一致的旧式工作表保护哈希。工作表保护用于防止普通
# Excel 操作误改公式，并不是加密机制；班长审核仍需复核公式和分数。
COLLEGE_PROTECTION_PASSWORD_HASH = "E5F8"
PROFILE_OPTIONS_SHEET = "_填写助手选项"
PROFILE_OPTION_NAMES = {
    "class_name": "AssistantClassOptions",
    "major": "AssistantMajorOptions",
}
PROFILE_VALIDATION_RANGES = {
    "class_name": "E3:F3",
    "major": "H3:I3",
}


def _configure_sheet_protection(worksheet, *, protect_objects: bool = True) -> None:
    protection = worksheet.protection
    existing_password = protection.password if protection.sheet else None
    protection.sheet = True
    protection.objects = protect_objects
    protection.scenarios = False
    protection.formatCells = True
    protection.formatColumns = True
    protection.formatRows = True
    protection.insertColumns = True
    protection.insertRows = True
    protection.insertHyperlinks = True
    protection.deleteColumns = True
    protection.deleteRows = True
    protection.selectLockedCells = False
    protection.sort = True
    protection.autoFilter = True
    protection.pivotTables = True
    protection.selectUnlockedCells = False
    if existing_password:
        protection.set_password(existing_password, already_hashed=True)
    else:
        protection.set_password(COLLEGE_PROTECTION_PASSWORD_HASH, already_hashed=True)


def _set_locked(cell, locked: bool) -> None:
    cell.protection = copy(cell.protection)
    cell.protection = Protection(locked=locked, hidden=bool(cell.protection.hidden))


def _unlock_coordinate_and_merge(worksheet, coordinate: str) -> None:
    _set_locked(worksheet[coordinate], False)
    for merged_range in worksheet.merged_cells.ranges:
        if coordinate in merged_range:
            for row in worksheet.iter_rows(
                min_row=merged_range.min_row,
                max_row=merged_range.max_row,
                min_col=merged_range.min_col,
                max_col=merged_range.max_col,
            ):
                for cell in row:
                    _set_locked(cell, False)
            break


def _text_options(raw_options: Any) -> list[str]:
    options: list[str] = []
    for raw in raw_options if isinstance(raw_options, list) else []:
        value = raw.get("value") if isinstance(raw, dict) else raw
        text = str(value or "").strip()
        if text and text not in options:
            options.append(text)
    return options


def _fallback_profile_options(workbook, key: str) -> list[str]:
    if "班级专业" not in workbook.sheetnames:
        return []
    worksheet = workbook["班级专业"]
    column = 1 if key == "class_name" else 2
    return _text_options([
        worksheet.cell(row, column).value
        for row in range(2, worksheet.max_row + 1)
    ])


def _remove_profile_validation(worksheet, anchor: str) -> None:
    worksheet.data_validations.dataValidation = [
        validation
        for validation in worksheet.data_validations.dataValidation
        if anchor not in validation.sqref
    ]


def ensure_profile_data_validations(
    workbook,
    schema: dict[str, Any],
    *,
    sheet_name: str = "Sheet1",
) -> None:
    """Create ordinary Excel validations for class and major profile fields.

    The college template stores these two lists as x14 extension validations.
    openpyxl cannot preserve that extension while saving, so the assistant keeps
    the resolved options on a very-hidden helper sheet and references them through
    ordinary workbook names that Excel, WPS and LibreOffice all retain.
    """

    worksheet = workbook[sheet_name]
    helper = (
        workbook[PROFILE_OPTIONS_SHEET]
        if PROFILE_OPTIONS_SHEET in workbook.sheetnames
        else workbook.create_sheet(PROFILE_OPTIONS_SHEET)
    )
    helper.delete_rows(1, max(1, helper.max_row))
    helper["A1"] = "行政班级"
    helper["B1"] = "专业"

    profile_fields = schema.get("profile_fields", {})
    options_by_key: dict[str, list[str]] = {}
    for key in ("class_name", "major"):
        field = profile_fields.get(key, {}) if isinstance(profile_fields, dict) else {}
        options = _text_options(field.get("options", [])) if isinstance(field, dict) else []
        if not options:
            options = _fallback_profile_options(workbook, key)
        options_by_key[key] = options

    for column, key in enumerate(("class_name", "major"), start=1):
        options = options_by_key[key]
        if not options:
            continue
        for row, option in enumerate(options, start=2):
            helper.cell(row, column).value = option
        name = PROFILE_OPTION_NAMES[key]
        column_letter = "A" if column == 1 else "B"
        workbook.defined_names[name] = DefinedName(
            name,
            attr_text=(
                f"{quote_sheetname(PROFILE_OPTIONS_SHEET)}!"
                f"${column_letter}$2:${column_letter}${len(options) + 1}"
            ),
        )
        target_range = PROFILE_VALIDATION_RANGES[key]
        _remove_profile_validation(worksheet, target_range.split(":", 1)[0])
        validation = DataValidation(type="list", formula1=name, allow_blank=False)
        validation.error = "请从下拉选项中选择。"
        validation.errorTitle = "选项无效"
        validation.prompt = "请选择表格规定的选项。"
        validation.promptTitle = "填写提示"
        validation.showErrorMessage = True
        validation.showInputMessage = True
        worksheet.add_data_validation(validation)
        validation.add(target_range)

    helper.sheet_state = "veryHidden"


def protect_table1_workbook(workbook, schema: dict[str, Any], *, sheet_name: str = "Sheet1") -> None:
    worksheet = workbook[sheet_name]
    # 正式模板已经保护时完整保留书院的逐格矩阵；对未保护的自定义模板，
    # 才依据字段映射建立最小可编辑输入区。
    if not worksheet.protection.sheet:
        for coordinate in schema.get("profile_cells", {}).values():
            _unlock_coordinate_and_merge(worksheet, str(coordinate))
    # Schema category fields are student-entered data even when a protected
    # college template accidentally leaves one merged input cell locked.
    for category in schema.get("categories", []):
        start_row = int(category.get("start_row", 0))
        capacity = int(category.get("capacity", 0))
        for row in range(start_row, start_row + capacity):
            for field in category.get("fields", []):
                coordinate = worksheet.cell(row, int(field["column"])).coordinate
                _unlock_coordinate_and_merge(worksheet, coordinate)

    # 不论模板原先的样式如何，公式永远不可由学生直接修改。
    for row in worksheet.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and cell.value.startswith("="):
                _set_locked(cell, True)
    _configure_sheet_protection(worksheet, protect_objects=True)

    # 下拉选项、班级专业映射等辅助页只供公式和验证读取。
    for helper in workbook.worksheets:
        if helper.title == sheet_name:
            continue
        for row in helper.iter_rows():
            for cell in row:
                _set_locked(cell, True)
        _configure_sheet_protection(helper, protect_objects=True)


def protect_table2_workbook(
    workbook,
    worksheet,
    *,
    data_start_row: int,
    columns: dict[str, int | None],
) -> None:
    editable_keys = {
        "term",
        "name",
        "student_id",
        "grade",
        "class_name",
        "advisor",
        "major",
        "b1_detail",
        "b2_detail",
        "c1_detail",
        "c2_detail",
        "c3_detail",
        "c4_detail",
    }
    editable_columns = {int(columns[key]) for key in editable_keys if columns.get(key)}
    max_row = max(data_start_row, worksheet.max_row)
    max_column = worksheet.max_column
    for row in range(data_start_row, max_row + 1):
        for column in range(1, max_column + 1):
            _set_locked(worksheet.cell(row, column), column not in editable_columns)

    # 公式和所有得分/总分列以动态表头映射为准，始终覆盖为锁定。
    calculated_keys = {
        "serial",
        "b1_total",
        "b2_total",
        "b_total",
        "c1_total",
        "c2_total",
        "c3_total",
        "c4_total",
        "c_total",
    }
    calculated_columns = {int(columns[key]) for key in calculated_keys if columns.get(key)}
    for row in range(data_start_row, max_row + 1):
        for column in calculated_columns:
            _set_locked(worksheet.cell(row, column), True)
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    _set_locked(cell, True)
        _configure_sheet_protection(sheet, protect_objects=True)
