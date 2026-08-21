from __future__ import annotations

from datetime import datetime
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from openpyxl import load_workbook
from openpyxl.worksheet.datavalidation import DataValidation

from backend.app import create_app
from backend.app.services import table2_service
from .factories import TABLE2_HEADERS, build_b_event_catalog, build_event_table1, build_table1, build_table2_template


@pytest.fixture
def client(tmp_path: Path):
    template = build_table2_template(tmp_path / "table2-template.xlsx")
    app = create_app(
        {
            "TESTING": True,
            "TABLE2_TEMPLATE_PATH": str(template),
            "MAX_UPLOAD_BYTES": 1024 * 1024,
            "MAX_TABLE2_FILES": 3,
            "REPAIR_JOB_DIR": str(tmp_path / "repair-jobs"),
            "REPAIR_SESSION_TTL_SECONDS": 3600,
            "REPAIR_RECALCULATE": False,
            "B_EVENT_CATALOG_PATH": None,
            "B_EVENT_ALIASES_PATH": None,
        }
    )
    return app.test_client()


@pytest.fixture
def event_client(tmp_path: Path):
    template = build_table2_template(tmp_path / "event-table2-template.xlsx")
    catalog = build_b_event_catalog(tmp_path / "event-catalog.json")
    app = create_app(
        {
            "TESTING": True,
            "TABLE2_TEMPLATE_PATH": str(template),
            "MAX_UPLOAD_BYTES": 1024 * 1024,
            "MAX_TABLE2_FILES": 3,
            "REPAIR_JOB_DIR": str(tmp_path / "event-repair-jobs"),
            "REPAIR_SESSION_TTL_SECONDS": 3600,
            "REPAIR_RECALCULATE": False,
            "B_EVENT_CATALOG_PATH": str(catalog),
            "B_EVENT_ALIASES_PATH": None,
        }
    )
    return app.test_client()


def _table1_upload(tmp_path: Path, *, warning: bool = False) -> tuple[BytesIO, str]:
    path = build_table1(tmp_path / "valid-table1.xlsx")
    workbook = load_workbook(path)
    workbook["Sheet1"]["B2"] = "睿信2025级"
    if warning:
        workbook["Sheet1"].cell(11, 12).value = None
    workbook.save(path)
    return BytesIO(path.read_bytes()), "student-table1.xlsx"


def _table2_upload(tmp_path: Path) -> tuple[BytesIO, str]:
    path = build_table2_template(tmp_path / "table2.xlsx")
    workbook = load_workbook(path)
    worksheet = workbook["Sheet1"]
    worksheet["B2"] = "睿信2025级"
    for column, header in enumerate(TABLE2_HEADERS, start=1):
        worksheet.cell(3, column).value = header
    worksheet.cell(5, 1).value = 1
    worksheet.cell(5, 3).value = "测试甲"
    worksheet.cell(5, 4).value = "900000001"
    worksheet.cell(5, 13).value = 2
    workbook.save(path)
    return BytesIO(path.read_bytes()), "class-table2.xlsx"


def _repair_table1_upload(tmp_path: Path) -> tuple[BytesIO, str]:
    path = build_table1(tmp_path / "repair-table1.xlsx")
    workbook = load_workbook(path)
    worksheet = workbook["Sheet1"]
    headers = {
        "C10": "实践创新赛事名称",
        "E10": "赛事开始时间",
        "G10": "竞赛类型",
        "I10": "完成情况",
        "K10": "得分",
        "L10": "证明材料",
    }
    for coordinate, value in headers.items():
        worksheet[coordinate] = value
    for merged_range in ("C10:D10", "E10:F10", "G10:H10", "I10:J10", "C11:D11", "E11:F11", "G11:H11", "I11:J11"):
        worksheet.merge_cells(merged_range)
    worksheet["E11"] = datetime(2025, 12, 1)
    worksheet["E11"].number_format = "yyyy-mm"
    worksheet["I11"] = None
    validation = DataValidation(type="list", formula1='"已完成,进行中"', allow_blank=True)
    worksheet.add_data_validation(validation)
    validation.add(worksheet["I11"])
    workbook.save(path)
    return BytesIO(path.read_bytes()), "repair-table1.xlsx"


def _extended_dropdown_table1_upload(tmp_path: Path) -> tuple[BytesIO, str]:
    """Build a deidentified workbook whose proof dropdown exists only as x14 OOXML."""
    path = build_table1(tmp_path / "extended-dropdown-table1.xlsx")
    workbook = load_workbook(path)
    worksheet = workbook["Sheet1"]
    worksheet["C21"] = "测试志愿活动"
    worksheet["F21"] = datetime(2025, 12, 1)
    worksheet["H21"] = 3
    worksheet["J21"] = 0.3
    worksheet["L21"] = None
    options = workbook.create_sheet("Sheet2")
    options["A1"] = "纸质证明"
    options["A2"] = "电子证明"
    workbook.save(path)

    with ZipFile(path, "r") as archive:
        members = [(info, archive.read(info.filename)) for info in archive.infolist()]
    worksheet_part = "xl/worksheets/sheet1.xml"
    worksheet_xml = next(data for info, data in members if info.filename == worksheet_part)
    extension = (
        b'<extLst><ext uri="{CCE6A557-97BC-4B89-ADB6-D9C93CAAB3DF}" '
        b'xmlns:x14="http://schemas.microsoft.com/office/spreadsheetml/2009/9/main">'
        b'<x14:dataValidations count="1" xmlns:xm="http://schemas.microsoft.com/office/excel/2006/main">'
        b'<x14:dataValidation type="list" allowBlank="1" showInputMessage="1" showErrorMessage="1">'
        b'<x14:formula1><xm:f>Sheet2!$A$1:$A$2</xm:f></x14:formula1><xm:sqref>L21</xm:sqref>'
        b'</x14:dataValidation></x14:dataValidations></ext></extLst>'
    )
    worksheet_xml = worksheet_xml.replace(b"</worksheet>", extension + b"</worksheet>")
    rewritten = path.with_suffix(".rewritten.xlsx")
    with ZipFile(rewritten, "w", compression=ZIP_DEFLATED) as output:
        for info, data in members:
            output.writestr(info, worksheet_xml if info.filename == worksheet_part else data)
    rewritten.replace(path)
    return BytesIO(path.read_bytes()), "extended-dropdown-table1.xlsx"


def _download_name(content_disposition: str) -> str:
    return unquote(content_disposition.split("filename*=UTF-8''", maxsplit=1)[1])


def test_health_returns_request_id(client) -> None:
    response = client.get("/api/v1/health", headers={"X-Request-Id": "test_req_123"})

    assert response.status_code == 200
    assert response.json["status"] == "ok"
    assert response.headers["X-Request-Id"] == "test_req_123"
    assert response.headers["Cache-Control"] == "no-store"


def test_student_generation_returns_workbook_and_safe_metadata(client, tmp_path: Path) -> None:
    upload, name = _table1_upload(tmp_path)
    response = client.post("/api/v1/student/table2", data={"table1_file": (upload, name)})

    assert response.status_code == 200
    assert response.mimetype == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert response.headers["X-Workbook-Warning-Count"] == "0"
    assert response.headers["X-Generated-Record-Count"] == "1"
    assert _download_name(response.headers["Content-Disposition"]) == "测试甲2025级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx"
    assert name not in response.headers["Content-Disposition"]


def test_student_generation_discovers_local_default_template(monkeypatch, tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    build_table2_template(raw_dir / "张三+默认表2模板.xlsx")
    monkeypatch.setattr(table2_service, "LOCAL_TEMPLATE_DIR", raw_dir)
    app = create_app(
        {
            "TESTING": True,
            "TABLE2_TEMPLATE_PATH": None,
            "MAX_UPLOAD_BYTES": 1024 * 1024,
            "MAX_TABLE2_FILES": 3,
        }
    )
    upload, name = _table1_upload(tmp_path)

    response = app.test_client().post("/api/v1/student/table2", data={"table1_file": (upload, name)})

    assert response.status_code == 200
    workbook = load_workbook(BytesIO(response.data), data_only=False)
    assert workbook["Sheet1"]["V4"].value == "=SUM(O4,Q4,S4,U4)"


def test_student_warnings_require_explicit_confirmation(client, tmp_path: Path) -> None:
    upload, name = _table1_upload(tmp_path, warning=True)
    response = client.post("/api/v1/student/table2", data={"table1_file": (upload, name)})

    assert response.status_code == 409
    assert response.json["code"] == "TABLE1_WARNINGS_REQUIRE_CONFIRMATION"
    assert response.json["details"]["can_continue"] is True
    assert response.json["details"]["warnings"]
    assert name not in str(response.json)

    confirmed_upload, confirmed_name = _table1_upload(tmp_path, warning=True)
    confirmed = client.post(
        "/api/v1/student/table2",
        data={"table1_file": (confirmed_upload, confirmed_name), "accept_warnings": "true"},
    )
    assert confirmed.status_code == 200
    assert confirmed.headers["X-Workbook-Warning-Count"] == "1"


def test_student_can_repair_dropdown_issue_and_download_both_workbooks(client, tmp_path: Path) -> None:
    upload, name = _repair_table1_upload(tmp_path)
    created = client.post("/api/v1/student/repair-sessions", data={"table1_file": (upload, name)})

    assert created.status_code == 201
    session = created.json
    issue = next(item for item in session["issues"] if item["cell"] == "I11")
    assert issue["editor"]["type"] == "select"
    assert issue["editor"]["options"] == ["已完成", "进行中"]
    assert issue["preview"]["data_row"] == 11
    assert any(column["target"] for column in issue["preview"]["columns"])
    assert [column["column"] for column in issue["preview"]["columns"]] == ["C:D", "E:F", "G:H", "I:J", "K", "L"]
    assert [column["span"] for column in issue["preview"]["columns"]] == [2, 2, 2, 2, 1, 1]
    preview = {column["column"]: column["value"] for column in issue["preview"]["columns"]}
    assert preview["E:F"] == "2025-12"

    invalid = client.patch(
        f"/api/v1/student/repair-sessions/{session['session_id']}/issues/{issue['issue_id']}",
        json={"action": "set", "value": "自由填写"},
    )
    assert invalid.status_code == 400
    assert invalid.json["code"] == "REPAIR_VALUE_INVALID"

    repaired = client.patch(
        f"/api/v1/student/repair-sessions/{session['session_id']}/issues/{issue['issue_id']}",
        json={"action": "set", "value": "已完成"},
    )
    assert repaired.status_code == 200
    assert repaired.json["counts"]["pending"] == 0
    assert repaired.json["counts"]["fixed"] == 1

    finalized = client.post(f"/api/v1/student/repair-sessions/{session['session_id']}/finalize")
    assert finalized.status_code == 200
    assert finalized.json["status"] == "ready"

    table1 = client.get(finalized.json["downloads"]["table1"])
    table2 = client.get(finalized.json["downloads"]["table2"])
    bundle = client.get(finalized.json["downloads"]["all"])
    assert table1.status_code == 200
    assert table2.status_code == 200
    assert bundle.status_code == 200
    assert _download_name(table1.headers["Content-Disposition"]) == "测试甲2025级表1：北京理工大学睿信书院综合测评表.xlsx"
    assert _download_name(table2.headers["Content-Disposition"]) == "测试甲2025级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx"
    assert _download_name(bundle.headers["Content-Disposition"]) == "测试甲+900000001.zip"
    with ZipFile(BytesIO(bundle.data)) as archive:
        assert archive.namelist() == [
            "测试甲2025级表1：北京理工大学睿信书院综合测评表.xlsx",
            "测试甲2025级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx",
        ]
    repaired_workbook = load_workbook(BytesIO(table1.data), data_only=False)
    assert repaired_workbook["Sheet1"]["I11"].value == "已完成"
    assert repaired_workbook["Sheet1"]["K11"].value == 2
    assert repaired_workbook["Sheet1"]["L11"].value == "证明.pdf"
    assert "I11:J11" in {str(merged_range) for merged_range in repaired_workbook["Sheet1"].merged_cells.ranges}
    generated_workbook = load_workbook(BytesIO(table2.data), data_only=False)
    assert generated_workbook["Sheet1"]["C4"].value == "测试甲"


def test_student_can_repair_x14_extension_dropdown_issue(client, tmp_path: Path) -> None:
    upload, name = _extended_dropdown_table1_upload(tmp_path)
    created = client.post("/api/v1/student/repair-sessions", data={"table1_file": (upload, name)})

    assert created.status_code == 201
    session = created.json
    issue = next(item for item in session["issues"] if item["cell"] == "L21")
    assert issue["field_label"] == "证明材料"
    assert issue["editor"]["type"] == "select"
    assert issue["editor"]["options"] == ["纸质证明", "电子证明"]

    invalid = client.patch(
        f"/api/v1/student/repair-sessions/{session['session_id']}/issues/{issue['issue_id']}",
        json={"action": "set", "value": "自由填写"},
    )
    assert invalid.status_code == 400
    assert invalid.json["code"] == "REPAIR_VALUE_INVALID"

    repaired = client.patch(
        f"/api/v1/student/repair-sessions/{session['session_id']}/issues/{issue['issue_id']}",
        json={"action": "set", "value": "电子证明"},
    )
    assert repaired.status_code == 200
    assert repaired.json["counts"]["fixed"] == 1


def test_repair_session_reports_partial_row_without_primary_name(client, tmp_path: Path) -> None:
    path = build_table1(tmp_path / "partial-row-table1.xlsx")
    workbook = load_workbook(path)
    worksheet = workbook["Sheet1"]
    worksheet.cell(19, 6).value = 3
    worksheet.cell(19, 7).value = "团队队长/系数1"
    worksheet.cell(19, 8).value = "校级一等奖"
    worksheet.cell(19, 12).value = "证明.pdf"
    workbook.save(path)

    created = client.post(
        "/api/v1/student/repair-sessions",
        data={"table1_file": (BytesIO(path.read_bytes()), "partial-row-table1.xlsx")},
    )

    assert created.status_code == 201
    assert created.json["status"] == "repair_fields"
    assert {issue["cell"] for issue in created.json["issues"]} >= {"C19", "E19"}


def test_student_can_skip_repair_issue_before_finalizing(client, tmp_path: Path) -> None:
    upload, name = _repair_table1_upload(tmp_path)
    created = client.post("/api/v1/student/repair-sessions", data={"table1_file": (upload, name)})
    session = created.json
    issue = next(item for item in session["issues"] if item["cell"] == "I11")

    skipped = client.patch(
        f"/api/v1/student/repair-sessions/{session['session_id']}/issues/{issue['issue_id']}",
        json={"action": "skip"},
    )

    assert skipped.status_code == 200
    assert skipped.json["counts"]["pending"] == 0
    assert skipped.json["counts"]["skipped"] == 1


def test_event_workflow_normalizes_checks_fields_and_keeps_original_immutable(event_client, tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "event-table1.xlsx", formula_scores=False)
    created = event_client.post(
        "/api/v1/student/repair-sessions",
        data={"table1_file": (BytesIO(path.read_bytes()), "event-table1.xlsx")},
    )
    assert created.status_code == 201
    session = created.json
    assert session["status"] == "normalize_event_names"
    item = session["event_workflow"]["current"]
    assert item["original_title"] == "2025年全国大学生数学竞赛"
    assert item["recommended"]["canonical_name"] == "全国大学生数学竞赛"

    search = event_client.get(f"/api/v1/student/repair-sessions/{session['session_id']}/events/search?q=数学竞赛")
    assert search.status_code == 200
    assert search.json["options"][0]["canonical_name"] == "全国大学生数学竞赛"

    location_names = {
        "C11": "全国大学生数学竞赛（参与）",
        "C13": "全国大学生数学竞赛（获奖）",
    }
    invalid_names = event_client.patch(
        f"/api/v1/student/repair-sessions/{session['session_id']}/events/{item['event_item_id']}",
        json={
            "action": "normalize",
            "selected_event_id": item["recommended"]["event_id"],
            "location_names": {"C999": "不应写入其他单元格"},
        },
    )
    assert invalid_names.status_code == 400
    assert invalid_names.json["code"] == "EVENT_DECISION_INVALID"

    normalized = event_client.patch(
        f"/api/v1/student/repair-sessions/{session['session_id']}/events/{item['event_item_id']}",
        json={
            "action": "normalize",
            "selected_event_id": item["recommended"]["event_id"],
            "location_names": location_names,
        },
    )
    assert normalized.status_code == 200
    session = normalized.json
    assert session["status"] == "review_event_fields"
    assert session["workbook_changed"] is True
    assert session["consistency"]["current"]["event_name"] == "全国大学生数学竞赛"

    checked_fields = []
    while session["status"] == "review_event_fields":
        issue = session["consistency"]["current"]
        checked_fields.append(issue["field"])
        changed = event_client.patch(
            f"/api/v1/student/repair-sessions/{session['session_id']}/event-checks/{issue['issue_id']}",
            json={"action": "set", "value": issue["expected_values"][0]},
        )
        assert changed.status_code == 200
        session = changed.json
    assert set(checked_fields) == {"b1_type", "b2_level"}
    assert session["status"] == "ready_to_finalize"

    finalized = event_client.post(f"/api/v1/student/repair-sessions/{session['session_id']}/finalize")
    assert finalized.status_code == 200
    corrected = event_client.get(finalized.json["downloads"]["table1"])
    worksheet = load_workbook(BytesIO(corrected.data), data_only=False)["Sheet1"]
    assert worksheet["C11"].value == location_names["C11"]
    assert worksheet["C13"].value == location_names["C13"]
    assert worksheet["G11"].value == "学科竞赛（5分/次）"
    assert worksheet["E13"].value == "国家级"

    original_path = next((tmp_path / "event-repair-jobs").glob("*/original-table1.xlsx"))
    assert load_workbook(original_path, data_only=False)["Sheet1"]["C11"].value == "2025年全国大学生数学竞赛"


def test_exact_catalog_event_skips_name_confirmation_but_keeps_field_checks(event_client, tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "exact-event-table1.xlsx", title="全国大学生数学竞赛", formula_scores=False)

    created = event_client.post(
        "/api/v1/student/repair-sessions",
        data={"table1_file": (BytesIO(path.read_bytes()), "exact-event-table1.xlsx")},
    )

    assert created.status_code == 201
    assert created.json["status"] == "review_event_fields"
    assert created.json["event_workflow"]["current"] is None
    assert created.json["event_workflow"]["counts"]["total"] == 0
    assert created.json["consistency"]["current"] is not None


def test_event_workflow_can_keep_custom_name_or_undo_normalization(event_client, tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "custom-event-table1.xlsx", formula_scores=False)
    created = event_client.post(
        "/api/v1/student/repair-sessions",
        data={"table1_file": (BytesIO(path.read_bytes()), "custom-event-table1.xlsx")},
    ).json
    item = created["event_workflow"]["current"]

    normalized = event_client.patch(
        f"/api/v1/student/repair-sessions/{created['session_id']}/events/{item['event_item_id']}",
        json={"action": "normalize", "selected_event_id": item["recommended"]["event_id"]},
    ).json
    assert normalized["can_undo"] is True
    consistency = normalized["consistency"]["current"]
    invalid = event_client.patch(
        f"/api/v1/student/repair-sessions/{created['session_id']}/event-checks/{consistency['issue_id']}",
        json={"action": "set", "value": "不在名单中的值"},
    )
    assert invalid.status_code == 400
    undone = event_client.post(f"/api/v1/student/repair-sessions/{created['session_id']}/undo")
    assert undone.status_code == 200
    assert undone.json["status"] == "normalize_event_names"
    assert undone.json["workbook_changed"] is False

    kept = event_client.patch(
        f"/api/v1/student/repair-sessions/{created['session_id']}/events/{item['event_item_id']}",
        json={"action": "keep"},
    )
    assert kept.status_code == 200
    assert kept.json["status"] == "ready_to_finalize"
    assert kept.json["workbook_changed"] is False


def test_b2_only_event_can_create_b1_and_continue_with_catalog_checks(event_client, tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "b2-only-event.xlsx", title="全国大学生数学竞赛", formula_scores=False)
    workbook = load_workbook(path)
    worksheet = workbook["Sheet1"]
    for coordinate in ("C11", "E11", "G11", "I11", "L11"):
        worksheet[coordinate] = None
    workbook.save(path)
    created = event_client.post(
        "/api/v1/student/repair-sessions",
        data={"table1_file": (BytesIO(path.read_bytes()), "b2-only-event.xlsx")},
    )
    assert created.status_code == 201
    session = created.json
    while session["status"] == "repair_fields":
        issue = next(issue for issue in session["issues"] if issue["status"] == "pending")
        session = event_client.patch(
            f"/api/v1/student/repair-sessions/{session['session_id']}/issues/{issue['issue_id']}",
            json={"action": "skip"},
        ).json
    item = session["event_workflow"]["current"]
    assert item["pairing_status"] == "b2_only"
    selected = item["recommended"]
    custom_name = "全国大学生数学竞赛（个人赛）"
    plan = event_client.get(
        f"/api/v1/student/repair-sessions/{session['session_id']}/events/{item['event_item_id']}/b1-participation"
        f"?selected_event_id={selected['event_id']}&custom_name={custom_name}"
    )
    assert plan.status_code == 200
    values = {field["key"]: field["value"] for field in plan.json["fields"]}
    values["completion"] = "统计学期内参与且完成"

    normalized = event_client.patch(
        f"/api/v1/student/repair-sessions/{session['session_id']}/events/{item['event_item_id']}",
        json={
            "action": "normalize",
            "selected_event_id": selected["event_id"],
            "custom_name": custom_name,
            "participation_action": "create_b1",
            "values": values,
        },
    )

    assert normalized.status_code == 200
    assert normalized.json["status"] == "review_event_fields"
    working_path = next((tmp_path / "event-repair-jobs").glob("*/working-table1.xlsx"))
    worksheet = load_workbook(working_path, data_only=False)["Sheet1"]
    assert worksheet["C11"].value == custom_name
    assert worksheet["C13"].value == custom_name
    assert worksheet["K11"].value == 2


def test_b2_only_event_can_be_marked_as_previously_credited(event_client, tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "b2-previous-year.xlsx", title="全国大学生数学竞赛", formula_scores=False)
    workbook = load_workbook(path)
    worksheet = workbook["Sheet1"]
    for column in range(3, 16):
        worksheet.cell(11, column).value = None
    workbook.save(path)
    created = event_client.post(
        "/api/v1/student/repair-sessions",
        data={"table1_file": (BytesIO(path.read_bytes()), "b2-previous-year.xlsx")},
    ).json
    item = created["event_workflow"]["current"]

    response = event_client.patch(
        f"/api/v1/student/repair-sessions/{created['session_id']}/events/{item['event_item_id']}",
        json={
            "action": "normalize",
            "selected_event_id": item["recommended"]["event_id"],
            "participation_action": "previous_year",
        },
    )

    assert response.status_code == 200
    assert response.json["status"] == "review_event_fields"
    working_path = next((tmp_path / "event-repair-jobs").glob("*/working-table1.xlsx"))
    assert load_workbook(working_path, data_only=False)["Sheet1"]["C11"].value is None


def test_possible_b1_b2_pair_can_be_split_before_normalization(event_client, tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "possible-pair.xlsx", title="全国大学生数学竞赛", formula_scores=False)
    workbook = load_workbook(path)
    workbook["Sheet1"]["C13"] = "全国大学生数学比赛"
    workbook.save(path)
    created = event_client.post(
        "/api/v1/student/repair-sessions",
        data={"table1_file": (BytesIO(path.read_bytes()), "possible-pair.xlsx")},
    ).json
    item = created["event_workflow"]["current"]
    assert item["pairing_status"] == "possible_pair"

    separated = event_client.patch(
        f"/api/v1/student/repair-sessions/{created['session_id']}/events/{item['event_item_id']}",
        json={"action": "separate"},
    )

    assert separated.status_code == 200
    assert separated.json["event_workflow"]["current"]["pairing_status"] == "b2_only"


def test_b2_only_event_can_link_an_existing_b1_row(event_client, tmp_path: Path) -> None:
    path = build_event_table1(tmp_path / "link-existing-b1.xlsx", title="全国大学生数学竞赛", formula_scores=False)
    workbook = load_workbook(path)
    workbook["Sheet1"]["C11"] = "全国大学生创新实践赛"
    workbook.save(path)
    created = event_client.post(
        "/api/v1/student/repair-sessions",
        data={"table1_file": (BytesIO(path.read_bytes()), "link-existing-b1.xlsx")},
    ).json
    item = created["event_workflow"]["current"]
    assert item["pairing_status"] == "b2_only"
    assert len(item["b1_link_candidates"]) == 1
    linked_id = item["b1_link_candidates"][0]["event_item_id"]
    custom_name = "全国大学生数学竞赛（团队赛）"

    linked = event_client.patch(
        f"/api/v1/student/repair-sessions/{created['session_id']}/events/{item['event_item_id']}",
        json={
            "action": "normalize",
            "selected_event_id": item["recommended"]["event_id"],
            "custom_name": custom_name,
            "participation_action": "link_existing",
            "linked_b1_event_item_id": linked_id,
        },
    )

    assert linked.status_code == 200
    assert linked.json["status"] == "review_event_fields"
    working_path = next((tmp_path / "event-repair-jobs").glob("*/working-table1.xlsx"))
    worksheet = load_workbook(working_path, data_only=False)["Sheet1"]
    assert worksheet["C11"].value == custom_name
    assert worksheet["C13"].value == custom_name


def test_invalid_upload_returns_json_without_filename(client) -> None:
    response = client.post(
        "/api/v1/student/table2",
        data={"table1_file": (BytesIO(b"not an excel file"), "private-name.pdf")},
    )

    assert response.status_code == 415
    assert response.is_json
    assert response.json["code"] == "UNSUPPORTED_FILE_TYPE"
    assert "private-name.pdf" not in str(response.json)


def test_invalid_boolean_uses_safe_json_error(client, tmp_path: Path) -> None:
    upload, name = _table1_upload(tmp_path)
    response = client.post("/api/v1/student/table2", data={"table1_file": (upload, name), "accept_warnings": "yes"})
    assert response.status_code == 400
    assert response.json["code"] == "INVALID_REQUEST"


def test_merge_endpoints_validate_sort_and_return_role_specific_download(client, tmp_path: Path) -> None:
    upload, name = _table2_upload(tmp_path)
    response = client.post("/api/v1/leader/table2-merge", data={"table2_files": (upload, name), "sort_by": "student_id"})

    assert response.status_code == 200
    assert response.headers["X-Merged-Record-Count"] == "1"
    assert _download_name(response.headers["Content-Disposition"]) == "班级表2汇总.xlsx"

    bad_upload, bad_name = _table2_upload(tmp_path)
    invalid = client.post("/api/v1/counselor/table2-merge", data={"table2_files": (bad_upload, bad_name), "sort_by": "wrong"})
    assert invalid.status_code == 400
    assert invalid.json["code"] == "INVALID_REQUEST"
