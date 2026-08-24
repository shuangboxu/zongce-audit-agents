from __future__ import annotations

import json
import re
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock

from backend.app import create_app
from backend.app.services.assistant_service import assistant_schema
from tests.test_assistant import _project


@pytest.fixture
def client(tmp_path):
    app = create_app({
        "TESTING": True,
        "MAX_UPLOAD_BYTES": 4 * 1024 * 1024,
        "MAX_TABLE2_FILES": 10,
        "REPAIR_JOB_DIR": str(tmp_path / "repair-jobs"),
        "ASSISTANT_RECALCULATE": False,
        "B_EVENT_CATALOG_PATH": None,
        "B_EVENT_ALIASES_PATH": None,
    })
    return app.test_client()


def _audit_result() -> dict:
    project = _project()
    resource_dir = Path(__file__).resolve().parents[1] / "backend" / "app" / "resources" / "templates" / "2025-v1"
    schema = assistant_schema({"ASSISTANT_TEMPLATE_DIR": str(resource_dir)})
    category_map = {entry["key"]: entry for entry in schema["categories"]}
    items = []
    for category_key, entries in project["entries"].items():
        category = category_map[category_key]
        for index, entry in enumerate(entries, start=1):
            items.append({
                "record_id": entry["id"],
                "source_confidence": "standard",
                "category": "B2" if category_key == "academic" else category_key.upper(),
                "category_key": category_key,
                "category_label": category["label"],
                "index": index,
                "proof_prefix": f"{category_key.upper()}-{index}",
                "proof_status": str(entry["values"].get("proof_status", "")),
                "fields": [
                    {"key": field["key"], "label": field["label"], "value": str(entry["values"].get(field["key"], ""))}
                    for field in category["fields"]
                ],
                "proof_files": [],
                "event_reference": {
                    "status": entry.get("event_match_status", "unlisted"),
                    "catalog_event_id": entry.get("catalog_event_id", ""),
                    "catalog_event_name": entry.get("catalog_event_name", ""),
                },
            })
    return {"student": project["student"], "items": items, "categories": {}}


def _decision(record_id: str, action: str, **values) -> dict:
    return {
        "adjudication_id": f"decision-{record_id}",
        "command_id": f"command-{record_id}",
        "source_record_id": record_id,
        "action": action,
        "field_patches": values.pop("field_patches", []),
        "reason": values.pop("reason", "脱敏审核原因"),
        "appeal_policy": values.pop("appeal_policy", "denied"),
        "status": values.pop("status", "final"),
        "updated_at": "2026-08-23T10:00:00+08:00",
        **values,
    }


def test_publication_recalculates_and_writes_redline_rich_text(client) -> None:
    result = _audit_result()
    response = client.post("/api/v1/counselor/publication", json={
        "schema_version": 1,
        "students": [{
            "result": result,
            "adjudications": [
                _decision("b1-1", "exclude"),
                _decision("b2-1", "amend", field_patches=[{
                    "field_key": "level", "label": "赛事级别", "before": "国家级", "after": "省部级",
                }]),
            ],
        }],
    })
    assert response.status_code == 200
    assert response.headers["X-Generated-Record-Count"] == "1"
    workbook = load_workbook(BytesIO(response.data), rich_text=True, data_only=False)
    assert "辅导员审核说明" not in workbook.sheetnames
    worksheet = workbook["Sheet1"]
    row = next(row for row in range(1, worksheet.max_row + 1) if str(worksheet.cell(row, 4).value) == result["student"]["student_id"])
    assert worksheet.cell(row, 10).value == 0
    assert isinstance(worksheet.cell(row, 9).value, CellRichText)
    assert any(isinstance(block, TextBlock) and bool(block.font.strike) for block in worksheet.cell(row, 9).value)
    assert isinstance(worksheet.cell(row, 11).value, CellRichText)
    assert any(isinstance(block, TextBlock) and bool(block.font.strike) for block in worksheet.cell(row, 11).value)
    assert any(isinstance(block, TextBlock) and block.font.color is not None and not bool(block.font.strike) for block in worksheet.cell(row, 11).value)
    b2_text = str(worksheet.cell(row, 11).value)
    assert "国家级 → 省部级" in b2_text
    assert "44.8分 → 25.6分" in b2_text
    assert "\n（辅导员审核：" in b2_text
    assert "\n\n2、" in b2_text
    assert worksheet.cell(row, 12).font.color.type == "rgb"
    assert worksheet.cell(row, 12).font.color.rgb == "FFFF0000"
    assert workbook["Sheet3"].sheet_state == "hidden"
    assert str(worksheet.print_area) == "'Sheet1'!$A$1:$V$4"
    assert worksheet.page_setup.orientation == "landscape"
    assert worksheet.page_setup.fitToWidth == 1
    workbook.close()


def test_publication_does_not_serialize_empty_inline_strings(client) -> None:
    result = _audit_result()
    result["items"] = [item for item in result["items"] if item["category_key"] not in {"b2", "academic", "c3"}]

    response = client.post("/api/v1/counselor/publication", json={
        "schema_version": 1,
        "students": [{"result": result, "adjudications": []}],
    })

    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as archive:
        worksheet_xml = archive.read("xl/worksheets/sheet2.xml").decode("utf-8")
    assert not re.search(r'<c\b[^>]*\bt="inlineStr"[^>]*>\s*</c>', worksheet_xml)
    assert not re.search(r'<c\b[^>]*\bt="inlineStr"[^>]*/>', worksheet_xml)


def test_publication_amends_b2_that_is_linked_to_b1(client) -> None:
    result = _audit_result()
    linked_b2 = next(item for item in result["items"] if item["record_id"] == "b2-1")
    linked_b2["event_reference"] = {
        **(linked_b2.get("event_reference") or {}),
        "status": "matched",
        "linked_b1_record": "b1-1",
    }

    response = client.post("/api/v1/counselor/publication", json={
        "schema_version": 1,
        "students": [{
            "result": result,
            "adjudications": [_decision("b2-1", "amend", field_patches=[{
                "field_key": "level", "label": "赛事级别", "before": "国家级", "after": "省部级",
            }])],
        }],
    })

    assert response.status_code == 200
    workbook = load_workbook(BytesIO(response.data), rich_text=True, data_only=False)
    row = next(row for row in range(1, workbook["Sheet1"].max_row + 1) if str(workbook["Sheet1"].cell(row, 4).value) == result["student"]["student_id"])
    assert isinstance(workbook["Sheet1"].cell(row, 11).value, CellRichText)
    workbook.close()


def test_publication_resolves_b1_display_number_to_stable_record_id(client) -> None:
    result = _audit_result()
    linked_b1 = next(item for item in result["items"] if item["record_id"] == "b1-1")
    linked_b2 = next(item for item in result["items"] if item["record_id"] == "b2-1")
    linked_b1["record_id"] = "stable-b1-uuid"
    linked_b1["event_reference"] = {
        **(linked_b1.get("event_reference") or {}),
        "record_number": "B1-1",
    }
    linked_b2["record_id"] = "stable-b2-uuid"
    linked_b2["event_reference"] = {
        **(linked_b2.get("event_reference") or {}),
        "status": "matched",
        "linked_b1_record": "B1-1",
    }

    response = client.post("/api/v1/counselor/publication", json={
        "schema_version": 1,
        "students": [{
            "result": result,
            "adjudications": [_decision("stable-b2-uuid", "amend", field_patches=[{
                "field_key": "level", "label": "赛事级别", "before": "国家级", "after": "省部级",
            }])],
        }],
    })

    assert response.status_code == 200, response.json
    workbook = load_workbook(BytesIO(response.data), rich_text=True, data_only=False)
    row = next(row for row in range(1, workbook["Sheet1"].max_row + 1) if str(workbook["Sheet1"].cell(row, 4).value) == result["student"]["student_id"])
    assert isinstance(workbook["Sheet1"].cell(row, 11).value, CellRichText)
    workbook.close()


def test_publication_ignores_unlinked_b2_display_sentinel(client) -> None:
    result = _audit_result()
    b2_item = next(item for item in result["items"] if item["record_id"] == "b2-1")
    b2_item["event_reference"] = {
        **(b2_item.get("event_reference") or {}),
        "status": "unlisted",
        "linked_b1_record": "无",
    }

    response = client.post("/api/v1/counselor/publication", json={
        "schema_version": 1,
        "students": [{"result": result, "adjudications": []}],
    })

    assert response.status_code == 200


def test_publication_treats_an_unresolved_appeal_as_waived(client) -> None:
    response = client.post("/api/v1/counselor/publication", json={
        "schema_version": 1,
        "students": [{
            "result": _audit_result(),
            "adjudications": [_decision("b1-1", "return_for_appeal", status="awaiting_appeal", appeal_policy="allowed")],
        }],
    })
    assert response.status_code == 200
    workbook = load_workbook(BytesIO(response.data), rich_text=True, data_only=False)
    worksheet = workbook["Sheet1"]
    row = next(row for row in range(1, worksheet.max_row + 1) if str(worksheet.cell(row, 4).value) == "1120240001")
    assert worksheet.cell(row, 10).value == 5
    workbook.close()


def test_publication_accepts_an_empty_adjudication_reason(client) -> None:
    response = client.post("/api/v1/counselor/publication", json={
        "schema_version": 1,
        "students": [{
            "result": _audit_result(),
            "adjudications": [_decision("b1-1", "exclude", reason="", appeal_policy="denied")],
        }],
    })
    assert response.status_code == 200
    workbook = load_workbook(BytesIO(response.data), rich_text=True, data_only=False)
    worksheet = workbook["Sheet1"]
    row = next(row for row in range(1, worksheet.max_row + 1) if str(worksheet.cell(row, 4).value) == "1120240001")
    assert "辅导员审核：" not in str(worksheet.cell(row, 9).value)
    workbook.close()


def test_publication_applies_a_final_profile_amendment_without_appeal(client) -> None:
    result = _audit_result()
    source_major = result["student"]["major"]
    decision = _decision("profile", "amend", reason="", field_patches=[{
        "field_key": "major", "label": "专业", "before": source_major, "after": "软件工程",
    }])
    decision.pop("appeal_policy")

    response = client.post("/api/v1/counselor/publication", json={
        "schema_version": 1,
        "students": [{"result": result, "adjudications": [decision]}],
    })

    assert response.status_code == 200, response.json
    workbook = load_workbook(BytesIO(response.data), rich_text=True, data_only=False)
    worksheet = workbook["Sheet1"]
    row = next(row for row in range(1, worksheet.max_row + 1) if str(worksheet.cell(row, 4).value) == result["student"]["student_id"])
    assert isinstance(worksheet.cell(row, 8).value, CellRichText)
    assert source_major in str(worksheet.cell(row, 8).value)
    assert "软件工程" in str(worksheet.cell(row, 8).value)
    assert any(isinstance(block, TextBlock) and bool(block.font.strike) for block in worksheet.cell(row, 8).value)
    workbook.close()


def test_publication_splits_different_terms_and_grades_into_separate_sheets(client) -> None:
    first = _audit_result()
    second = _audit_result()
    second["student"] = {
        **second["student"], "term": "2023-2024(2)", "grade": "2023级", "class_name": "睿信2301", "student_id": "1120230002",
    }
    response = client.post("/api/v1/counselor/publication", json={
        "schema_version": 1,
        "students": [{"result": first, "adjudications": []}, {"result": second, "adjudications": []}],
    })
    assert response.status_code == 200
    workbook = load_workbook(BytesIO(response.data), rich_text=True, data_only=False)
    data_sheets = [sheet for sheet in workbook.worksheets if sheet.title != "Sheet3"]
    assert len(data_sheets) == 2
    assert {str(sheet.cell(4, 4).value) for sheet in data_sheets} == {"1120240001", "1120230002"}
    assert all(str(sheet.cell(4, 22).value).startswith("=SUM(") for sheet in data_sheets)
    workbook.close()


@pytest.mark.parametrize(("sort_by", "expected_ids"), [
    ("keep", ["1120240003", "1120240001"]),
    ("student_id", ["1120240001", "1120240003"]),
])
def test_publication_supports_counselor_selected_student_order(client, sort_by: str, expected_ids: list[str]) -> None:
    first = _audit_result()
    first["student"] = {**first["student"], "name": "测试丙", "student_id": "1120240003"}
    second = _audit_result()
    second["student"] = {**second["student"], "name": "测试甲", "student_id": "1120240001"}

    response = client.post("/api/v1/counselor/publication", json={
        "schema_version": 1,
        "sort_by": sort_by,
        "students": [
            {"result": first, "adjudications": []},
            {"result": second, "adjudications": []},
        ],
    })

    assert response.status_code == 200
    workbook = load_workbook(BytesIO(response.data), data_only=False)
    worksheet = workbook["Sheet1"]
    actual_ids = [
        str(worksheet.cell(row, 4).value)
        for row in range(4, worksheet.max_row + 1)
        if worksheet.cell(row, 4).value
    ]
    assert actual_ids == expected_ids
    assert [worksheet.cell(row, 1).value for row in range(4, 6)] == [1, 2]
    workbook.close()


def test_publication_rejects_an_unknown_student_order(client) -> None:
    response = client.post("/api/v1/counselor/publication", json={
        "schema_version": 1,
        "sort_by": "unknown",
        "students": [{"result": _audit_result(), "adjudications": []}],
    })

    assert response.status_code == 400
    assert response.json["code"] == "INVALID_REQUEST"
    assert response.json["details"] == {"field": "sort_by", "reason": "unsupported_value"}


def test_fill_assistant_accepts_appeal_project_from_an_older_profile_scope(client) -> None:
    project = _project()
    project["student"] = {
        **project["student"], "term": "2023-2024(2)", "grade": "2023级", "class_name": "睿信2301", "student_id": "1120230002",
    }
    project["appeal"] = {
        "schema_version": 1, "appeal_id": "appeal-older-scope", "source_revision_id": "revision-1",
        "student_key": "2023-2024(2)::1120230002", "target_record_ids": ["b2-1"], "issued_at": "2026-08-23T00:00:00Z",
    }
    response = client.post("/api/v1/assistant/generate", data={"project": json.dumps(project, ensure_ascii=False)})
    assert response.status_code == 200
