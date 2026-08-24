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
from ...services.counselor_service import generate_counselor_publication
from ...services.assistant_service import (
    assistant_attachment,
    assistant_manifest,
    assistant_events,
    assistant_schema,
    assistant_template,
    audit_student_archives,
    generate_assistant_files,
    inspect_assistant_template_set,
    validate_assistant_template,
)
from ...services.proof_marking_service import analyze_document, locate_image
from ...services.ocr_job_service import cancel_pdf_ocr_job, enqueue_pdf_ocr, get_pdf_ocr_job


api_v1 = Blueprint("api_v1", __name__)
BEIJING_TZ = ZoneInfo("Asia/Shanghai")
XLSX_MIMETYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ZIP_MIMETYPE = "application/zip"
DOCX_MIMETYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@api_v1.get("/health")
def health():
    return jsonify({"status": "ok", "time": datetime.now(BEIJING_TZ).isoformat(), "request_id": g.request_id})


@api_v1.get("/assistant/manifest")
def read_assistant_manifest():
    return jsonify(assistant_manifest(current_app.config))


@api_v1.get("/assistant/schema")
def read_assistant_schema():
    return jsonify(assistant_schema(current_app.config))


@api_v1.get("/assistant/events")
def read_assistant_events():
    raw_limit = request.args.get("limit", "2000")
    try:
        limit = int(raw_limit)
    except ValueError as exc:
        raise ApiError(400, "INVALID_REQUEST", "赛事数量参数无效。", {"field": "limit"}) from exc
    return jsonify(assistant_events(current_app.config, request.args.get("q", ""), limit))


@api_v1.get("/assistant/templates/<kind>")
def download_assistant_template(kind: str):
    path = assistant_template(current_app.config, kind)
    return send_file(path, mimetype=XLSX_MIMETYPE, as_attachment=True, download_name=f"默认{kind}.xlsx")


@api_v1.get("/assistant/attachments/<kind>")
def download_assistant_attachment(kind: str):
    path, download_name = assistant_attachment(current_app.config, kind)
    return send_file(path, mimetype=DOCX_MIMETYPE, as_attachment=True, download_name=download_name)


@api_v1.post("/assistant/templates/validate")
def validate_uploaded_assistant_template():
    upload = request.files.get("template_file")
    if upload is None or not upload.filename:
        raise ApiError(400, "INVALID_REQUEST", "请选择自定义模板。", {"field": "template_file"})
    return jsonify(
        validate_assistant_template(
            upload=upload,
            kind=str(request.form.get("kind", "")),
            config=current_app.config,
        )
    )


@api_v1.post("/assistant/templates/inspect-set")
def inspect_uploaded_assistant_template_set():
    table1 = request.files.get("table1_template")
    table2 = request.files.get("table2_template")
    if table1 is None or not table1.filename or table2 is None or not table2.filename:
        raise ApiError(
            400,
            "INVALID_REQUEST",
            "请选择配套的表1和表2模板。",
            {"fields": ["table1_template", "table2_template"]},
        )
    return jsonify(inspect_assistant_template_set(
        table1_upload=table1,
        table2_upload=table2,
        config=current_app.config,
    ))


@api_v1.post("/assistant/generate")
def generate_assistant_workbooks():
    result = generate_assistant_files(
        project_json=request.form.get("project"),
        table1_template=request.files.get("table1_template"),
        table2_template=request.files.get("table2_template"),
        config=current_app.config,
        request_id=g.request_id,
    )
    response = send_file(
        BytesIO(result.payload),
        mimetype=ZIP_MIMETYPE,
        as_attachment=True,
        download_name=result.download_name,
    )
    response.headers["X-Table1-Name"] = result.table1_name.encode("utf-8").hex()
    response.headers["X-Table2-Name"] = result.table2_name.encode("utf-8").hex()
    response.headers["X-Temporary-Retention"] = "deleted"
    return response


@api_v1.post("/assistant/audit")
def audit_assistant_archives():
    uploads = [item for item in request.files.getlist("archives") if item and item.filename]
    return jsonify(audit_student_archives(
        uploads=uploads,
        config=current_app.config,
        request_id=g.request_id,
        require_table2=request.form.get("scope", "student") != "counselor",
        class_table2=request.files.get("class_table2"),
    ))


@api_v1.post("/assistant/proofs/locate-image")
def locate_assistant_proof_image():
    upload = request.files.get("proof_file")
    if upload is None or not upload.filename:
        raise ApiError(400, "INVALID_REQUEST", "请选择图片证明材料。", {"field": "proof_file"})
    return jsonify(locate_image(
        upload=upload,
        name=str(request.form.get("name", "")),
        student_id=str(request.form.get("student_id", "")),
        config=current_app.config,
    ))


@api_v1.post("/assistant/proofs/analyze-document")
def analyze_assistant_proof_document():
    upload = request.files.get("proof_file")
    if upload is None or not upload.filename:
        raise ApiError(400, "INVALID_REQUEST", "请选择PDF、Word或Excel证明材料。", {"field": "proof_file"})
    return jsonify(analyze_document(
        upload=upload,
        name=str(request.form.get("name", "")),
        student_id=str(request.form.get("student_id", "")),
        config=current_app.config,
    ))


@api_v1.post("/assistant/proofs/ocr-document")
def enqueue_assistant_proof_document_ocr():
    upload = request.files.get("proof_file")
    if upload is None or not upload.filename:
        raise ApiError(400, "INVALID_REQUEST", "请选择扫描型PDF证明材料。", {"field": "proof_file"})
    try:
        start_page = int(request.form.get("start_page", "1"))
        page_count = int(request.form.get("page_count", "1"))
    except ValueError as exc:
        raise ApiError(400, "INVALID_REQUEST", "PDF OCR页码参数无效。") from exc
    result = enqueue_pdf_ocr(
        upload=upload,
        name=str(request.form.get("name", "")),
        student_id=str(request.form.get("student_id", "")),
        start_page=start_page,
        requested_pages=page_count,
        config=current_app.config,
    )
    result["status_url"] = f"/api/v1/assistant/proofs/ocr-jobs/{result['job_id']}"
    return jsonify(result), 202


@api_v1.get("/assistant/proofs/ocr-jobs/<job_id>")
def read_assistant_proof_document_ocr(job_id: str):
    return jsonify(get_pdf_ocr_job(job_id, current_app.config))


@api_v1.delete("/assistant/proofs/ocr-jobs/<job_id>")
def cancel_assistant_proof_document_ocr(job_id: str):
    return jsonify(cancel_pdf_ocr_job(job_id, current_app.config))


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


@api_v1.post("/counselor/publication")
def counselor_publication():
    result = generate_counselor_publication(
        payload=request.get_json(silent=True),
        config=current_app.config,
        request_id=g.request_id,
    )
    response = send_file(
        BytesIO(result.payload),
        mimetype=XLSX_MIMETYPE,
        as_attachment=True,
        download_name=result.download_name or "辅导员综测公示表2.xlsx",
    )
    response.headers["X-Generated-Record-Count"] = str(result.record_count)
    return response
