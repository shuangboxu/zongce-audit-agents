from __future__ import annotations

import json
import re
import secrets
import shutil
import time
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Any

from werkzeug.datastructures import FileStorage

from zongce_fill_table2.b_event_catalog import BEventCatalog, load_b_event_catalog
from zongce_fill_table2.table1_events import (
    EventConsistencyIssue,
    add_b1_participation,
    apply_consistency_value,
    b1_participation_payload,
    c3_conversion_payload,
    clear_event_group,
    event_group_payload,
    event_needs_normalization,
    inspect_event_consistency,
    move_event_group_to_c3,
    normalize_event_group,
    scan_b_event_groups,
    search_catalog,
)
from zongce_fill_table2.table1_reader import parse_table1_source
from zongce_fill_table2.table1_repair import (
    RepairIssue,
    inspect_table1_repair_issues,
    patch_workbook_cell,
    recalculate_workbook,
    validate_repair_value,
)
from zongce_fill_table2.template_writer import fill_template_with_records

from ..core.errors import ApiError
from .student_output_naming import student_output_names
from .table2_service import _configured_template
from .upload_validation import save_and_validate_upload


SESSION_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{24,80}")
MANIFEST_NAME = "manifest.json"
WORKING_NAME = "working-table1.xlsx"
ORIGINAL_NAME = "original-table1.xlsx"
UNDO_NAME = "undo-table1.xlsx"
_UNDO_KEYS = (
    "skipped_issue_ids",
    "fixed_issue_ids",
    "event_decisions",
    "event_decision_aliases",
    "event_workflow_skipped",
    "event_pairing_separations",
    "consistency_decisions",
    "workbook_changed",
    "event_total_seen",
    "consistency_total_seen",
)


def _root(config: dict) -> Path:
    root = Path(str(config["REPAIR_JOB_DIR"])).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _cleanup_expired(config: dict) -> None:
    root = _root(config)
    cutoff = time.time() - int(config["REPAIR_SESSION_TTL_SECONDS"])
    for child in root.iterdir():
        if not child.is_dir():
            continue
        resolved = child.resolve()
        if resolved.parent != root:
            continue
        try:
            if child.stat().st_mtime < cutoff:
                shutil.rmtree(child)
        except FileNotFoundError:
            continue


def _session_dir(config: dict, session_id: str) -> Path:
    if not SESSION_ID_PATTERN.fullmatch(session_id):
        raise ApiError(404, "REPAIR_SESSION_NOT_FOUND", "修复会话不存在或已过期。")
    root = _root(config)
    path = (root / session_id).resolve()
    if path.parent != root or not path.is_dir():
        raise ApiError(404, "REPAIR_SESSION_NOT_FOUND", "修复会话不存在或已过期。")
    if path.stat().st_mtime < time.time() - int(config["REPAIR_SESSION_TTL_SECONDS"]):
        shutil.rmtree(path)
        raise ApiError(404, "REPAIR_SESSION_NOT_FOUND", "修复会话不存在或已过期。")
    path.touch()
    return path


def _read_manifest(path: Path) -> dict[str, Any]:
    try:
        return json.loads((path / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        raise ApiError(500, "INTERNAL_ERROR", "修复会话状态损坏。") from exc


def _write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    manifest["updated_at"] = int(time.time())
    temporary = path / f"{MANIFEST_NAME}.tmp"
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path / MANIFEST_NAME)


def _table1_path(path: Path, manifest: dict[str, Any]) -> Path:
    return path / str(manifest["table1_name"])


def _issues(path: Path, manifest: dict[str, Any]) -> list[RepairIssue]:
    return inspect_table1_repair_issues(_table1_path(path, manifest))


@lru_cache(maxsize=8)
def _cached_catalog(source: str, aliases: str, source_mtime: int, aliases_mtime: int) -> BEventCatalog:
    del source_mtime, aliases_mtime
    return load_b_event_catalog(source, aliases or None)


def _catalog(config: dict) -> BEventCatalog | None:
    configured = str(config.get("B_EVENT_CATALOG_PATH") or "").strip()
    if not configured:
        return None
    source = Path(configured)
    aliases = Path(str(config.get("B_EVENT_ALIASES_PATH") or "")) if config.get("B_EVENT_ALIASES_PATH") else None
    if not source.is_file():
        return None
    try:
        return _cached_catalog(
            str(source.resolve()),
            str(aliases.resolve()) if aliases and aliases.is_file() else "",
            source.stat().st_mtime_ns,
            aliases.stat().st_mtime_ns if aliases and aliases.is_file() else 0,
        )
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def _save_undo(path: Path, manifest: dict[str, Any]) -> None:
    shutil.copy2(_table1_path(path, manifest), path / UNDO_NAME)
    manifest["undo"] = {key: json.loads(json.dumps(manifest.get(key))) for key in _UNDO_KEYS}


def _clear_generated(path: Path) -> None:
    for name in ("corrected-table1.xlsx", "generated-table2.xlsx", "corrected-files.zip"):
        (path / name).unlink(missing_ok=True)


def _resolved_event_decisions(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    decisions = dict(manifest.get("event_decisions", {}))
    for alias_id, source_id in manifest.get("event_decision_aliases", {}).items():
        decision = decisions.get(str(source_id))
        if decision is not None:
            decisions[str(alias_id)] = decision
    return decisions


def _scan_event_groups(path: Path, manifest: dict[str, Any], catalog: BEventCatalog):
    return scan_b_event_groups(
        _table1_path(path, manifest),
        catalog,
        separated_pairing_ids=set(manifest.get("event_pairing_separations", [])),
    )


def _workflow_state(path: Path, manifest: dict[str, Any], config: dict) -> dict[str, Any]:
    issues = _issues(path, manifest)
    skipped = set(manifest.get("skipped_issue_ids", []))
    fixed = set(manifest.get("fixed_issue_ids", []))
    serialized_issues: list[dict[str, Any]] = []
    for issue in issues:
        item = issue.as_dict()
        item["status"] = "skipped" if issue.issue_id in skipped else "pending"
        serialized_issues.append(item)
    repair_pending = [item for item in serialized_issues if item["status"] == "pending"]

    catalog = _catalog(config)
    event_decisions: dict[str, dict[str, Any]] = manifest.get("event_decisions", {})
    resolved_event_decisions = _resolved_event_decisions(manifest)
    event_pending = []
    consistency_pending: list[EventConsistencyIssue] = []
    if catalog and not repair_pending and not manifest.get("event_workflow_skipped"):
        groups = _scan_event_groups(path, manifest, catalog)
        event_pending = [
            group
            for group in groups
            if event_needs_normalization(group) and group.event_item_id not in resolved_event_decisions
        ]
        event_seen = len(event_decisions) + len(event_pending)
        manifest["event_total_seen"] = max(int(manifest.get("event_total_seen", 0)), event_seen)
        if not event_pending:
            all_consistency = inspect_event_consistency(_table1_path(path, manifest), catalog, resolved_event_decisions)
            consistency_decisions = manifest.get("consistency_decisions", {})
            consistency_pending = [issue for issue in all_consistency if issue.issue_id not in consistency_decisions]
            consistency_seen = len(consistency_decisions) + len(consistency_pending)
            manifest["consistency_total_seen"] = max(int(manifest.get("consistency_total_seen", 0)), consistency_seen)

    ready = (path / "corrected-table1.xlsx").is_file() and (path / "generated-table2.xlsx").is_file()
    if ready:
        stage = "ready"
    elif repair_pending:
        stage = "repair_fields"
    elif event_pending:
        stage = "normalize_event_names"
    elif consistency_pending:
        stage = "review_event_fields"
    else:
        stage = "ready_to_finalize"
    return {
        "stage": stage,
        "issues": serialized_issues,
        "repair_pending": repair_pending,
        "fixed": fixed,
        "event_pending": event_pending,
        "consistency_pending": consistency_pending,
        "catalog": catalog,
        "ready": ready,
    }


def _session_payload(session_id: str, path: Path, manifest: dict[str, Any], config: dict) -> dict[str, Any]:
    state = _workflow_state(path, manifest, config)
    _write_manifest(path, manifest)
    serialized = state["issues"]
    fixed = state["fixed"]
    event_pending = state["event_pending"]
    consistency_pending = state["consistency_pending"]
    catalog = state["catalog"]
    event_total = max(int(manifest.get("event_total_seen", 0)), len(event_pending))
    event_processed = max(0, event_total - len(event_pending))
    consistency_total = max(int(manifest.get("consistency_total_seen", 0)), len(consistency_pending))
    consistency_processed = max(0, consistency_total - len(consistency_pending))
    current_event = event_group_payload(_table1_path(path, manifest), event_pending[0], catalog) if event_pending and catalog else None
    if current_event and catalog and event_pending[0].pairing_status == "b2_only":
        current_event["b1_link_candidates"] = [
            {
                "event_item_id": group.event_item_id,
                "title": group.original_title,
                "locations": [{"section": location.section, "row": location.row} for location in group.locations],
            }
            for group in _scan_event_groups(path, manifest, catalog)
            if group.pairing_status == "b1_only"
        ]
    current_consistency = consistency_pending[0].as_dict() if consistency_pending else None
    ready = bool(state["ready"])
    return {
        "session_id": session_id,
        "status": state["stage"],
        "issues": serialized,
        "counts": {
            "total": len(serialized) + len(fixed),
            "pending": len(state["repair_pending"]),
            "skipped": sum(item["status"] == "skipped" for item in serialized),
            "fixed": len(fixed),
        },
        "event_workflow": {
            "available": catalog is not None,
            "skipped": bool(manifest.get("event_workflow_skipped")),
            "catalog_version": catalog.version if catalog else None,
            "current": current_event,
            "counts": {"total": event_total, "processed": event_processed, "pending": len(event_pending)},
        },
        "consistency": {
            "current": current_consistency,
            "counts": {"total": consistency_total, "processed": consistency_processed, "pending": len(consistency_pending)},
        },
        "workbook_changed": bool(manifest.get("workbook_changed")),
        "can_undo": (path / UNDO_NAME).is_file() and bool(manifest.get("undo")),
        "expires_in_seconds": int(manifest["expires_at"]) - int(time.time()),
        "downloads": (
            {
                "table1": f"/api/v1/student/repair-sessions/{session_id}/files/table1",
                "table2": f"/api/v1/student/repair-sessions/{session_id}/files/table2",
                "all": f"/api/v1/student/repair-sessions/{session_id}/files/all",
            }
            if ready
            else None
        ),
    }


def create_repair_session(*, table1_file: FileStorage, template_file: FileStorage | None, config: dict) -> dict[str, Any]:
    _cleanup_expired(config)
    suffix = Path(table1_file.filename or "").suffix.lower()
    if suffix != ".xlsx":
        raise ApiError(415, "REPAIR_FILE_TYPE_UNSUPPORTED", "在线修复首版仅支持 .xlsx；请先在 Excel 中另存为 .xlsx。", {"field": "table1_file", "reason": "repair_requires_xlsx"})
    session_id = secrets.token_urlsafe(32)
    path = _root(config) / session_id
    path.mkdir(parents=False)
    try:
        uploaded = save_and_validate_upload(table1_file, path, "table1_file", 1, int(config["MAX_UPLOAD_BYTES"]))
        original = path / ORIGINAL_NAME
        uploaded.replace(original)
        stable_table1 = path / WORKING_NAME
        shutil.copy2(original, stable_table1)
        if template_file:
            uploaded_template = save_and_validate_upload(template_file, path, "template_file", 1, int(config["MAX_UPLOAD_BYTES"]))
            template_path = path / "table2-template.xlsx"
            uploaded_template.replace(template_path)
        else:
            template_path = path / "table2-template.xlsx"
            shutil.copy2(_configured_template(config), template_path)
        now = int(time.time())
        manifest: dict[str, Any] = {
            "created_at": now,
            "updated_at": now,
            "expires_at": now + int(config["REPAIR_SESSION_TTL_SECONDS"]),
            "table1_name": stable_table1.name,
            "original_name": original.name,
            "template_name": template_path.name,
            "skipped_issue_ids": [],
            "fixed_issue_ids": [],
            "event_decisions": {},
            "event_decision_aliases": {},
            "event_workflow_skipped": False,
            "event_pairing_separations": [],
            "consistency_decisions": {},
            "workbook_changed": False,
            "event_total_seen": 0,
            "consistency_total_seen": 0,
        }
        _write_manifest(path, manifest)
        return _session_payload(session_id, path, manifest, config)
    except Exception:
        shutil.rmtree(path, ignore_errors=True)
        raise


def get_repair_session(session_id: str, config: dict) -> dict[str, Any]:
    path = _session_dir(config, session_id)
    manifest = _read_manifest(path)
    return _session_payload(session_id, path, manifest, config)


def update_repair_issue(session_id: str, issue_id: str, *, action: str, value: Any, config: dict) -> dict[str, Any]:
    path = _session_dir(config, session_id)
    manifest = _read_manifest(path)
    issues = {issue.issue_id: issue for issue in _issues(path, manifest)}
    issue = issues.get(issue_id)
    if issue is None:
        raise ApiError(409, "REPAIR_ISSUE_STALE", "该问题已被修复或表格状态已更新，请刷新修复列表。")
    skipped = set(manifest.get("skipped_issue_ids", []))
    fixed = set(manifest.get("fixed_issue_ids", []))
    normalized: str | int | float | None = None
    if action == "set":
        if not issue.cell:
            raise ApiError(400, "REPAIR_VALUE_INVALID", "该问题无法在线修改，请选择跳过。")
        try:
            normalized = validate_repair_value(issue, value)
        except ValueError as exc:
            raise ApiError(400, "REPAIR_VALUE_INVALID", str(exc), {"issue_id": issue_id}) from exc
    elif action not in {"skip", "unskip"}:
        raise ApiError(400, "INVALID_REQUEST", "修复操作无效。", {"field": "action"})
    _save_undo(path, manifest)
    if action == "skip":
        skipped.add(issue_id)
    elif action == "unskip":
        skipped.discard(issue_id)
    elif action == "set":
        patch_workbook_cell(_table1_path(path, manifest), issue.sheet, issue.cell, normalized, str(issue.editor["type"]))
        skipped.discard(issue_id)
        fixed.add(issue_id)
        manifest["workbook_changed"] = True
    manifest["skipped_issue_ids"] = sorted(skipped)
    manifest["fixed_issue_ids"] = sorted(fixed)
    _clear_generated(path)
    _write_manifest(path, manifest)
    return _session_payload(session_id, path, manifest, config)


def search_repair_events(session_id: str, query: str, config: dict) -> dict[str, Any]:
    _session_dir(config, session_id)
    catalog = _catalog(config)
    if catalog is None:
        raise ApiError(503, "EVENT_CATALOG_UNAVAILABLE", "赛事名单暂不可用，可以跳过赛事规范化后继续。")
    return {"query": query, "options": search_catalog(catalog, query), "catalog_version": catalog.version}


def _event_group(path: Path, manifest: dict[str, Any], catalog: BEventCatalog, event_item_id: str):
    return next((group for group in _scan_event_groups(path, manifest, catalog) if group.event_item_id == event_item_id), None)


def get_event_conversion(session_id: str, event_item_id: str, selected_event_id: str, config: dict) -> dict[str, Any]:
    path = _session_dir(config, session_id)
    manifest = _read_manifest(path)
    catalog = _catalog(config)
    if catalog is None:
        raise ApiError(503, "EVENT_CATALOG_UNAVAILABLE", "赛事名单暂不可用。")
    group = _event_group(path, manifest, catalog, event_item_id)
    selected = catalog.get(selected_event_id)
    if group is None or selected is None or selected.classification != "c3":
        raise ApiError(409, "EVENT_ITEM_STALE", "赛事或所选 C3 条目已更新，请刷新后重试。")
    return c3_conversion_payload(_table1_path(path, manifest), group, selected)


def get_b1_participation(
    session_id: str,
    event_item_id: str,
    selected_event_id: str,
    custom_name: str,
    config: dict,
) -> dict[str, Any]:
    path = _session_dir(config, session_id)
    manifest = _read_manifest(path)
    catalog = _catalog(config)
    if catalog is None:
        raise ApiError(503, "EVENT_CATALOG_UNAVAILABLE", "赛事名单暂不可用。")
    group = _event_group(path, manifest, catalog, event_item_id)
    selected = catalog.get(selected_event_id)
    if group is None or group.pairing_status != "b2_only" or selected is None or selected.classification != "b_event":
        raise ApiError(409, "EVENT_ITEM_STALE", "赛事或所选 B1 补录项已更新，请刷新后重试。")
    return b1_participation_payload(_table1_path(path, manifest), group, selected, custom_name or selected.canonical_name)


def update_event_item(
    session_id: str,
    event_item_id: str,
    *,
    action: str,
    selected_event_id: str,
    custom_name: str | None,
    location_names: dict[str, Any],
    participation_action: str,
    linked_b1_event_item_id: str,
    values: dict[str, Any],
    config: dict,
) -> dict[str, Any]:
    path = _session_dir(config, session_id)
    manifest = _read_manifest(path)
    catalog = _catalog(config)
    if catalog is None:
        raise ApiError(503, "EVENT_CATALOG_UNAVAILABLE", "赛事名单暂不可用，可以跳过赛事规范化后继续。")
    group = _event_group(path, manifest, catalog, event_item_id)
    if group is None:
        raise ApiError(409, "EVENT_ITEM_STALE", "该赛事已处理或表格状态已更新，请刷新后重试。")
    if action == "separate":
        if group.pairing_status != "possible_pair":
            raise ApiError(400, "EVENT_DECISION_INVALID", "当前赛事组不需要拆开处理。")
        _save_undo(path, manifest)
        separations = set(manifest.get("event_pairing_separations", []))
        separations.add(group.pairing_id)
        manifest["event_pairing_separations"] = sorted(separations)
        _write_manifest(path, manifest)
        return _session_payload(session_id, path, manifest, config)
    selected = catalog.get(selected_event_id) if selected_event_id else None
    changed = False
    candidate = path / "candidate-table1.xlsx"
    candidate.unlink(missing_ok=True)
    try:
        if action == "keep":
            decision = {"action": "keep"}
        elif action == "normalize":
            if selected is None:
                raise ValueError("请选择赛事名单中的标准名称。")
            default_write_name = selected.canonical_name if custom_name is None else re.sub(r"\s+", " ", custom_name).strip()
            expected_coordinates = {location.name_coordinate for location in group.locations}
            if location_names:
                if set(location_names) != expected_coordinates:
                    raise ValueError("逐行赛事名称与当前赛事记录不一致，请刷新后重试。")
                normalized_names = {
                    coordinate: re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""
                    for coordinate, value in location_names.items()
                }
            else:
                normalized_names = {coordinate: default_write_name for coordinate in expected_coordinates}
            if any(not value for value in normalized_names.values()):
                raise ValueError("写入表1的赛事名称不能为空。")
            if any(len(value) > 200 for value in normalized_names.values()):
                raise ValueError("写入表1的赛事名称不能超过 200 个字符。")
            primary_write_name = normalized_names[group.locations[0].name_coordinate]
            if group.pairing_status == "b2_only" and selected.classification == "b_event":
                if participation_action not in {"create_b1", "link_existing", "previous_year", "keep_missing"}:
                    raise ValueError("请选择如何处理缺少的 B1 参与记录。")
            shutil.copy2(_table1_path(path, manifest), candidate)
            changed = normalize_event_group(candidate, group, location_names=normalized_names)
            if group.pairing_status == "b2_only" and selected.classification == "b_event":
                if participation_action == "create_b1":
                    b1_values = dict(values)
                    b1_values["name"] = primary_write_name
                    changed = add_b1_participation(candidate, group, selected, b1_values) or changed
                elif participation_action == "link_existing":
                    linked = _event_group(path, manifest, catalog, linked_b1_event_item_id)
                    if linked is None or linked.pairing_status != "b1_only":
                        raise ValueError("请选择仍然有效的 B1 参与记录。")
                    changed = normalize_event_group(candidate, linked, primary_write_name) or changed
            decision = {
                "action": "normalize",
                "selected_event_id": selected.event_id,
                "applied_name": primary_write_name,
                "applied_names": normalized_names,
                "participation_action": participation_action or None,
            }
        elif action == "move_to_c3":
            if selected is None or selected.classification != "c3":
                raise ValueError("所选赛事不属于 C3 名单。")
            shutil.copy2(_table1_path(path, manifest), candidate)
            changed = move_event_group_to_c3(candidate, group, selected, values)
            decision = {"action": "move_to_c3", "selected_event_id": selected.event_id}
        elif action == "delete":
            if selected is None or selected.classification != "no_credit":
                raise ValueError("只有“不加综测”名单中的项目可以从 B 类删除。")
            shutil.copy2(_table1_path(path, manifest), candidate)
            changed = clear_event_group(candidate, group)
            decision = {"action": "delete", "selected_event_id": selected.event_id}
        else:
            raise ValueError("赛事处理操作无效。")
    except ValueError as exc:
        candidate.unlink(missing_ok=True)
        raise ApiError(400, "EVENT_DECISION_INVALID", str(exc), {"event_item_id": event_item_id}) from exc
    _save_undo(path, manifest)
    if candidate.is_file():
        candidate.replace(_table1_path(path, manifest))
    decisions = dict(manifest.get("event_decisions", {}))
    decisions[event_item_id] = decision
    manifest["event_decisions"] = decisions
    manifest["workbook_changed"] = bool(manifest.get("workbook_changed")) or changed
    _clear_generated(path)
    _write_manifest(path, manifest)
    return _session_payload(session_id, path, manifest, config)


def skip_event_workflow(session_id: str, config: dict) -> dict[str, Any]:
    path = _session_dir(config, session_id)
    manifest = _read_manifest(path)
    _save_undo(path, manifest)
    manifest["event_workflow_skipped"] = True
    _write_manifest(path, manifest)
    return _session_payload(session_id, path, manifest, config)


def update_event_consistency(session_id: str, issue_id: str, *, action: str, value: Any, config: dict) -> dict[str, Any]:
    path = _session_dir(config, session_id)
    manifest = _read_manifest(path)
    catalog = _catalog(config)
    if catalog is None:
        raise ApiError(503, "EVENT_CATALOG_UNAVAILABLE", "赛事名单暂不可用。")
    issues = {
        issue.issue_id: issue
        for issue in inspect_event_consistency(_table1_path(path, manifest), catalog, _resolved_event_decisions(manifest))
    }
    issue = issues.get(issue_id)
    if issue is None:
        raise ApiError(409, "EVENT_CHECK_STALE", "该核对项已处理或表格状态已更新，请刷新后重试。")
    if action not in {"set", "keep"}:
        raise ApiError(400, "INVALID_REQUEST", "赛事核对操作无效。")
    candidate = path / "candidate-table1.xlsx"
    candidate.unlink(missing_ok=True)
    changed = False
    try:
        if action == "set":
            selected_value = value if value not in (None, "") else issue.expected_values[0]
            shutil.copy2(_table1_path(path, manifest), candidate)
            apply_consistency_value(candidate, issue, selected_value)
            changed = True
    except ValueError as exc:
        candidate.unlink(missing_ok=True)
        raise ApiError(400, "EVENT_CHECK_VALUE_INVALID", str(exc), {"issue_id": issue_id}) from exc
    _save_undo(path, manifest)
    if candidate.is_file():
        candidate.replace(_table1_path(path, manifest))
    if changed:
        manifest["workbook_changed"] = True
    decisions = dict(manifest.get("consistency_decisions", {}))
    decisions[issue_id] = {"action": action}
    manifest["consistency_decisions"] = decisions
    _clear_generated(path)
    _write_manifest(path, manifest)
    return _session_payload(session_id, path, manifest, config)


def undo_repair_action(session_id: str, config: dict) -> dict[str, Any]:
    path = _session_dir(config, session_id)
    manifest = _read_manifest(path)
    undo_file = path / UNDO_NAME
    undo_state = manifest.get("undo")
    if not undo_file.is_file() or not isinstance(undo_state, dict):
        raise ApiError(409, "UNDO_UNAVAILABLE", "当前没有可撤销的操作。")
    shutil.copy2(undo_file, _table1_path(path, manifest))
    for key in _UNDO_KEYS:
        if key in undo_state:
            manifest[key] = undo_state[key]
    manifest.pop("undo", None)
    undo_file.unlink(missing_ok=True)
    _clear_generated(path)
    _write_manifest(path, manifest)
    return _session_payload(session_id, path, manifest, config)


def finalize_repair_session(session_id: str, config: dict) -> dict[str, Any]:
    path = _session_dir(config, session_id)
    manifest = _read_manifest(path)
    state = _workflow_state(path, manifest, config)
    if state["stage"] != "ready_to_finalize":
        raise ApiError(409, "REPAIR_WORKFLOW_INCOMPLETE", "还有未处理的表1校对步骤。", {"stage": state["stage"]})

    corrected = path / "corrected-table1.xlsx"
    if bool(config.get("REPAIR_RECALCULATE", True)):
        try:
            recalculate_workbook(_table1_path(path, manifest), corrected, str(config.get("LIBREOFFICE_PATH") or "") or None)
        except RuntimeError as exc:
            raise ApiError(503, "FORMULA_RECALC_UNAVAILABLE", str(exc)) from exc
    else:
        shutil.copy2(_table1_path(path, manifest), corrected)

    records, logs = parse_table1_source(corrected)
    if logs or not records:
        raise ApiError(422, "INVALID_WORKBOOK", "修复后的表1无法生成表2。", {"field": "table1_file"})
    generated = path / "generated-table2.xlsx"
    fill_template_with_records(template_path=path / str(manifest["template_name"]), output_path=generated, records=records)
    output_names = student_output_names(records[0])
    archive = path / "corrected-files.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.write(corrected, output_names.table1)
        bundle.write(generated, output_names.table2)
    manifest["finalized_at"] = int(time.time())
    manifest.pop("undo", None)
    (path / UNDO_NAME).unlink(missing_ok=True)
    _write_manifest(path, manifest)
    return _session_payload(session_id, path, manifest, config)


def repair_download(session_id: str, kind: str, config: dict) -> tuple[Path, str, str]:
    path = _session_dir(config, session_id)
    files = {
        "table1": (path / "corrected-table1.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        "table2": (path / "generated-table2.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        "all": (path / "corrected-files.zip", "application/zip"),
    }
    if kind not in files:
        raise ApiError(404, "REPAIR_FILE_NOT_FOUND", "下载文件不存在。")
    file_path, mimetype = files[kind]
    if not file_path.is_file():
        raise ApiError(409, "REPAIR_NOT_FINALIZED", "请先完成校对并生成最终文件。")
    records, logs = parse_table1_source(path / "corrected-table1.xlsx")
    if logs or not records:
        raise ApiError(500, "INTERNAL_ERROR", "无法确定下载文件名称。")
    output_names = student_output_names(records[0])
    filename = {"table1": output_names.table1, "table2": output_names.table2, "all": output_names.archive}[kind]
    return file_path, filename, mimetype
