from __future__ import annotations

import json
from pathlib import Path

from openpyxl import load_workbook

from zongce_fill_table2.b_event_catalog import load_b_event_catalog
from zongce_fill_table2.table1_events import (
    apply_consistency_value,
    add_b1_participation,
    b1_participation_payload,
    c3_conversion_payload,
    clear_event_group,
    event_group_payload,
    event_needs_normalization,
    inspect_event_consistency,
    move_event_group_to_c3,
    normalize_event_group,
    scan_b_event_groups,
)

from .factories import build_b_event_catalog, build_event_table1


def _catalog(tmp_path: Path):
    return load_b_event_catalog(build_b_event_catalog(tmp_path / "catalog.json"))


def test_normalization_updates_paired_b1_b2_rows_and_finds_consistency_issues(tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "table1.xlsx")
    catalog = _catalog(tmp_path)
    groups = scan_b_event_groups(path, catalog)
    assert len(groups) == 1
    group = groups[0]
    assert {(location.section, location.row) for location in group.locations} == {
        ("B1实践创新参与", 11),
        ("B2创新成果", 13),
    }
    selected = catalog.recommend(group.original_title).event
    assert selected is not None

    assert normalize_event_group(path, group, selected.canonical_name)
    workbook = load_workbook(path, data_only=False)
    assert workbook["Sheet1"]["C11"].value == "全国大学生数学竞赛"
    assert workbook["Sheet1"]["C13"].value == "全国大学生数学竞赛"

    issues = inspect_event_consistency(path, catalog, {})
    assert {(issue.field, issue.cell) for issue in issues} == {("b1_type", "G11"), ("b2_level", "E13")}
    for issue in issues:
        apply_consistency_value(path, issue, issue.expected_values[0])
    repaired = load_workbook(path, data_only=False)["Sheet1"]
    assert repaired["G11"].value == "学科竞赛（5分/次）"
    assert repaired["E13"].value == "国家级"


def test_similar_b1_b2_titles_are_one_possible_pair_and_can_be_separated(tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "similar-pair.xlsx", title="全国大学生数学竞赛")
    workbook = load_workbook(path)
    workbook["Sheet1"]["C13"] = "全国大学生数学比赛"
    workbook.save(path)
    catalog = _catalog(tmp_path)

    groups = scan_b_event_groups(path, catalog)

    assert len(groups) == 1
    assert groups[0].pairing_status == "possible_pair"
    assert {location.section for location in groups[0].locations} == {"B1实践创新参与", "B2创新成果"}
    separated = scan_b_event_groups(path, catalog, separated_pairing_ids={groups[0].pairing_id})
    assert {group.pairing_status for group in separated} == {"b1_only", "b2_only"}


def test_display_identical_catalog_name_is_skipped_by_normalization(tmp_path: Path) -> None:
    source = build_b_event_catalog(tmp_path / "catalog.json")
    payload = json.loads(source.read_text(encoding="utf-8"))
    payload["sheets"][0]["rows"][0][1] = "全国大学生数学竞赛\n（数学类）"
    source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    catalog = load_b_event_catalog(source)
    path = build_event_table1(tmp_path / "exact-display-name.xlsx", title="全国大学生数学竞赛 （数学类）")

    group = scan_b_event_groups(path, catalog)[0]

    assert group.exact_event is not None
    assert group.pairing_status == "paired"
    assert event_needs_normalization(group) is False


def test_multiple_b1_levels_remain_independent_when_one_event_name_is_normalized(tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "multiple-b1-levels.xlsx", title="全国大学生数学竞赛国家级")
    workbook = load_workbook(path)
    worksheet = workbook["Sheet1"]
    worksheet.insert_rows(12, amount=2)
    worksheet["C12"] = "全国大学生数学竞赛省部级"
    worksheet["E12"] = "2025-10-01"
    worksheet["G12"] = "学科竞赛（5分/次）"
    worksheet["I12"] = "已完成"
    worksheet["K12"] = "=3"
    worksheet["L12"] = "省部级证明.pdf"
    worksheet["M12"] = "=K12"
    worksheet["C15"] = "全国大学生数学竞赛"
    workbook.save(path)
    catalog = _catalog(tmp_path)

    groups = scan_b_event_groups(path, catalog)

    assert len(groups) == 1
    group = groups[0]
    assert group.pairing_status == "possible_pair"
    assert [(location.section, location.row) for location in group.locations] == [
        ("B1实践创新参与", 11),
        ("B1实践创新参与", 12),
        ("B2创新成果", 15),
    ]
    payload = event_group_payload(path, group, catalog)
    assert payload["record_counts"] == {"b1": 2, "b2": 1, "total": 3, "allows_multiple": True}
    assert {location["cell"]: location["suggested_name"] for location in payload["locations"]} == {
        "C11": "全国大学生数学竞赛（国家级）",
        "C12": "全国大学生数学竞赛（省部级）",
        "C15": "全国大学生数学竞赛",
    }

    assert normalize_event_group(
        path,
        group,
        location_names={location["cell"]: location["suggested_name"] for location in payload["locations"]},
    )
    worksheet = load_workbook(path, data_only=False)["Sheet1"]
    assert [worksheet[coordinate].value for coordinate in ("C11", "C12", "C15")] == [
        "全国大学生数学竞赛（国家级）",
        "全国大学生数学竞赛（省部级）",
        "全国大学生数学竞赛",
    ]
    assert worksheet["K11"].value == "=2"
    assert worksheet["K12"].value == "=3"
    assert worksheet["L11"].value == "B1证明.pdf"
    assert worksheet["L12"].value == "省部级证明.pdf"


def test_unknown_project_or_track_detail_is_preserved_in_write_name_suggestion(tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "project-track.xlsx", title="全国大学生数学竞赛创新赛道")
    catalog = _catalog(tmp_path)
    group = scan_b_event_groups(path, catalog)[0]

    payload = event_group_payload(path, group, catalog)

    assert {location["suggested_name"] for location in payload["locations"]} == {"全国大学生数学竞赛创新赛道"}
    assert all(location["preserve_original_name"] for location in payload["locations"])


def test_b2_only_event_can_create_b1_without_overwriting_formulas(tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "b2-only.xlsx", title="全国大学生数学竞赛")
    workbook = load_workbook(path)
    worksheet = workbook["Sheet1"]
    for coordinate in ("C11", "E11", "G11", "I11", "L11"):
        worksheet[coordinate] = None
    workbook.save(path)
    catalog = _catalog(tmp_path)
    group = scan_b_event_groups(path, catalog)[0]
    selected = catalog.exact("全国大学生数学竞赛")
    assert selected is not None
    assert group.pairing_status == "b2_only"
    assert event_needs_normalization(group) is True
    plan = b1_participation_payload(path, group, selected, "全国大学生数学竞赛（个人赛）")
    assert plan["available"] is True
    assert plan["target_row"] == 11

    add_b1_participation(
        path,
        group,
        selected,
        {
            "name": "全国大学生数学竞赛（个人赛）",
            "date": "2025-09-01",
            "contest_type": "学科竞赛（5分/次）",
            "completion": "统计学期内参与且完成",
            "proof": "B2证明.pdf",
        },
    )

    worksheet = load_workbook(path, data_only=False)["Sheet1"]
    assert [worksheet[cell].value for cell in ("C11", "E11", "G11", "I11", "L11")] == [
        "全国大学生数学竞赛（个人赛）",
        "2025-09-01",
        "学科竞赛（5分/次）",
        "统计学期内参与且完成",
        "B2证明.pdf",
    ]
    assert worksheet["K11"].value == "=2"


def test_c3_move_writes_only_inputs_preserves_formulas_and_clears_safe_b_fields(tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "table1.xlsx", title="校园文化艺术赛事")
    catalog = _catalog(tmp_path)
    group = scan_b_event_groups(path, catalog)[0]
    selected = catalog.exact("校园文化艺术赛事")
    assert selected is not None
    assert event_group_payload(path, group, catalog)["recommended"]["classification"] == "c3"
    plan = c3_conversion_payload(path, group, selected)
    assert plan["available"] is True
    assert plan["target_row"] == 19

    move_event_group_to_c3(
        path,
        group,
        selected,
        {
            "name": "校园文化艺术赛事",
            "date": "2025-09-01",
            "participation_score": "2",
            "award": "一等奖",
            "proof": "C3证明.pdf",
        },
    )
    worksheet = load_workbook(path, data_only=False)["Sheet1"]
    assert [worksheet[cell].value for cell in ("C19", "E19", "F19", "H19", "L19")] == [
        "校园文化艺术赛事",
        "2025-09-01",
        "2",
        "一等奖",
        "C3证明.pdf",
    ]
    assert [worksheet[cell].value for cell in ("G19", "J19", "K19", "M19", "N19")] == [
        "=1",
        "=0",
        "=0",
        "=F19+K19",
        "=M19",
    ]
    assert all(worksheet[cell].value is None for cell in ("C11", "E11", "G11", "I11", "L11", "C13", "D13", "E13", "G13", "J13", "K13", "L13"))
    assert worksheet["K11"].value == "=2"
    assert worksheet["M13"].value == "=5"


def test_no_credit_delete_keeps_formula_cells_and_removes_inputs(tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "table1.xlsx", title="测试训练营")
    catalog = _catalog(tmp_path)
    group = scan_b_event_groups(path, catalog)[0]

    assert clear_event_group(path, group)
    worksheet = load_workbook(path, data_only=False)["Sheet1"]
    assert worksheet["C11"].value is None
    assert worksheet["C13"].value is None
    assert worksheet["K11"].value == "=2"
    assert worksheet["M13"].value == "=5"


def test_c3_conversion_reuses_an_existing_same_name_row(tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "table1.xlsx", title="校园文化艺术赛事")
    workbook = load_workbook(path)
    worksheet = workbook["Sheet1"]
    worksheet["C19"] = "校园文化艺术赛事"
    worksheet["E19"] = "2025-08-01"
    worksheet["F19"] = 1
    worksheet["H19"] = "参与"
    worksheet["L19"] = "原C3证明.pdf"
    workbook.save(path)
    catalog = _catalog(tmp_path)
    group = scan_b_event_groups(path, catalog)[0]
    selected = catalog.exact("校园文化艺术赛事")
    assert selected is not None

    plan = c3_conversion_payload(path, group, selected)

    assert plan["available"] is True
    assert plan["target_mode"] == "existing"
    assert {field["key"]: field["value"] for field in plan["fields"]}["proof"] == "原C3证明.pdf"


def test_c3_conversion_reports_full_region_and_invalid_input_rolls_back(tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "table1.xlsx", title="校园文化艺术赛事")
    catalog = _catalog(tmp_path)
    group = scan_b_event_groups(path, catalog)[0]
    selected = catalog.exact("校园文化艺术赛事")
    assert selected is not None
    before = path.read_bytes()

    try:
        move_event_group_to_c3(path, group, selected, {"name": "", "date": "", "participation_score": "", "award": "", "proof": ""})
    except ValueError:
        pass
    else:  # pragma: no cover - validates transaction guard
        raise AssertionError("invalid C3 conversion should fail")
    assert path.read_bytes() == before

    workbook = load_workbook(path)
    worksheet = workbook["Sheet1"]
    for coordinate, value in {"C19": "其他活动", "E19": "2025-01-01", "F19": 1, "H19": "参与", "L19": "证明.pdf"}.items():
        worksheet[coordinate] = value
    workbook.save(path)
    full_plan = c3_conversion_payload(path, group, selected)
    assert full_plan == {"available": False, "reason": "C3 区域没有可用空行，请在 Excel 中移动后再上传。"}
