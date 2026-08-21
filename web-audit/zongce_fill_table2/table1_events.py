from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable

from openpyxl import load_workbook

from .b_event_catalog import B1_COMPETITION, B1_INNOVATION, BEvent, BEventCatalog, compact_event_name, comparable_event_name
from .table1_completeness import MARKERS
from .table1_repair import (
    SECTION_FIELDS,
    _display_value,
    _editor_for_cell,
    _extended_validations,
    _find_marker_row,
    _merged_anchor,
    _preview_for_section,
    patch_workbook_cells,
    validate_editor_value,
)


SAFE_CLEAR_COLUMNS = {
    "B1实践创新参与": (3, 5, 7, 9, 12),
    "B2创新成果": (3, 4, 5, 7, 10, 11, 12),
}
SOURCE_FORMULA_COLUMNS = {
    "B1实践创新参与": (11, 13, 14, 15),
    "B2创新成果": (13, 14, 15),
}
C3_INPUT_COLUMNS = {"name": 3, "date": 5, "participation_score": 6, "award": 8, "proof": 12}
B1_INPUT_COLUMNS = {"name": 3, "date": 5, "contest_type": 7, "completion": 9, "proof": 12}
EVENT_LEVEL_QUALIFIERS = ("国际级", "国家级", "省部级", "学校级", "省级", "市级", "校级", "院级")


@dataclass(frozen=True)
class EventLocation:
    section: str
    row: int
    title: str

    @property
    def name_coordinate(self) -> str:
        return f"C{self.row}"

    def as_dict(self, preview: dict[str, Any]) -> dict[str, Any]:
        return {"section": self.section, "row": self.row, "cell": self.name_coordinate, "preview": preview}


@dataclass(frozen=True)
class EventGroup:
    event_item_id: str
    original_title: str
    locations: tuple[EventLocation, ...]
    exact_event: BEvent | None
    pairing_status: str
    pairing_id: str


@dataclass(frozen=True)
class EventConsistencyIssue:
    issue_id: str
    event_item_id: str
    event_id: str
    event_name: str
    section: str
    row: int
    cell: str
    field: str
    field_label: str
    current_value: str
    expected_values: tuple[str, ...]
    expected_labels: tuple[str, ...]
    editor: dict[str, Any]
    preview: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "issue_id": self.issue_id,
            "event_item_id": self.event_item_id,
            "event_id": self.event_id,
            "event_name": self.event_name,
            "section": self.section,
            "row": self.row,
            "cell": self.cell,
            "field": self.field,
            "field_label": self.field_label,
            "current_value": self.current_value,
            "expected_values": list(self.expected_values),
            "expected_labels": list(self.expected_labels),
            "editor": self.editor,
            "preview": self.preview,
        }


def _location_key(location: EventLocation) -> str:
    return f"{location.section}:{location.row}"


def _location_digest(prefix: str, locations: Iterable[EventLocation], *, prefer_b2: bool = False) -> str:
    items = tuple(locations)
    anchors = tuple(location for location in items if location.section == "B2创新成果") if prefer_b2 else items
    if not anchors:
        anchors = items
    value = "|".join(sorted(_location_key(location) for location in anchors))
    return prefix + hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _event_group(locations: Iterable[EventLocation], catalog: BEventCatalog, pairing_status: str) -> EventGroup:
    ordered = tuple(sorted(locations, key=lambda location: (location.row, location.section)))
    preferred = next((location for location in ordered if location.section == "B1实践创新参与"), ordered[0])
    exact_events = [catalog.exact(location.title) for location in ordered]
    exact_ids = {event.event_id for event in exact_events if event is not None}
    exact_event = exact_events[0] if len(exact_ids) == 1 and all(event is not None for event in exact_events) else None
    return EventGroup(
        _location_digest("event_item_", ordered, prefer_b2=True),
        preferred.title,
        ordered,
        exact_event,
        pairing_status,
        _location_digest("event_pair_", ordered),
    )


def _consistency_id(event_item_id: str, cell: str, field: str) -> str:
    return "event_check_" + hashlib.sha256(f"{event_item_id}|{cell}|{field}".encode("utf-8")).hexdigest()[:16]


def _section_bounds(ws) -> dict[str, tuple[int, int]]:
    rows = {key: _find_marker_row(ws, marker) for key, marker in MARKERS.items()}
    required = ("b1", "b2", "c1", "c3", "c4")
    if any(rows[key] is None for key in required):
        return {}
    b2_end_marker = rows.get("academic") or rows["c1"]
    return {
        "B1实践创新参与": (int(rows["b1"]) + 1, int(rows["b2"]) - 1),
        "B2创新成果": (int(rows["b2"]) + 1, int(b2_end_marker) - 1),
        "C3文体活动": (int(rows["c3"]) + 1, int(rows["c4"]) - 1),
    }


def _event_month(ws, location: EventLocation) -> str:
    column = 5 if location.section == "B1实践创新参与" else 4
    value = _display_value(ws.cell(location.row, column).value)
    match = re.search(r"((?:19|20)\d{2})[-/.年](\d{1,2})", value)
    return f"{match.group(1)}-{int(match.group(2)):02d}" if match else ""


def _dates_compatible(ws, left: list[EventLocation], right: list[EventLocation]) -> bool:
    left_months = {_event_month(ws, location) for location in left} - {""}
    right_months = {_event_month(ws, location) for location in right} - {""}
    if not left_months or not right_months:
        return True
    return bool({month[:4] for month in left_months} & {month[:4] for month in right_months})


def _recommended_event_id(catalog: BEventCatalog, locations: list[EventLocation]) -> str | None:
    recommendations = [catalog.recommend(location.title) for location in locations]
    confident = [item.event.event_id for item in recommendations if item.event is not None and item.score >= 0.72]
    return confident[0] if confident and len(set(confident)) == 1 else None


def _title_similarity(left: list[EventLocation], right: list[EventLocation]) -> float:
    return max(
        SequenceMatcher(None, comparable_event_name(a.title), comparable_event_name(b.title)).ratio()
        for a in left
        for b in right
    )


def scan_b_event_groups(
    path: str | Path,
    catalog: BEventCatalog,
    sheet_name: str = "Sheet1",
    *,
    separated_pairing_ids: set[str] | None = None,
) -> list[EventGroup]:
    workbook = load_workbook(path, data_only=True, keep_links=False)
    if sheet_name not in workbook.sheetnames:
        return []
    ws = workbook[sheet_name]
    bounds = _section_bounds(ws)
    grouped: dict[str, list[EventLocation]] = {}
    for section in ("B1实践创新参与", "B2创新成果"):
        start, end = bounds.get(section, (1, 0))
        for row in range(start, end + 1):
            title = _display_value(ws.cell(row, 3).value).strip()
            if not title:
                continue
            key = comparable_event_name(title)
            grouped.setdefault(key, []).append(EventLocation(section, row, title))
    separated = separated_pairing_ids or set()
    raw_groups = list(grouped.values())
    paired_groups: list[EventGroup] = []
    b1_only: list[list[EventLocation]] = []
    b2_only: list[list[EventLocation]] = []
    for locations in raw_groups:
        sections = {location.section for location in locations}
        if len(sections) > 1:
            paired_groups.append(_event_group(locations, catalog, "paired"))
        elif "B1实践创新参与" in sections:
            b1_only.append(locations)
        else:
            b2_only.append(locations)

    used_b1: set[int] = set()
    used_b2: set[int] = set()
    catalog_b1: dict[str, list[int]] = {}
    catalog_b2: dict[str, list[int]] = {}
    for index, locations in enumerate(b1_only):
        event_id = _recommended_event_id(catalog, locations)
        if event_id:
            catalog_b1.setdefault(event_id, []).append(index)
    for index, locations in enumerate(b2_only):
        event_id = _recommended_event_id(catalog, locations)
        if event_id:
            catalog_b2.setdefault(event_id, []).append(index)
    for event_id in catalog_b1.keys() & catalog_b2.keys():
        left_indexes = catalog_b1[event_id]
        right_indexes = catalog_b2[event_id]
        locations = [location for index in left_indexes for location in b1_only[index]]
        locations.extend(location for index in right_indexes for location in b2_only[index])
        if not _dates_compatible(ws, [location for location in locations if location.section == "B1实践创新参与"], [location for location in locations if location.section == "B2创新成果"]):
            continue
        candidate = _event_group(locations, catalog, "possible_pair")
        if candidate.pairing_id in separated:
            continue
        paired_groups.append(candidate)
        used_b1.update(left_indexes)
        used_b2.update(right_indexes)

    remaining_b1 = [index for index in range(len(b1_only)) if index not in used_b1]
    remaining_b2 = [index for index in range(len(b2_only)) if index not in used_b2]
    scores = {
        (left, right): _title_similarity(b1_only[left], b2_only[right])
        for left in remaining_b1
        for right in remaining_b2
        if _dates_compatible(ws, b1_only[left], b2_only[right])
    }
    for left in remaining_b1:
        options = [(right, scores.get((left, right), 0.0)) for right in remaining_b2]
        if not options:
            continue
        right, score = max(options, key=lambda item: item[1])
        reverse = max(((candidate, scores.get((candidate, right), 0.0)) for candidate in remaining_b1), key=lambda item: item[1])
        if score < 0.86 or reverse[0] != left:
            continue
        candidate = _event_group((*b1_only[left], *b2_only[right]), catalog, "possible_pair")
        if candidate.pairing_id in separated:
            continue
        paired_groups.append(candidate)
        used_b1.add(left)
        used_b2.add(right)

    groups = paired_groups
    groups.extend(_event_group(b1_only[index], catalog, "b1_only") for index in range(len(b1_only)) if index not in used_b1)
    groups.extend(_event_group(b2_only[index], catalog, "b2_only") for index in range(len(b2_only)) if index not in used_b2)
    return sorted(groups, key=lambda item: min((location.row for location in item.locations), default=0))


def event_needs_normalization(group: EventGroup) -> bool:
    return (
        group.pairing_status in {"possible_pair", "b2_only"}
        or group.exact_event is None
        or group.exact_event.classification != "b_event"
    )


def event_group_payload(
    path: str | Path,
    group: EventGroup,
    catalog: BEventCatalog,
    *,
    sheet_name: str = "Sheet1",
) -> dict[str, Any]:
    values_workbook = load_workbook(path, data_only=True, keep_links=False)
    values_ws = values_workbook[sheet_name]
    recommendation = catalog.recommend(group.original_title)
    suggested_event = group.exact_event or recommendation.event
    locations = []
    for location in group.locations:
        item = location.as_dict(_preview_for_section(values_ws, location.section, location.row, location.name_coordinate))
        item["original_title"] = location.title
        item.update(_event_write_name_suggestion(location.title, suggested_event.canonical_name if suggested_event else ""))
        locations.append(item)
    b1_count = sum(location.section == "B1实践创新参与" for location in group.locations)
    b2_count = sum(location.section == "B2创新成果" for location in group.locations)
    if group.exact_event is not None and group.exact_event.classification != "b_event":
        recommended = group.exact_event.as_option(score=1.0, confidence="high")
        alternatives = [recommended]
        alternatives.extend(
            event.as_option(score=score)
            for event, score in recommendation.alternatives
            if event.event_id != group.exact_event.event_id
        )
    else:
        recommended = recommendation.event.as_option(score=recommendation.score, confidence=recommendation.confidence) if recommendation.event else None
        alternatives = [event.as_option(score=score) for event, score in recommendation.alternatives]
    return {
        "event_item_id": group.event_item_id,
        "original_title": group.original_title,
        "pairing_status": group.pairing_status,
        "pairing_id": group.pairing_id,
        "distinct_titles": list(dict.fromkeys(location.title for location in group.locations)),
        "locations": locations,
        "record_counts": {
            "b1": b1_count,
            "b2": b2_count,
            "total": len(group.locations),
            "allows_multiple": True,
        },
        "recommended": recommended,
        "alternatives": alternatives,
        "catalog_version": catalog.version,
    }


def _event_write_name_suggestion(original_title: str, canonical_name: str) -> dict[str, Any]:
    original = re.sub(r"\s+", " ", original_title).strip()
    canonical = re.sub(r"\s+", " ", canonical_name).strip()
    if not canonical:
        return {"suggested_name": original, "name_qualifier": "", "preserve_original_name": True}
    qualifier_pattern = "|".join(re.escape(qualifier) for qualifier in EVENT_LEVEL_QUALIFIERS)
    qualifiers = [qualifier for qualifier in re.findall(qualifier_pattern, original) if qualifier not in canonical]
    qualifiers = list(dict.fromkeys(qualifiers))
    original_without_levels = re.sub(qualifier_pattern, "", original)
    original_base = compact_event_name(original_without_levels)
    canonical_base = compact_event_name(canonical)
    only_style_difference = comparable_event_name(original) == comparable_event_name(canonical)
    recognizable_base = bool(
        original_base
        and canonical_base
        and (
            original_base == canonical_base
            or (min(len(original_base), len(canonical_base)) >= 5 and original_base in canonical_base)
        )
    )
    if only_style_difference or recognizable_base:
        qualifier = "、".join(qualifiers)
        suggested = f"{canonical}（{qualifier}）" if qualifier else canonical
        return {"suggested_name": suggested, "name_qualifier": qualifier, "preserve_original_name": False}
    return {"suggested_name": original, "name_qualifier": "", "preserve_original_name": True}


def search_catalog(catalog: BEventCatalog, query: str, limit: int = 20) -> list[dict[str, Any]]:
    return [event.as_option(score=score) for event, score in catalog.ranked(query, limit=limit)]


def _input_value(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return _display_value(value)


def _first_source_value(ws, locations: Iterable[EventLocation], section: str, column: int) -> Any:
    for location in locations:
        if location.section == section:
            value = ws.cell(location.row, column).value
            if value not in (None, ""):
                return value
    return None


def _c3_target_row(ws, bounds: dict[str, tuple[int, int]], title: str) -> tuple[int | None, str]:
    start, end = bounds.get("C3文体活动", (1, 0))
    title_key = comparable_event_name(title)
    for row in range(start, end + 1):
        if title_key and comparable_event_name(ws.cell(row, 3).value) == title_key:
            return row, "existing"
    for row in range(start, end + 1):
        if all(ws.cell(row, column).value in (None, "") for column in C3_INPUT_COLUMNS.values()):
            return row, "empty"
    return None, "full"


def _empty_b1_row(ws, bounds: dict[str, tuple[int, int]]) -> int | None:
    start, end = bounds.get("B1实践创新参与", (1, 0))
    for row in range(start, end + 1):
        if all(ws.cell(row, column).value in (None, "") for column in B1_INPUT_COLUMNS.values()):
            return row
    return None


def _completion_default(editor: dict[str, Any]) -> str:
    options = [str(option) for option in editor.get("options", [])] if editor.get("type") == "select" else []
    return next((option for option in options if "参与" in option and "完成" in option), options[0] if len(options) == 1 else "")


def b1_participation_payload(
    path: str | Path,
    group: EventGroup,
    selected_event: BEvent,
    custom_name: str | None = None,
    sheet_name: str = "Sheet1",
) -> dict[str, Any]:
    workbook = load_workbook(path, data_only=False, keep_links=False)
    values_workbook = load_workbook(path, data_only=True, keep_links=False)
    ws = workbook[sheet_name]
    values_ws = values_workbook[sheet_name]
    bounds = _section_bounds(ws)
    row = _empty_b1_row(values_ws, bounds)
    if row is None:
        return {"available": False, "reason": "B1 区域没有可用空行，请在 Excel 中补录后重新上传。"}
    validations = _extended_validations(path, sheet_name)
    source_values: dict[str, Any] = {
        "name": custom_name or selected_event.canonical_name,
        "date": _first_source_value(values_ws, group.locations, "B2创新成果", 4),
        "contest_type": None,
        "completion": None,
        "proof": _first_source_value(values_ws, group.locations, "B2创新成果", 12),
    }
    fields: list[dict[str, Any]] = []
    labels = {"name": "赛事名称", "date": "赛事开始时间", "contest_type": "竞赛类型", "completion": "完成情况", "proof": "证明材料"}
    for key, column in B1_INPUT_COLUMNS.items():
        coordinate = _merged_anchor(ws, ws.cell(row, column).coordinate)
        editor = _editor_for_cell(workbook, ws, coordinate, validations)
        if key == "contest_type":
            actual = _actual_b1_options(editor, selected_event.allowed_b1_types)
            source_values[key] = actual[0] if len(actual) == 1 else None
        elif key == "completion":
            source_values[key] = _completion_default(editor)
        proposed_value = _input_value(source_values[key])
        if editor.get("type") == "select" and proposed_value not in [str(option) for option in editor.get("options", [])]:
            proposed_value = ""
        fields.append({"key": key, "label": labels[key], "cell": coordinate, "value": proposed_value, "editor": editor})
    return {"available": True, "target_row": row, "fields": fields}


def add_b1_participation(
    path: str | Path,
    group: EventGroup,
    selected_event: BEvent,
    values: dict[str, Any],
    sheet_name: str = "Sheet1",
) -> bool:
    plan = b1_participation_payload(path, group, selected_event, str(values.get("name") or ""), sheet_name)
    if not plan.get("available"):
        raise ValueError(str(plan.get("reason") or "B1 区域没有可用空行。"))
    changes: list[tuple[str, str, str | int | float | None, str]] = []
    for field in plan["fields"]:
        raw_value = values.get(field["key"], field["value"])
        if raw_value in (None, "") and field["value"] not in (None, ""):
            raw_value = field["value"]
        try:
            normalized = validate_editor_value(field["editor"], raw_value)
        except ValueError as exc:
            raise ValueError(f"{field['label']}：{exc}") from exc
        changes.append((sheet_name, field["cell"], normalized, str(field["editor"].get("type") or "text")))
    patch_workbook_cells(path, changes)
    return True


def c3_conversion_payload(
    path: str | Path,
    group: EventGroup,
    selected_event: BEvent,
    sheet_name: str = "Sheet1",
) -> dict[str, Any]:
    workbook = load_workbook(path, data_only=False, keep_links=False)
    values_workbook = load_workbook(path, data_only=True, keep_links=False)
    ws = workbook[sheet_name]
    values_ws = values_workbook[sheet_name]
    bounds = _section_bounds(ws)
    row, mode = _c3_target_row(values_ws, bounds, selected_event.canonical_name)
    if row is None:
        return {"available": False, "reason": "C3 区域没有可用空行，请在 Excel 中移动后再上传。"}
    validations = _extended_validations(path, sheet_name)
    source_values = {
        "name": selected_event.canonical_name,
        "date": _first_source_value(values_ws, group.locations, "B2创新成果", 4)
        or _first_source_value(values_ws, group.locations, "B1实践创新参与", 5),
        "participation_score": None,
        "award": _first_source_value(values_ws, group.locations, "B2创新成果", 7),
        "proof": _first_source_value(values_ws, group.locations, "B2创新成果", 12)
        or _first_source_value(values_ws, group.locations, "B1实践创新参与", 12),
    }
    fields: list[dict[str, Any]] = []
    labels = {"name": "活动名称", "date": "活动举办时间", "participation_score": "参与分", "award": "获奖等级", "proof": "证明材料"}
    for key, column in C3_INPUT_COLUMNS.items():
        coordinate = _merged_anchor(ws, ws.cell(row, column).coordinate)
        editor = _editor_for_cell(workbook, ws, coordinate, validations)
        existing = values_ws[coordinate].value
        proposed = existing if existing not in (None, "") else source_values[key]
        proposed_value = _input_value(proposed)
        if editor.get("type") == "select" and proposed_value not in [str(option) for option in editor.get("options", [])]:
            proposed_value = ""
        fields.append(
            {
                "key": key,
                "label": labels[key],
                "cell": coordinate,
                "value": proposed_value,
                "editor": editor,
            }
        )
    return {"available": True, "target_row": row, "target_mode": mode, "fields": fields}


def normalize_event_group(
    path: str | Path,
    group: EventGroup,
    canonical_name: str | None = None,
    sheet_name: str = "Sheet1",
    *,
    location_names: dict[str, str] | None = None,
) -> bool:
    names = location_names or {location.name_coordinate: str(canonical_name or "") for location in group.locations}
    expected_coordinates = {location.name_coordinate for location in group.locations}
    if set(names) != expected_coordinates:
        raise ValueError("逐行赛事名称与当前赛事记录不一致，请刷新后重试。")
    changes = [
        (sheet_name, location.name_coordinate, names[location.name_coordinate], "text")
        for location in group.locations
        if location.title != names[location.name_coordinate]
    ]
    if changes:
        patch_workbook_cells(path, changes)
    return bool(changes)


def clear_event_group(path: str | Path, group: EventGroup, sheet_name: str = "Sheet1") -> bool:
    workbook = load_workbook(path, data_only=False, keep_links=False)
    ws = workbook[sheet_name]
    changes: list[tuple[str, str, None, str]] = []
    for location in group.locations:
        for column in SAFE_CLEAR_COLUMNS[location.section]:
            coordinate = _merged_anchor(ws, ws.cell(location.row, column).coordinate)
            changes.append((sheet_name, coordinate, None, "text"))
        for column in SOURCE_FORMULA_COLUMNS[location.section]:
            coordinate = _merged_anchor(ws, ws.cell(location.row, column).coordinate)
            changes.append((sheet_name, coordinate, None, "formula_cache"))
    patch_workbook_cells(path, changes)
    return bool(changes)


def move_event_group_to_c3(
    path: str | Path,
    group: EventGroup,
    selected_event: BEvent,
    values: dict[str, Any],
    sheet_name: str = "Sheet1",
) -> bool:
    plan = c3_conversion_payload(path, group, selected_event, sheet_name=sheet_name)
    if not plan.get("available"):
        raise ValueError(str(plan.get("reason") or "C3 区域没有可用空行。"))
    normalized_values: dict[str, str | int | float] = {}
    for field in plan["fields"]:
        raw_value = values.get(field["key"], field["value"])
        normalized = validate_editor_value(field["editor"], raw_value)
        if normalized is None:  # pragma: no cover - fields are required
            raise ValueError(f"{field['label']}不能为空。")
        normalized_values[field["key"]] = normalized
    workbook = load_workbook(path, data_only=False, keep_links=False)
    ws = workbook[sheet_name]
    changes: list[tuple[str, str, str | int | float | None, str]] = []
    for field in plan["fields"]:
        editor_type = str(field["editor"].get("type") or "text")
        changes.append((sheet_name, field["cell"], normalized_values[field["key"]], editor_type))
    for location in group.locations:
        for column in SAFE_CLEAR_COLUMNS[location.section]:
            coordinate = _merged_anchor(ws, ws.cell(location.row, column).coordinate)
            changes.append((sheet_name, coordinate, None, "text"))
        for column in SOURCE_FORMULA_COLUMNS[location.section]:
            coordinate = _merged_anchor(ws, ws.cell(location.row, column).coordinate)
            changes.append((sheet_name, coordinate, None, "formula_cache"))
    patch_workbook_cells(path, changes)
    return True


def _canonical_b1_type(value: Any) -> str:
    text = _display_value(value)
    if "科创" in text:
        return B1_INNOVATION
    if "竞赛" in text:
        return B1_COMPETITION
    return text


def _canonical_level(value: Any) -> str:
    text = _display_value(value)
    return "学校级" if text == "校级" else text


def _actual_b1_options(editor: dict[str, Any], allowed: tuple[str, ...]) -> tuple[str, ...]:
    options = [str(option) for option in editor.get("options", [])] if editor.get("type") == "select" else []
    if not options:
        return allowed
    result: list[str] = []
    for expected in allowed:
        matching = [option for option in options if _canonical_b1_type(option) == expected]
        result.extend(matching or ([expected] if expected in options else []))
    return tuple(dict.fromkeys(result))


def _actual_level_options(editor: dict[str, Any], expected: str) -> tuple[str, ...]:
    options = [str(option) for option in editor.get("options", [])] if editor.get("type") == "select" else []
    if not options:
        return (expected,)
    matching = tuple(option for option in options if _canonical_level(option) == expected)
    return matching or ((expected,) if expected in options else ())


def resolved_event_mapping(
    group: EventGroup,
    decisions: dict[str, dict[str, Any]],
    catalog: BEventCatalog,
) -> BEvent | None:
    decision = decisions.get(group.event_item_id, {})
    if decision.get("action") == "normalize":
        event = catalog.get(str(decision.get("selected_event_id", "")))
        return event if event and event.classification == "b_event" else None
    if group.exact_event is not None and group.exact_event.classification == "b_event":
        return group.exact_event
    return None


def inspect_event_consistency(
    path: str | Path,
    catalog: BEventCatalog,
    decisions: dict[str, dict[str, Any]],
    sheet_name: str = "Sheet1",
) -> list[EventConsistencyIssue]:
    workbook = load_workbook(path, data_only=False, keep_links=False)
    values_workbook = load_workbook(path, data_only=True, keep_links=False)
    ws = workbook[sheet_name]
    values_ws = values_workbook[sheet_name]
    validations = _extended_validations(path, sheet_name)
    issues: list[EventConsistencyIssue] = []
    for group in scan_b_event_groups(path, catalog, sheet_name=sheet_name):
        event = resolved_event_mapping(group, decisions, catalog)
        if event is None:
            continue
        for location in group.locations:
            if location.section == "B1实践创新参与" and event.allowed_b1_types:
                coordinate = _merged_anchor(ws, ws.cell(location.row, 7).coordinate)
                current = _display_value(values_ws[coordinate].value)
                if _canonical_b1_type(current) in event.allowed_b1_types:
                    continue
                editor = _editor_for_cell(workbook, ws, coordinate, validations)
                actual = _actual_b1_options(editor, event.allowed_b1_types)
                if not actual:
                    continue
                issues.append(EventConsistencyIssue(
                    _consistency_id(group.event_item_id, coordinate, "b1_type"), group.event_item_id, event.event_id,
                    event.canonical_name, location.section, location.row, coordinate, "b1_type", "竞赛类型", current,
                    actual, event.allowed_b1_types, editor,
                    _preview_for_section(values_ws, location.section, location.row, coordinate),
                ))
            if location.section == "B2创新成果" and event.expected_b2_level and event.level_policy == "explicit":
                coordinate = _merged_anchor(ws, ws.cell(location.row, 5).coordinate)
                current = _display_value(values_ws[coordinate].value)
                if _canonical_level(current) == event.expected_b2_level:
                    continue
                editor = _editor_for_cell(workbook, ws, coordinate, validations)
                actual = _actual_level_options(editor, event.expected_b2_level)
                if not actual:
                    continue
                issues.append(EventConsistencyIssue(
                    _consistency_id(group.event_item_id, coordinate, "b2_level"), group.event_item_id, event.event_id,
                    event.canonical_name, location.section, location.row, coordinate, "b2_level", "赛事级别", current,
                    actual, (event.expected_b2_level,), editor,
                    _preview_for_section(values_ws, location.section, location.row, coordinate),
                ))
    return issues


def apply_consistency_value(path: str | Path, issue: EventConsistencyIssue, value: Any, sheet_name: str = "Sheet1") -> None:
    text = str(value or "").strip()
    if text not in issue.expected_values:
        raise ValueError("修改值不在赛事名单对应的可选范围内。")
    normalized = validate_editor_value(issue.editor, text)
    patch_workbook_cells(path, [(sheet_name, issue.cell, normalized, str(issue.editor.get("type") or "text"))])
