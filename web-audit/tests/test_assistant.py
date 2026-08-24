from __future__ import annotations

import json
import tempfile
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook
from PIL import Image

from backend.app import create_app
from backend.app.services import assistant_service, ocr_job_service, proof_marking_service
from backend.app.services.resource_capacity import ResourceSnapshot, calculate_worker_capacity
from zongce_fill_table2.table1_repair import _resolve_libreoffice
from zongce_fill_table2.fill_project import ASSISTANT_FORMAT_PROPERTY, ASSISTANT_RECORD_COMMENT_HEADER


@pytest.fixture
def client(tmp_path: Path):
    app = create_app(
        {
            "TESTING": True,
            "MAX_UPLOAD_BYTES": 4 * 1024 * 1024,
            "MAX_TABLE2_FILES": 10,
            "REPAIR_JOB_DIR": str(tmp_path / "repair-jobs"),
            "OCR_JOB_DIR": str(tmp_path / "ocr-jobs"),
            "PDF_OCR_ENABLED": True,
            "PDF_OCR_MAX_FILE_BYTES": 2 * 1024 * 1024,
            "PDF_OCR_MAX_PAGES_PER_JOB": 3,
            "ASSISTANT_RECALCULATE": False,
            "B_EVENT_CATALOG_PATH": None,
            "B_EVENT_ALIASES_PATH": None,
        }
    )
    return app.test_client()


def _project() -> dict:
    proof = {"name": "B1-1.pdf", "type": "application/pdf", "size": 120, "sha256": "a" * 64}
    return {
        "schema_version": 1,
        "project_id": "test-project",
        "template_version": "2025-v1",
        "student": {
            "term": "2024-2025(2)",
            "name": "测试同学",
            "student_id": "1120240001",
            "grade": "2024级",
            "class_name": "睿信2401",
            "major": "数据科学与大数据技术（全英文教学专业）",
            "advisor": "赵宏亚",
        },
        "entries": {
            "b1": [{
                "id": "b1-1",
                "catalog_event_id": "event-1",
                "catalog_event_name": "全国大学生数学竞赛",
                "event_match_status": "matched",
                "values": {
                    "name": "全国大学生数学竞赛",
                    "date": "2025-09",
                    "contest_type": "学科竞赛（5分/次）",
                    "completion": "统计学期内 参与且完成",
                    "proof_status": "有电子证明",
                },
                "proofs": [proof],
            }],
            "b2": [{
                "id": "b2-1",
                "linked_b1_id": "b1-1",
                "b1_resolution": "linked",
                "catalog_event_id": "event-1",
                "catalog_event_name": "全国大学生数学竞赛",
                "event_match_status": "matched",
                "values": {
                    "name": "全国大学生数学竞赛",
                    "date": "2025-09",
                    "level": "国家级",
                    "rank": "二等奖（第二三名）/系数0.8",
                    "participation": "第2/3作者/系数0.8",
                    "proof_status": "有电子证明",
                },
                "proofs": [],
            }],
            "academic": [{
                "id": "academic-1",
                "values": {
                    "name": "脱敏论文",
                    "date": "2025-06",
                    "achievement_type": "SCI/60分",
                    "author_role": "第二、三作者/系数0.8",
                    "proof_status": "有电子证明",
                },
                "proofs": [],
            }],
            "c1": [{
                "id": "c1-1",
                "values": {
                    "organization": "测试学生组织",
                    "date": "2025-03",
                    "position": "睿信书院或对应学院学生组织优秀干事/≤10",
                    "role": "副职",
                    "score": 8,
                    "proof_status": "有电子证明",
                },
                "proofs": [],
            }],
            "c2": [{
                "id": "c2-1",
                "values": {
                    "name": "测试社会实践",
                    "date": "2025-07",
                    "participation": "队员/系数0.8",
                    "award": "校级以上 二等奖/16分",
                    "proof_status": "有电子证明",
                },
                "proofs": [],
            }],
            "c3": [{
                "id": "c3-1",
                "catalog_event_id": "c3-event-1",
                "catalog_event_name": "测试文体活动标准名称",
                "event_match_status": "matched",
                "values": {
                    "name": "测试文体活动",
                    "date": "2025-05",
                    "participation_score": 3,
                    "team": "团队队员/系数0.8",
                    "award": "校级 一等奖或第1名/20分",
                    "proof_status": "有电子证明",
                },
                "proofs": [],
            }],
            "c4": [{
                "id": "c4-1",
                "values": {
                    "name": "测试志愿服务",
                    "date": "2025-04",
                    "hours": 10,
                    "proof_status": "有电子证明",
                },
                "proofs": [],
            }],
        },
        "preview_scores": {
            "b1_total": 5,
            "b2_total": 92.8,
            "b_total": 97.8,
            "c1_total": 8,
            "c2_total": 16.8,
            "c3_total": 19,
            "c4_total": 5,
            "c_total": 48.8,
        },
    }


def _download_name(value: str) -> str:
    marker = "filename*=UTF-8''"
    return unquote(value.split(marker, 1)[1]) if marker in value else value


def test_assistant_resources_are_versioned_and_sanitized(client) -> None:
    manifest = client.get("/api/v1/assistant/manifest")
    schema = client.get("/api/v1/assistant/schema")
    table1 = client.get("/api/v1/assistant/templates/table1")
    table2 = client.get("/api/v1/assistant/templates/table2")
    attachment = client.get("/api/v1/assistant/attachments/event-score-proof")

    assert manifest.status_code == 200
    assert manifest.json["template_version"] == "2025-v1"
    assert manifest.json["files"]["table1"]["sha256"] != "pending"
    assert manifest.json["processing"]["retention"] == "deleted_before_response_completes"
    assert manifest.json["attachments"]["event_score_proof"]["sha256"] == "91b7b87dfbd40d2a3b44887f32bc80e39dbed7bbc5454bf7b46e5311b25fc35f"
    assert attachment.status_code == 200
    assert attachment.mimetype == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    assert len(attachment.data) == 14624
    assert schema.status_code == 200
    assert {item["key"] for item in schema.json["categories"]} == {
        "b1", "b2", "academic", "c1", "c2", "c3", "c4"
    }
    proof = next(field for category in schema.json["categories"] for field in category["fields"] if field["key"] == "proof_status")
    assert "有电子证明" in proof["options"]
    assert schema.json["profile_rules"]["source"] == "table2.xlsx/Sheet3"
    assert any(item["class_name"].startswith("睿信") for item in schema.json["profile_rules"]["items"])
    assert schema.json["profile_fields"]["term"]["options"] == ["2024-2025(2)"]
    assert schema.json["profile_fields"]["grade"]["options"] == ["2024级"]
    assert "睿信2401" in schema.json["profile_fields"]["class_name"]["options"]
    assert "数据科学与大数据技术（全英文教学专业）" in schema.json["profile_fields"]["major"]["options"]
    class_rules = {
        item["class_name"]: item["advisor"]
        for item in schema.json["profile_rules"]["items"]
    }
    assert class_rules["睿信2408"] == "郭宸孜"
    assert class_rules["睿信2413"] == "黄颖"
    assert class_rules["睿信2424"] == "赵宏亚"
    workbook = load_workbook(BytesIO(table1.data), data_only=False)
    worksheet = workbook["Sheet1"]
    assert worksheet["K3"].value is None
    assert worksheet["N3"].value is None
    validations = {str(item.sqref): item.formula1 for item in worksheet.data_validations.dataValidation}
    assert any("L6:L17" in ranges and "L72:L79" in ranges for ranges in validations)
    assert validations["E3:F3"] == "AssistantClassOptions"
    assert validations["H3:I3"] == "AssistantMajorOptions"
    assert workbook.defined_names["AssistantClassOptions"].attr_text.startswith("'_填写助手选项'!$A$2:")
    assert workbook.defined_names["AssistantMajorOptions"].attr_text.startswith("'_填写助手选项'!$B$2:")
    assert len(worksheet.merged_cells.ranges) > 200
    assert len(workbook.defined_names) >= 30
    assert worksheet["K6"].value.startswith("=IFERROR")
    assert worksheet.protection.sheet is True
    assert worksheet.protection.objects is True
    assert worksheet["C6"].protection.locked is False
    assert worksheet["C38"].protection.locked is False
    assert worksheet["D38"].protection.locked is False
    assert worksheet["K6"].protection.locked is True
    assert worksheet["M2"].protection.locked is True
    assert all(
        cell.protection.locked
        for row in worksheet.iter_rows()
        for cell in row
        if isinstance(cell.value, str) and cell.value.startswith("=")
    )
    table2_workbook = load_workbook(BytesIO(table2.data), data_only=False)
    table2_sheet = table2_workbook["Sheet1"]
    table2_validations = {
        str(item.sqref): str(item.formula1)
        for item in table2_sheet.data_validations.dataValidation
    }
    assert table2_validations["E4:E33"] == "Sheet3!$A$1"
    assert table2_validations["F4:F33"] == "Sheet3!$A$2:$A$25"
    assert table2_validations["H4:H33"] == "Sheet3!$C$2:$C$6"
    assert table2_sheet["G4"].value == '=IFERROR(VLOOKUP(F4,Sheet3!$A$2:$B$25,2,FALSE),"")'
    assert table2_sheet["G33"].value == '=IFERROR(VLOOKUP(F33,Sheet3!$A$2:$B$25,2,FALSE),"")'
    assert table2_sheet["G4"].protection.locked is True


def test_assistant_generates_two_workbooks_and_cleans_temporary_directory(client, tmp_path: Path, monkeypatch) -> None:
    temporary_root = tmp_path / "temporary"
    temporary_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary_root))

    response = client.post(
        "/api/v1/assistant/generate",
        data={"project": json.dumps(_project(), ensure_ascii=False)},
    )

    assert response.status_code == 200
    assert response.headers["X-Temporary-Retention"] == "deleted"
    assert _download_name(response.headers["Content-Disposition"]) == "测试同学+1120240001.zip"
    assert list(temporary_root.iterdir()) == []
    with ZipFile(BytesIO(response.data)) as archive:
        assert archive.namelist() == [
            "测试同学2024级表1：北京理工大学睿信书院综合测评表.xlsx",
            "测试同学2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx",
        ]
        table1 = load_workbook(BytesIO(archive.read(archive.namelist()[0])), data_only=False)
        table2 = load_workbook(BytesIO(archive.read(archive.namelist()[1])), data_only=False)
    source = table1["Sheet1"]
    default_table1 = load_workbook(BytesIO(client.get("/api/v1/assistant/templates/table1").data), data_only=False)
    default_source = default_table1["Sheet1"]
    schema_payload = client.get("/api/v1/assistant/schema").json
    month_cells = {
        (row, int(field["column"]))
        for category in schema_payload["categories"]
        for field in category["fields"]
        if field["type"] == "month"
        for row in range(int(category["start_row"]), int(category["start_row"]) + int(category["capacity"]))
    }
    for row in range(1, default_source.max_row + 1):
        for column in range(1, default_source.max_column + 1):
            if (row, column) not in month_cells:
                assert source.cell(row, column)._style == default_source.cell(row, column)._style
            if isinstance(default_source.cell(row, column).value, str) and default_source.cell(row, column).value.startswith("="):
                assert source.cell(row, column).value == default_source.cell(row, column).value
    assert {str(item) for item in source.merged_cells.ranges} == {str(item) for item in default_source.merged_cells.ranges}
    assert [(str(item.sqref), item.formula1) for item in source.data_validations.dataValidation] == [
        (str(item.sqref), item.formula1) for item in default_source.data_validations.dataValidation
    ]
    assert {name: item.attr_text for name, item in table1.defined_names.items()} == {
        name: item.attr_text for name, item in default_table1.defined_names.items()
    }
    assert source["K3"].value == "测试同学"
    assert source["N3"].value == "1120240001"
    assert source["C3"].value == "睿信2024级"
    assert source["C6"].value == "全国大学生数学竞赛"
    assert source["C6"].comment is not None
    assert "对应名单赛事：全国大学生数学竞赛" in source["C6"].comment.text
    assert "记录编号：B1-1" in source["C6"].comment.text
    assert "关联B2记录：B2-1" in source["C6"].comment.text
    assert "关联状态：matched" not in source["C6"].comment.text
    assert source["C19"].comment is not None
    assert "关联B1记录：B1-1" in source["C19"].comment.text
    assert source["C56"].comment is not None
    assert "记录编号：C3-1" in source["C56"].comment.text
    assert "对应名单赛事：测试文体活动标准名称" in source["C56"].comment.text
    assert source["E6"].value.year == 2025 and source["E6"].value.month == 9
    assert source["C31"].value == "脱敏论文"
    assert source["K6"].value.startswith("=IFERROR")
    assert len(source.merged_cells.ranges) > 200
    assert len(table1.defined_names) >= 30
    assert any("L6:L17" in str(item.sqref) for item in source.data_validations.dataValidation)
    generated_validations = {str(item.sqref): item.formula1 for item in source.data_validations.dataValidation}
    assert generated_validations["E3:F3"] == "AssistantClassOptions"
    assert generated_validations["H3:I3"] == "AssistantMajorOptions"
    assert source.sheet_view.topLeftCell == "A1"
    assert source.protection.sheet is True
    assert source.protection.objects is True
    assert source["C6"].protection.locked is False
    assert source["C38"].protection.locked is False
    assert source["D38"].protection.locked is False
    assert source["K6"].protection.locked is True
    assert all(
        cell.protection.locked
        for row in source.iter_rows()
        for cell in row
        if isinstance(cell.value, str) and cell.value.startswith("=")
    )
    summary = table2["Sheet1"]
    default_table2 = load_workbook(BytesIO(client.get("/api/v1/assistant/templates/table2").data), data_only=False)
    default_summary = default_table2["Sheet1"]
    for column in range(1, 23):
        assert summary.cell(4, column)._style == default_summary.cell(4, column)._style
    assert summary["A4"].value == 1
    assert summary["C4"].value == "测试同学"
    assert summary["E4"].value == "睿信2024级"
    assert summary["J4"].value == 5
    assert summary["L4"].value == 92.8
    assert summary["M4"].value == 97.8
    assert summary["V4"].value == "=SUM(O4,Q4,S4,U4)"
    assert summary["G4"].protection.locked is True
    assert summary["A5"].value is None
    assert summary.sheet_view.topLeftCell == "A1"
    assert summary.protection.sheet is True
    assert summary["C4"].protection.locked is False
    assert summary["I4"].protection.locked is False
    assert summary["J4"].protection.locked is True
    assert summary["V4"].protection.locked is True
    assert table2["Sheet3"].protection.sheet is True
    table2_names = {
        name: item.attr_text
        for name, item in table2.defined_names.items()
    }
    assert table2_names
    assert all("#REF!" not in str(value) for value in table2_names.values())
    assert all("[1]" not in str(value) for value in table2_names.values())
    assert {"统计学期", "辅导员"} <= set(table2_names)


def test_assistant_recalculation_populates_formula_cache_and_preserves_workbook_rules(client) -> None:
    libreoffice = _resolve_libreoffice()
    if libreoffice is None:
        pytest.skip("LibreOffice is not installed")
    client.application.config["ASSISTANT_RECALCULATE"] = True
    client.application.config["LIBREOFFICE_PATH"] = str(libreoffice)

    response = client.post(
        "/api/v1/assistant/generate",
        data={"project": json.dumps(_project(), ensure_ascii=False)},
    )

    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as archive:
        table1_bytes = archive.read(archive.namelist()[0])
        table2_bytes = archive.read(archive.namelist()[1])
    formula_workbook = load_workbook(BytesIO(table1_bytes), data_only=False)
    value_workbook = load_workbook(BytesIO(table1_bytes), data_only=True)
    formula_sheet = formula_workbook["Sheet1"]
    value_sheet = value_workbook["Sheet1"]
    assert value_sheet["K6"].value == 5
    assert value_sheet["M6"].value == 5
    assert value_sheet["M19"].value == pytest.approx(44.8)
    assert value_sheet["N19"].value == pytest.approx(92.8)
    assert value_sheet["O29"].value == pytest.approx(97.8)
    assert value_sheet["O59"].value == pytest.approx(48.8)
    assert formula_sheet["K6"].value.startswith("=IFERROR")
    assert formula_sheet["C38"].protection.locked is False
    assert formula_sheet["D38"].protection.locked is False
    assert formula_sheet["K6"].protection.locked is True
    validations = {
        str(item.sqref): item.formula1
        for item in formula_sheet.data_validations.dataValidation
    }
    assert validations["E3:F3"] == "AssistantClassOptions"
    assert validations["H3:I3"] == "AssistantMajorOptions"
    assert formula_sheet["C6"].comment is not None
    table2_formula_workbook = load_workbook(BytesIO(table2_bytes), data_only=False)
    table2_value_workbook = load_workbook(BytesIO(table2_bytes), data_only=True)
    assert table2_formula_workbook["Sheet1"]["V4"].value == "=SUM(O4,Q4,S4,U4)"
    assert table2_formula_workbook["Sheet1"]["V4"].protection.locked is True
    assert table2_value_workbook["Sheet1"]["V4"].value == pytest.approx(48.8)


def test_assistant_reports_unavailable_formula_recalculation(client, monkeypatch) -> None:
    client.application.config["ASSISTANT_RECALCULATE"] = True

    def fail_recalculation(*args, **kwargs):  # noqa: ANN002, ANN003
        raise RuntimeError("unavailable")

    monkeypatch.setattr(assistant_service, "recalculate_workbook", fail_recalculation)
    response = client.post(
        "/api/v1/assistant/generate",
        data={"project": json.dumps(_project(), ensure_ascii=False)},
    )

    assert response.status_code == 503
    assert response.json["code"] == "FORMULA_RECALC_UNAVAILABLE"
    assert "测试同学" not in str(response.json)
    assert "1120240001" not in str(response.json)


def test_assistant_rejects_invalid_project_with_field_paths(client) -> None:
    project = _project()
    project["student"]["student_id"] = "姓名不应回显"
    project["student"]["term"] = "自行填写的学期"
    project["student"]["major"] = "名单外专业"
    project["student"]["advisor"] = "其他辅导员"
    project["entries"]["b1"][0]["values"]["date"] = "2025-09-01"
    response = client.post("/api/v1/assistant/generate", data={"project": json.dumps(project, ensure_ascii=False)})

    assert response.status_code == 422
    assert response.json["code"] == "ASSISTANT_PROJECT_INVALID"
    paths = {issue["path"] for issue in response.json["details"]["issues"]}
    assert {
        "student.student_id",
        "student.term",
        "student.major",
        "student.advisor",
        "entries.b1.0.values.date",
    } <= paths
    assert "姓名不应回显" not in str(response.json)


def test_assistant_comments_restore_one_b1_to_multiple_b2_links(client) -> None:
    project = _project()
    second = json.loads(json.dumps(project["entries"]["b2"][0], ensure_ascii=False))
    second["id"] = "b2-2"
    second["values"]["name"] = "全国大学生数学竞赛省级赛"
    second["values"]["level"] = "学校级"
    second["values"]["rank"] = "一等奖（第一名）/系数1"
    second["values"]["participation"] = "第1作者/系数1"
    project["entries"]["b2"].append(second)
    project["preview_scores"]["b2_total"] = 100
    project["preview_scores"]["b_total"] = 100

    response = client.post("/api/v1/assistant/generate", data={"project": json.dumps(project, ensure_ascii=False)})

    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as archive:
        table1_name = next(name for name in archive.namelist() if "表1：" in name)
        worksheet = load_workbook(BytesIO(archive.read(table1_name)), data_only=False)["Sheet1"]
    assert "关联B2记录：B2-1、B2-2" in worksheet["C6"].comment.text
    assert "关联B1记录：B1-1" in worksheet["C19"].comment.text
    assert "关联B1记录：B1-1" in worksheet["C20"].comment.text
    assert "关联组编号：" in worksheet["C19"].comment.text
    assert next(line for line in worksheet["C19"].comment.text.splitlines() if line.startswith("关联组编号：")) == next(
        line for line in worksheet["C20"].comment.text.splitlines() if line.startswith("关联组编号：")
    )


def test_assistant_comment_records_previous_year_b1_resolution(client) -> None:
    project = _project()
    project["entries"]["b2"][0]["linked_b1_id"] = ""
    project["entries"]["b2"][0]["b1_resolution"] = "previous_year"

    response = client.post("/api/v1/assistant/generate", data={"project": json.dumps(project, ensure_ascii=False)})

    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as archive:
        table1_name = next(name for name in archive.namelist() if "表1：" in name)
        worksheet = load_workbook(BytesIO(archive.read(table1_name)), data_only=False)["Sheet1"]
    assert "关联B1记录：无" in worksheet["C19"].comment.text
    assert "B1参与处理：参与分已在往年计入" in worksheet["C19"].comment.text


def test_assistant_requires_catalog_match_or_unlisted_acknowledgement(client) -> None:
    project = _project()
    project["entries"]["b1"][0]["catalog_event_id"] = ""
    project["entries"]["b1"][0]["catalog_event_name"] = ""
    response = client.post("/api/v1/assistant/generate", data={"project": json.dumps(project, ensure_ascii=False)})

    assert response.status_code == 422
    paths = {issue["path"] for issue in response.json["details"]["issues"]}
    assert "entries.b1.0.catalog_event_id" in paths

    project["entries"]["b1"][0]["event_match_status"] = "unlisted"
    project["entries"]["b1"][0]["unlisted_event_acknowledged"] = True
    response = client.post("/api/v1/assistant/generate", data={"project": json.dumps(project, ensure_ascii=False)})
    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as archive:
        table1_name = next(name for name in archive.namelist() if "表1：" in name)
        workbook = load_workbook(BytesIO(archive.read(table1_name)), data_only=False)
    assert "已确认申请新增" in workbook["Sheet1"]["C6"].comment.text


def test_assistant_blocks_browser_server_score_mismatch_without_sensitive_error(client) -> None:
    project = _project()
    project["preview_scores"]["b2_total"] = 1
    response = client.post("/api/v1/assistant/generate", data={"project": json.dumps(project, ensure_ascii=False)})

    assert response.status_code == 409
    assert response.json["code"] == "ASSISTANT_SCORE_MISMATCH"
    assert response.json["details"]["issues"][0]["path"].startswith("preview_scores.")
    assert project["student"]["name"] not in str(response.json)
    assert project["student"]["student_id"] not in str(response.json)


def test_assistant_excludes_no_credit_drafts_from_generated_workbooks(client) -> None:
    project = _project()
    project["entries"]["b1"].append(
        {
            "id": "draft",
            "catalog_event_id": "no-credit",
            "excluded_from_scoring": True,
            "values": {"name": "目前不加综测的测试草稿"},
            "proofs": [],
        }
    )
    response = client.post(
        "/api/v1/assistant/generate",
        data={"project": json.dumps(project, ensure_ascii=False)},
    )

    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as archive:
        table1_name = next(name for name in archive.namelist() if "表1：" in name)
        table1 = load_workbook(BytesIO(archive.read(table1_name)), data_only=False)
    assert "目前不加综测的测试草稿" not in " ".join(
        str(cell.value or "") for row in table1["Sheet1"].iter_rows() for cell in row
    )


def test_assistant_template_validation_returns_mapping_and_cleans(client, tmp_path: Path, monkeypatch) -> None:
    temporary_root = tmp_path / "template-temp"
    temporary_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary_root))
    template = client.get("/api/v1/assistant/templates/table1")
    response = client.post(
        "/api/v1/assistant/templates/validate",
        data={"kind": "table1", "template_file": (BytesIO(template.data), "custom.xlsx")},
    )

    assert response.status_code == 200
    assert response.json["mapping"]["categories"][0]["key"] == "b1"
    assert response.json["mapping"]["data_validations"] > 0
    assert response.json["mapping"]["profile"]["terms"] == ["2024-2025(2)"]
    assert response.json["mapping"]["profile"]["grades"] == ["2024级"]
    assert list(temporary_root.iterdir()) == []


def test_assistant_inspects_template_pair_and_cleans(client, tmp_path: Path, monkeypatch) -> None:
    temporary_root = tmp_path / "template-set-temp"
    temporary_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary_root))
    table1 = client.get("/api/v1/assistant/templates/table1")
    table2 = client.get("/api/v1/assistant/templates/table2")

    response = client.post(
        "/api/v1/assistant/templates/inspect-set",
        data={
            "table1_template": (BytesIO(table1.data), "table1.xlsx"),
            "table2_template": (BytesIO(table2.data), "table2.xlsx"),
        },
    )

    assert response.status_code == 200
    assert response.json["retention"] == "deleted"
    assert response.json["profile"]["terms"] == ["2024-2025(2)"]
    assert response.json["profile"]["grades"] == ["2024级"]
    assert "睿信2401" in response.json["profile"]["class_names"]
    assert response.json["templates"]["table1"]["mapping"]["categories"][0]["key"] == "b1"
    assert list(temporary_root.iterdir()) == []


def test_assistant_generation_uses_profile_from_custom_table1(client) -> None:
    default_table1 = client.get("/api/v1/assistant/templates/table1")
    workbook = load_workbook(BytesIO(default_table1.data), data_only=False)
    worksheet = workbook["Sheet1"]
    for validation in worksheet.data_validations.dataValidation:
        ranges = str(validation.sqref)
        if "M2" in ranges:
            validation.formula1 = '"2025-2026(1)"'
        if "C3" in ranges:
            validation.formula1 = '"睿信2025级"'
    custom_table1 = BytesIO()
    workbook.save(custom_table1)
    custom_table1.seek(0)
    project = _project()
    project["student"]["term"] = "2025-2026(1)"
    project["student"]["grade"] = "2025级"

    response = client.post(
        "/api/v1/assistant/generate",
        data={
            "project": json.dumps(project, ensure_ascii=False),
            "table1_template": (custom_table1, "custom-table1.xlsx"),
        },
    )

    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as archive:
        assert any("2025级表1：" in name for name in archive.namelist())
        table1_name = next(name for name in archive.namelist() if "表1：" in name)
        table2_name = next(name for name in archive.namelist() if "表2：" in name)
        generated_table1 = load_workbook(BytesIO(archive.read(table1_name)), data_only=False)
        generated_table2 = load_workbook(BytesIO(archive.read(table2_name)), data_only=False)
    assert generated_table1["Sheet1"]["C3"].value == "睿信2025级"
    assert generated_table2["Sheet1"]["E4"].value == "睿信2025级"


def test_assistant_accepts_fixed_profile_cells_without_dropdowns(client) -> None:
    default_table1 = client.get("/api/v1/assistant/templates/table1")
    workbook = load_workbook(BytesIO(default_table1.data), data_only=False)
    worksheet = workbook["Sheet1"]
    worksheet["M2"] = "2025-2026(1)"
    worksheet["C3"] = "睿信2025级"
    for validation in list(worksheet.data_validations.dataValidation):
        ranges = str(validation.sqref)
        if "M2" in ranges or "C3" in ranges:
            worksheet.data_validations.dataValidation.remove(validation)
    fixed_table1 = BytesIO()
    workbook.save(fixed_table1)
    fixed_table1.seek(0)
    table2 = client.get("/api/v1/assistant/templates/table2")

    response = client.post(
        "/api/v1/assistant/templates/inspect-set",
        data={
            "table1_template": (fixed_table1, "fixed-table1.xlsx"),
            "table2_template": (BytesIO(table2.data), "table2.xlsx"),
        },
    )

    assert response.status_code == 200
    assert response.json["profile"]["terms"] == ["2025-2026(1)"]
    assert response.json["profile"]["grades"] == ["2025级"]


def test_assistant_template_validation_reports_incompatibility_and_cleans(client, tmp_path: Path, monkeypatch) -> None:
    temporary_root = tmp_path / "invalid-template-temp"
    temporary_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary_root))
    response = client.post(
        "/api/v1/assistant/templates/validate",
        data={"kind": "table1", "template_file": (BytesIO(b"not-an-xlsx"), "broken.xlsx")},
    )

    assert response.status_code == 422
    assert response.json["code"] in {"ASSISTANT_TEMPLATE_INVALID", "INVALID_WORKBOOK"}
    assert "broken.xlsx" not in str(response.json)
    assert str(tmp_path) not in str(response.json)
    assert list(temporary_root.iterdir()) == []


@pytest.mark.parametrize("failure", [RuntimeError("generation failed"), TimeoutError("generation timed out")])
def test_assistant_generation_exception_and_timeout_clean_temporary_directory(
    client, tmp_path: Path, monkeypatch, failure: Exception
) -> None:
    temporary_root = tmp_path / "failed-temp"
    temporary_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary_root))

    def fail_generation(*args, **kwargs):  # noqa: ANN002, ANN003
        raise failure

    monkeypatch.setattr(assistant_service, "fill_table1_from_project", fail_generation)
    response = client.post(
        "/api/v1/assistant/generate",
        data={"project": json.dumps(_project(), ensure_ascii=False)},
    )

    assert response.status_code == 500
    assert response.json["code"] == "INTERNAL_ERROR"
    assert "测试同学" not in str(response.json)
    assert "1120240001" not in str(response.json)
    assert str(tmp_path) not in str(response.json)
    assert list(temporary_root.iterdir()) == []


def test_assistant_audit_checks_flat_proof_names_and_cleans(client, tmp_path: Path, monkeypatch) -> None:
    archive_bytes = BytesIO()
    with ZipFile(archive_bytes, "w") as archive:
        archive.writestr("测试同学2024级表1：北京理工大学睿信书院综合测评表.xlsx", b"table1")
        archive.writestr("测试同学2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx", b"table2")
        archive.writestr("证明材料/B1-1/原文件.pdf", b"proof")
    archive_bytes.seek(0)
    temporary_root = tmp_path / "audit-temp"
    temporary_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary_root))

    response = client.post(
        "/api/v1/assistant/audit",
        data={"archives": (archive_bytes, "student.zip")},
    )

    assert response.status_code == 200
    assert response.json["summary"]["needs_review"] == 1
    assert "项目子文件夹" in "".join(response.json["results"][0]["issues"])
    assert list(temporary_root.iterdir()) == []


def test_assistant_audit_matches_table1_table2_and_proofs_item_by_item(client) -> None:
    generated = client.post(
        "/api/v1/assistant/generate",
        data={"project": json.dumps(_project(), ensure_ascii=False)},
    )
    assert generated.status_code == 200
    final = BytesIO()
    with ZipFile(BytesIO(generated.data)) as source, ZipFile(final, "w") as target:
        for name in source.namelist():
            target.writestr(name, source.read(name))
        for prefix in ("B1-1", "B2-1", "B2-2", "C1-1", "C2-1", "C3-1", "C4-1"):
            target.writestr(f"证明材料/{prefix}.pdf", b"proof")
    final.seek(0)

    response = client.post(
        "/api/v1/assistant/audit",
        data={"archives": (final, "测试同学+1120240001.zip")},
    )

    assert response.status_code == 200
    assert response.json["contract_version"] == 2
    result = response.json["results"][0]
    assert result["status"] == "ok", result["issues"]
    assert len(result["items"]) == 7
    b2_items = [item for item in result["items"] if item["category"] == "B2"]
    assert [item["proof_prefix"] for item in b2_items] == ["B2-1", "B2-2"]
    assert b2_items[0]["proof_files"] == ["证明材料/B2-1.pdf"]
    expected_reference = {
        "status": "matched",
        "catalog_event_name": "全国大学生数学竞赛",
        "written_name": "全国大学生数学竞赛",
        "catalog_version": "未记录",
        "record_number": "B2-1",
        "linked_b1_record": "B1-1",
        "association_source": "助手标准批注",
    }
    assert expected_reference.items() <= b2_items[0]["event_reference"].items()
    assert result["source_kind"] == "assistant_standard"
    assert result["source_version"] == "1"
    assert result["audit_parser_version"] == 5
    assert result["student"]["advisor"] == _project()["student"]["advisor"]
    assert result["template_version"] == "2025-v1"
    assert {item["record_id"] for item in result["items"]} == {
        "b1-1", "b2-1", "academic-1", "c1-1", "c2-1", "c3-1", "c4-1"
    }
    assert all(item["source_confidence"] == "standard" for item in result["items"])
    assert all(len(item["fingerprint"]) == 64 for item in result["items"])
    c3_item = next(item for item in result["items"] if item["category"] == "C3")
    assert c3_item["event_reference"]["catalog_event_name"] == "测试文体活动标准名称"
    assert c3_item["event_reference"]["record_number"] == "C3-1"
    assert c3_item["event_reference"]["written_name"] == "测试文体活动"
    assert any(field["label"] == "赛事开始时间 (年-月)" and field["value"] == "2025-09" for field in b2_items[0]["fields"])


def test_assistant_audit_allows_standard_counselor_submission_without_individual_table2(client) -> None:
    generated = client.post(
        "/api/v1/assistant/generate",
        data={"project": json.dumps(_project(), ensure_ascii=False)},
    )
    final = BytesIO()
    with ZipFile(BytesIO(generated.data)) as source, ZipFile(final, "w") as target:
        table2_name = next(name for name in source.namelist() if "表2：" in name)
        class_table2 = BytesIO(source.read(table2_name))
        for name in source.namelist():
            if "表2：" not in name:
                target.writestr(name, source.read(name))
        for prefix in ("B1-1", "B2-1", "B2-2", "C1-1", "C2-1", "C3-1", "C4-1"):
            target.writestr(f"证明材料/{prefix}.pdf", b"proof")
    final.seek(0)

    response = client.post(
        "/api/v1/assistant/audit",
        data={
            "scope": "counselor",
            "class_table2": (class_table2, "班级表2.xlsx"),
            "archives": (final, "测试同学+1120240001.zip"),
        },
    )

    assert response.status_code == 200
    result = response.json["results"][0]
    assert result["status"] == "ok", result["issues"]
    assert result["counts"]["table2"] == 0
    assert result["student"]["student_id"] == _project()["student"]["student_id"]
    assert result["student"]["advisor"] == _project()["student"]["advisor"]


def test_assistant_audit_treats_incomplete_marker_files_as_ordinary(client) -> None:
    generated = client.post(
        "/api/v1/assistant/generate",
        data={"project": json.dumps(_project(), ensure_ascii=False)},
    )
    changed = BytesIO()
    with ZipFile(BytesIO(generated.data)) as source, ZipFile(changed, "w") as target:
        for name in source.namelist():
            payload = source.read(name)
            if "表1：" in name:
                workbook = load_workbook(BytesIO(payload), data_only=False)
                assert any(
                    cell.comment and cell.comment.text.startswith(ASSISTANT_RECORD_COMMENT_HEADER)
                    for row in workbook["Sheet1"].iter_rows()
                    for cell in row
                )
                del workbook.custom_doc_props[ASSISTANT_FORMAT_PROPERTY]
                output = BytesIO()
                workbook.save(output)
                payload = output.getvalue()
            target.writestr(name, payload)
    changed.seek(0)

    response = client.post(
        "/api/v1/assistant/audit",
        data={"archives": (changed, "测试同学+1120240001.zip")},
    )

    assert response.status_code == 200
    result = response.json["results"][0]
    assert result["source_kind"] == "ordinary"
    assert result["source_version"] == ""
    assert all(item["source_confidence"] == "position" for item in result["items"])


def test_assistant_audit_reports_orphans_gaps_and_names_without_echoing_paths(client) -> None:
    generated = client.post(
        "/api/v1/assistant/generate",
        data={"project": json.dumps(_project(), ensure_ascii=False)},
    )
    changed = BytesIO()
    with ZipFile(BytesIO(generated.data)) as source, ZipFile(changed, "w") as target:
        for name in source.namelist():
            target.writestr(name, source.read(name))
        target.writestr("证明材料/B1-1-1.pdf", b"one")
        target.writestr("证明材料/B1-1-3.pdf", b"three")
        target.writestr("证明材料/C4-99.exe", b"orphan")
    changed.seek(0)

    response = client.post("/api/v1/assistant/audit", data={"archives": (changed, "wrong.zip")})

    assert response.status_code == 200
    issues = "；".join(response.json["results"][0]["issues"])
    assert "多份材料编号不连续" in issues
    assert "表1中没有对应项目" in issues
    assert "不支持的证明材料扩展名" in issues
    assert "ZIP文件名" in issues
    assert "assistant_audit_" not in str(response.json)


def test_assistant_audit_flags_removed_workbook_protection(client) -> None:
    generated = client.post(
        "/api/v1/assistant/generate",
        data={"project": json.dumps(_project(), ensure_ascii=False)},
    )
    changed = BytesIO()
    with ZipFile(BytesIO(generated.data)) as source, ZipFile(changed, "w") as target:
        for name in source.namelist():
            workbook = load_workbook(BytesIO(source.read(name)), data_only=False)
            workbook["Sheet1"].protection.sheet = False
            payload = BytesIO()
            workbook.save(payload)
            target.writestr(name, payload.getvalue())
    changed.seek(0)

    response = client.post(
        "/api/v1/assistant/audit",
        data={"archives": (changed, "测试同学+1120240001.zip")},
    )

    assert response.status_code == 200
    issues = "；".join(response.json["results"][0]["issues"])
    assert "表1工作表保护已被移除" in issues
    assert "表2工作表保护已被移除" in issues


def test_assistant_logs_only_operational_metadata(client, caplog) -> None:
    caplog.set_level("INFO")
    response = client.post(
        "/api/v1/assistant/generate",
        data={"project": json.dumps(_project(), ensure_ascii=False)},
    )

    assert response.status_code == 200
    log_text = caplog.text
    assert "assistant_generated" in log_text
    assert "测试同学" not in log_text
    assert "1120240001" not in log_text
    assert "全国大学生数学竞赛" not in log_text


def _image_bytes() -> BytesIO:
    payload = BytesIO()
    Image.new("RGB", (400, 200), "white").save(payload, "PNG")
    payload.seek(0)
    return payload


def _text_pdf(value: str = "1120240001") -> bytes:
    import pymupdf as fitz

    document = fitz.open()
    page = document.new_page(width=595, height=842)
    if value:
        page.insert_text((72, 120), value, fontsize=16)
    payload = document.tobytes()
    document.close()
    return payload


def test_proof_image_ocr_returns_normalized_name_box_and_cleans(client, monkeypatch) -> None:
    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t1\t1\t80\t60\t100\t30\t94.5\t测试同学\n"
    )
    monkeypatch.setattr(proof_marking_service, "_tesseract_tsv", lambda _path, _config: tsv)

    response = client.post(
        "/api/v1/assistant/proofs/locate-image",
        data={"proof_file": (_image_bytes(), "proof.png"), "name": "测试同学", "student_id": "1120240001"},
    )

    assert response.status_code == 200
    assert response.json["retention"] == "deleted"
    assert response.json["candidates"] == [{
        "target": "name", "confidence": 94.5,
        "box": [0.2, 0.3, 0.25, 0.15],
    }]
    assert "测试同学" not in json.dumps(response.json, ensure_ascii=False)


def test_proof_image_ocr_does_not_confuse_similar_student_ids(client, monkeypatch) -> None:
    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t1\t1\t80\t60\t150\t30\t98\t1120249999\n"
    )
    monkeypatch.setattr(proof_marking_service, "_tesseract_tsv", lambda _path, _config: tsv)
    response = client.post(
        "/api/v1/assistant/proofs/locate-image",
        data={"proof_file": (_image_bytes(), "proof.png"), "name": "测试同学", "student_id": "1120240001"},
    )

    assert response.status_code == 200
    assert response.json["candidates"] == []


def test_proof_image_ocr_keeps_rows_after_unmatched_quote(client, monkeypatch) -> None:
    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t1\t1\t20\t20\t20\t20\t80\t\"，\n"
        "5\t1\t2\t1\t1\t1\t100\t100\t30\t30\t93\t王\n"
        "5\t1\t2\t1\t1\t2\t132\t100\t30\t30\t60\t小\n"
        "5\t1\t2\t1\t1\t3\t164\t100\t30\t30\t72\t明\n"
    )
    monkeypatch.setattr(proof_marking_service, "_tesseract_tsv", lambda _path, _config: tsv)

    response = client.post(
        "/api/v1/assistant/proofs/locate-image",
        data={"proof_file": (_image_bytes(), "proof.png"), "name": "王小明", "student_id": "1120240001"},
    )

    assert response.status_code == 200
    assert response.json["candidates"] == [{
        "target": "name", "confidence": 75.0,
        "box": [0.25, 0.5, 0.235, 0.15],
    }]


def test_proof_image_ocr_retries_after_suppressing_colored_marks(client, monkeypatch) -> None:
    header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    responses = iter([
        header + "5\t1\t1\t1\t1\t1\t100\t100\t90\t30\t10\tFENG\n",
        header + "5\t1\t1\t1\t1\t1\t100\t100\t90\t30\t91\t王小明\n",
    ])
    calls: list[Path] = []

    def fake_tesseract(path: Path, _config: dict) -> str:
        calls.append(path)
        return next(responses)

    monkeypatch.setattr(proof_marking_service, "_tesseract_tsv", fake_tesseract)

    response = client.post(
        "/api/v1/assistant/proofs/locate-image",
        data={"proof_file": (_image_bytes(), "proof.png"), "name": "王小明", "student_id": "1120240001"},
    )

    assert response.status_code == 200
    assert [path.name for path in calls] == ["normalized.png", "color-suppressed.png"]
    assert response.json["candidates"] == [{
        "target": "name", "confidence": 91.0,
        "box": [0.25, 0.5, 0.225, 0.15],
    }]


def test_text_pdf_locates_student_id_and_returns_markable_screenshot(client) -> None:
    response = client.post(
        "/api/v1/assistant/proofs/analyze-document",
        data={"proof_file": (BytesIO(_text_pdf()), "proof.pdf"), "name": "测试同学", "student_id": "1120240001"},
    )

    assert response.status_code == 200
    assert response.json["text_layer"] is True
    assert response.json["retention"] == "deleted"
    candidate = response.json["candidates"][0]
    assert candidate["target"] == "student_id"
    assert candidate["page"] == 1
    assert candidate["image_data_url"].startswith("data:image/png;base64,")
    assert all(0 <= value <= 1 for value in candidate["box"])


def test_text_pdf_does_not_match_a_similar_student_id(client) -> None:
    response = client.post(
        "/api/v1/assistant/proofs/analyze-document",
        data={"proof_file": (BytesIO(_text_pdf("1120249999")), "proof.pdf"), "name": "测试同学", "student_id": "1120240001"},
    )

    assert response.status_code == 200
    assert response.json["text_layer"] is True
    assert response.json["candidates"] == []


def test_scanned_pdf_is_not_sent_to_ocr_or_annotated(client, monkeypatch) -> None:
    monkeypatch.setattr(proof_marking_service, "_tesseract_tsv", lambda *_args: pytest.fail("PDF must not use OCR"))
    response = client.post(
        "/api/v1/assistant/proofs/analyze-document",
        data={"proof_file": (BytesIO(_text_pdf("")), "scan.pdf"), "name": "测试同学", "student_id": "1120240001"},
    )

    assert response.status_code == 200
    assert response.json["text_layer"] is False
    assert response.json["page_count"] == 1
    assert response.json["ocr_available"] is True
    assert response.json["ocr_max_pages"] == 3
    assert response.json["candidates"] == []


def test_scanned_pdf_ocr_queue_completes_and_removes_sensitive_input(client, monkeypatch) -> None:
    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t1\t1\t100\t100\t30\t30\t93\t测\n"
        "5\t1\t1\t1\t1\t2\t132\t100\t30\t30\t92\t试\n"
        "5\t1\t1\t1\t1\t3\t164\t100\t30\t30\t91\t同\n"
        "5\t1\t1\t1\t1\t4\t196\t100\t30\t30\t90\t学\n"
    )
    ocr_calls: list[str] = []

    def fake_tesseract(path: Path, _config: dict) -> str:
        ocr_calls.append(path.name)
        return "" if len(ocr_calls) == 1 else tsv

    monkeypatch.setattr(proof_marking_service, "_tesseract_tsv", fake_tesseract)
    response = client.post(
        "/api/v1/assistant/proofs/ocr-document",
        data={
            "proof_file": (BytesIO(_text_pdf("")), "scan.pdf"),
            "name": "测试同学", "student_id": "1120240001", "start_page": "1", "page_count": "1",
        },
    )

    assert response.status_code == 202
    job_id = response.json["job_id"]
    assert response.json["status"] == "queued"
    assert response.json["queue_position"] == 1
    assert ocr_job_service.process_next_ocr_job(client.application.config) is True

    completed = client.get(f"/api/v1/assistant/proofs/ocr-jobs/{job_id}")
    assert completed.status_code == 200
    assert completed.json["status"] == "completed"
    assert completed.json["processed_pages"] == 1
    assert completed.json["candidates"][0]["target"] == "name"
    assert completed.json["candidates"][0]["image_data_url"].startswith("data:image/png;base64,")
    assert ocr_calls == ["page-1.png", "page-1-color-suppressed.png"]
    job_directory = Path(client.application.config["OCR_JOB_DIR"]) / job_id
    assert not (job_directory / "source.pdf").exists()
    stored = json.loads((job_directory / "job.json").read_text(encoding="utf-8"))
    assert "name" not in stored
    assert "student_id" not in stored


def test_queued_pdf_ocr_can_be_cancelled_and_deletes_upload(client) -> None:
    response = client.post(
        "/api/v1/assistant/proofs/ocr-document",
        data={
            "proof_file": (BytesIO(_text_pdf("")), "scan.pdf"),
            "name": "测试同学", "student_id": "", "start_page": "1", "page_count": "1",
        },
    )
    job_id = response.json["job_id"]

    cancelled = client.delete(f"/api/v1/assistant/proofs/ocr-jobs/{job_id}")

    assert cancelled.status_code == 200
    assert cancelled.json["status"] == "cancelled"
    job_directory = Path(client.application.config["OCR_JOB_DIR"]) / job_id
    assert not (job_directory / "source.pdf").exists()
    stored = json.loads((job_directory / "job.json").read_text(encoding="utf-8"))
    assert "name" not in stored
    assert "student_id" not in stored


def test_heavy_worker_capacity_is_derived_from_runtime_resources() -> None:
    config = {
        "HEAVY_JOB_CONCURRENCY": "auto",
        "HEAVY_JOB_CPU_RESERVE_RATIO": 0.25,
        "HEAVY_JOB_MEMORY_RESERVE_BYTES": 1024 * 1024 * 1024,
        "HEAVY_JOB_MEMORY_ESTIMATE_BYTES": 512 * 1024 * 1024,
        "HEAVY_JOB_LOAD_START_RATIO": 0.85,
    }
    small = ResourceSnapshot(effective_cpu=1, available_memory_bytes=2 * 1024**3, load_one_minute=0.1)
    larger = ResourceSnapshot(effective_cpu=8, available_memory_bytes=8 * 1024**3, load_one_minute=0.1)

    assert calculate_worker_capacity(config, small) == 1
    assert calculate_worker_capacity(config, larger) == 6
    assert calculate_worker_capacity(config, ResourceSnapshot(8, 8 * 1024**3, 8.0), running=2) == 2


def test_word_document_reuses_text_pdf_location_without_ocr(client, monkeypatch) -> None:
    converted = _text_pdf()

    def fake_convert(_source: Path, workspace: Path, _config: dict) -> Path:
        output = workspace / "converted.pdf"
        output.write_bytes(converted)
        return output

    monkeypatch.setattr(proof_marking_service, "_convert_office_to_pdf", fake_convert)
    monkeypatch.setattr(proof_marking_service, "_tesseract_tsv", lambda *_args: pytest.fail("Word must not use OCR"))
    response = client.post(
        "/api/v1/assistant/proofs/analyze-document",
        data={"proof_file": (BytesIO(b"docx"), "proof.docx"), "name": "测试同学", "student_id": "1120240001"},
    )

    assert response.status_code == 200
    assert response.json["text_layer"] is True
    assert response.json["candidates"][0]["target"] == "student_id"


def test_excel_document_reuses_text_pdf_location_without_ocr(client, monkeypatch) -> None:
    converted = _text_pdf()
    converted_sources: list[str] = []

    def fake_convert(source: Path, workspace: Path, _config: dict) -> Path:
        converted_sources.append(source.suffix)
        output = workspace / "converted.pdf"
        output.write_bytes(converted)
        return output

    monkeypatch.setattr(proof_marking_service, "_convert_office_to_pdf", fake_convert)
    monkeypatch.setattr(proof_marking_service, "_tesseract_tsv", lambda *_args: pytest.fail("Excel must not use OCR"))
    response = client.post(
        "/api/v1/assistant/proofs/analyze-document",
        data={"proof_file": (BytesIO(b"xlsx"), "proof.xlsx"), "name": "测试同学", "student_id": "1120240001"},
    )

    assert response.status_code == 200
    assert converted_sources == [".xlsx"]
    assert response.json["text_layer"] is True
    assert response.json["candidates"][0]["target"] == "student_id"
