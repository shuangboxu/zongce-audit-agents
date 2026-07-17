from __future__ import annotations

from io import BytesIO
from pathlib import Path
from urllib.parse import unquote

import pytest
from openpyxl import load_workbook

from backend.app import create_app
from .factories import TABLE2_HEADERS, build_table1, build_table2_template


@pytest.fixture
def client(tmp_path: Path):
    template = build_table2_template(tmp_path / "table2-template.xlsx")
    app = create_app(
        {
            "TESTING": True,
            "TABLE2_TEMPLATE_PATH": str(template),
            "MAX_UPLOAD_BYTES": 1024 * 1024,
            "MAX_TABLE2_FILES": 3,
        }
    )
    return app.test_client()


def _table1_upload(tmp_path: Path, *, warning: bool = False) -> tuple[BytesIO, str]:
    path = build_table1(tmp_path / "valid-table1.xlsx")
    if warning:
        workbook = load_workbook(path)
        workbook["Sheet1"].cell(11, 12).value = None
        workbook.save(path)
    return BytesIO(path.read_bytes()), "student-table1.xlsx"


def _table2_upload(tmp_path: Path) -> tuple[BytesIO, str]:
    path = build_table2_template(tmp_path / "table2.xlsx")
    workbook = load_workbook(path)
    worksheet = workbook["Sheet1"]
    for column, header in enumerate(TABLE2_HEADERS, start=1):
        worksheet.cell(3, column).value = header
    worksheet.cell(5, 1).value = 1
    worksheet.cell(5, 3).value = "测试甲"
    worksheet.cell(5, 4).value = "900000001"
    worksheet.cell(5, 13).value = 2
    workbook.save(path)
    return BytesIO(path.read_bytes()), "class-table2.xlsx"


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
    assert _download_name(response.headers["Content-Disposition"]) == "个人表2.xlsx"
    assert name not in response.headers["Content-Disposition"]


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
