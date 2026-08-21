from __future__ import annotations

from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, g, jsonify, request, send_file

from ...core.errors import ApiError
from ...schemas.requests import parse_boolean
from ...services.repair_service import (
    create_repair_session,
    finalize_repair_session,
    get_b1_participation,
    get_event_conversion,
    get_repair_session,
    repair_download,
    search_repair_events,
    skip_event_workflow,
    undo_repair_action,
    update_event_consistency,
    update_event_item,
    update_repair_issue,
)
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
        download_name=result.download_name or "个人表2.xlsx",
    )
    response.headers["X-Workbook-Warning-Count"] = str(result.warning_count)
    response.headers["X-Generated-Record-Count"] = str(result.record_count)
    return response


@api_v1.post("/student/repair-sessions")
def create_student_repair_session():
    uploaded = [item for item in request.files.getlist("table1_file") if item and item.filename]
    if len(uploaded) != 1:
        raise ApiError(400, "INVALID_REQUEST", "请上传且仅上传一份表1文件。", {"field": "table1_file"})
    template = request.files.get("template_file")
    result = create_repair_session(
        table1_file=uploaded[0],
        template_file=template if template and template.filename else None,
        config=current_app.config,
    )
    return jsonify(result), 201


@api_v1.get("/student/repair-sessions/<session_id>")
def read_student_repair_session(session_id: str):
    return jsonify(get_repair_session(session_id, current_app.config))


@api_v1.patch("/student/repair-sessions/<session_id>/issues/<issue_id>")
def patch_student_repair_issue(session_id: str, issue_id: str):
    payload = request.get_json(silent=True) or {}
    result = update_repair_issue(
        session_id,
        issue_id,
        action=str(payload.get("action", "")),
        value=payload.get("value"),
        config=current_app.config,
    )
    return jsonify(result)


@api_v1.post("/student/repair-sessions/<session_id>/finalize")
def finalize_student_repair_session(session_id: str):
    return jsonify(finalize_repair_session(session_id, current_app.config))


@api_v1.get("/student/repair-sessions/<session_id>/events/search")
def search_student_repair_events(session_id: str):
    return jsonify(search_repair_events(session_id, request.args.get("q", ""), current_app.config))


@api_v1.get("/student/repair-sessions/<session_id>/events/<event_item_id>/c3-conversion")
def read_student_c3_conversion(session_id: str, event_item_id: str):
    return jsonify(
        get_event_conversion(
            session_id,
            event_item_id,
            request.args.get("selected_event_id", ""),
            current_app.config,
        )
    )


@api_v1.get("/student/repair-sessions/<session_id>/events/<event_item_id>/b1-participation")
def read_student_b1_participation(session_id: str, event_item_id: str):
    return jsonify(
        get_b1_participation(
            session_id,
            event_item_id,
            request.args.get("selected_event_id", ""),
            request.args.get("custom_name", ""),
            current_app.config,
        )
    )


@api_v1.patch("/student/repair-sessions/<session_id>/events/<event_item_id>")
def patch_student_repair_event(session_id: str, event_item_id: str):
    payload = request.get_json(silent=True) or {}
    return jsonify(
        update_event_item(
            session_id,
            event_item_id,
            action=str(payload.get("action", "")),
            selected_event_id=str(payload.get("selected_event_id", "")),
            custom_name=payload.get("custom_name") if isinstance(payload.get("custom_name"), str) else None,
            location_names=payload.get("location_names") if isinstance(payload.get("location_names"), dict) else {},
            participation_action=str(payload.get("participation_action", "")),
            linked_b1_event_item_id=str(payload.get("linked_b1_event_item_id", "")),
            values=payload.get("values") if isinstance(payload.get("values"), dict) else {},
            config=current_app.config,
        )
    )


@api_v1.post("/student/repair-sessions/<session_id>/events/skip")
def skip_student_repair_events(session_id: str):
    return jsonify(skip_event_workflow(session_id, current_app.config))


@api_v1.patch("/student/repair-sessions/<session_id>/event-checks/<issue_id>")
def patch_student_event_check(session_id: str, issue_id: str):
    payload = request.get_json(silent=True) or {}
    return jsonify(
        update_event_consistency(
            session_id,
            issue_id,
            action=str(payload.get("action", "")),
            value=payload.get("value"),
            config=current_app.config,
        )
    )


@api_v1.post("/student/repair-sessions/<session_id>/undo")
def undo_student_repair_action(session_id: str):
    return jsonify(undo_repair_action(session_id, current_app.config))


@api_v1.get("/student/repair-sessions/<session_id>/files/<kind>")
def download_student_repair_file(session_id: str, kind: str):
    path, filename, mimetype = repair_download(session_id, kind, current_app.config)
    return send_file(path, mimetype=mimetype, as_attachment=True, download_name=filename)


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
