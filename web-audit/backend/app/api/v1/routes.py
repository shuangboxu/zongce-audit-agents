from __future__ import annotations

from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, g, jsonify, request, send_file

from ...core.errors import ApiError
from ...schemas.requests import parse_boolean
from ...services.table2_service import generate_table2, merge_table2


api_v1 = Blueprint("api_v1", __name__)
BEIJING_TZ = ZoneInfo("Asia/Shanghai")
XLSX_MIMETYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@api_v1.get("/health")
def health():
    return jsonify({"status": "ok", "time": datetime.now(BEIJING_TZ).isoformat(), "request_id": g.request_id})


@api_v1.post("/student/table2")
def student_table2():
    uploaded = [item for item in request.files.getlist("table1_file") if item and item.filename]
    if len(uploaded) != 1:
        raise ApiError(400, "INVALID_REQUEST", "请上传且仅上传一份表1文件。", {"field": "table1_file"})
    template = request.files.get("template_file")
    accept_warnings = parse_boolean(request.form.get("accept_warnings"), "accept_warnings")
    result = generate_table2(
        table1_file=uploaded[0],
        template_file=template if template and template.filename else None,
        accept_warnings=accept_warnings,
        config=current_app.config,
        request_id=g.request_id,
    )
    response = send_file(
        BytesIO(result.payload),
        mimetype=XLSX_MIMETYPE,
        as_attachment=True,
        download_name="个人表2.xlsx",
    )
    response.headers["X-Workbook-Warning-Count"] = str(result.warning_count)
    response.headers["X-Generated-Record-Count"] = str(result.record_count)
    return response


def _merge_response(role: str):
    files = [item for item in request.files.getlist("table2_files") if item and item.filename]
    result = merge_table2(
        table2_files=files,
        sort_by=request.form.get("sort_by", "keep"),
        config=current_app.config,
        request_id=g.request_id,
    )
    name = "班级表2汇总.xlsx" if role == "leader" else "多班级表2汇总.xlsx"
    response = send_file(BytesIO(result.payload), mimetype=XLSX_MIMETYPE, as_attachment=True, download_name=name)
    response.headers["X-Merged-Record-Count"] = str(result.record_count)
    return response


@api_v1.post("/leader/table2-merge")
def leader_table2_merge():
    return _merge_response("leader")


@api_v1.post("/counselor/table2-merge")
def counselor_table2_merge():
    return _merge_response("counselor")
