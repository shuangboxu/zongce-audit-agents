from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable


B1_COMPETITION = "学科竞赛（5分/次）"
B1_INNOVATION = "科创活动（10分/次）"

_LEVELS = ("国际级", "国家级", "省部级", "学校级", "校级", "院级")
_DOMAIN_TOKENS = (
    "数学",
    "化学",
    "物理",
    "英语",
    "翻译",
    "写作",
    "演讲",
    "词汇",
    "计算机",
    "机器人",
    "人工智能",
    "机械",
    "交通",
    "生物",
    "医学",
    "商业",
    "体育",
)
_BRAND_TOKENS = (
    "国才杯",
    "词达人杯",
    "英语世界杯",
    "catti杯",
    "21世纪杯",
    "高教社杯",
    "普译奖",
    "批改网杯",
    "海洋杯",
    "世纪杯",
)


def comparable_event_name(value: Any) -> str:
    text = unicodedata.normalize("NFKC", "" if value is None else str(value)).lower()
    text = text.replace("（", "(").replace("）", ")")
    text = re.sub(r"\s+", "", text)
    return re.sub(r"[，,。.;；:：·•—\-_/()\[\]{}<>《》“”\"'、！!？?]+", "", text)


def compact_event_name(value: Any) -> str:
    """Remove fill-time decorations while retaining the event's distinctive words."""

    text = comparable_event_name(value)
    text = re.sub(r"^(?:19|20)\d{2}年?", "", text)
    text = re.sub(r"第[0-9一二三四五六七八九十百零〇两]+届", "", text)
    text = re.sub(r"(?:国际级|国家级|省部级|学校级|校级|院级)$", "", text)
    text = re.sub(r"(?:一等奖|二等奖|三等奖|优秀奖|优秀|参与)$", "", text)
    return text


def exact_event_name(value: Any) -> str:
    """Normalize Unicode width and layout whitespace for exact catalog matching."""

    text = unicodedata.normalize("NFKC", "" if value is None else str(value))
    return re.sub(r"\s+", "", text)


def _alias_parts(name: str) -> set[str]:
    aliases = {name, name.replace("\r", " ").replace("\n", " ")}
    lines = [line.strip() for line in re.split(r"[\r\n]+", name) if line.strip()]
    aliases.update(lines)
    for line in lines:
        aliases.update(part.strip() for part in re.split(r"[；;、]", line) if len(compact_event_name(part)) >= 5)
    for parenthetical in re.findall(r"[（(]([^）)]+)[）)]", name):
        if len(compact_event_name(parenthetical)) >= 5:
            aliases.add(parenthetical.strip())
    return {alias for alias in aliases if compact_event_name(alias)}


def _event_name_variants(name: str) -> tuple[tuple[str, str], ...]:
    """Expand an explicitly semicolon-separated catalog row into standalone events.

    Some source rows store a shared series name on the first line and individual
    events on the next line, for example ``系列赛\n赛事甲；赛事乙``. Each pair
    returned here contains the complete canonical name and its short child name.
    Other punctuation and ordinary line breaks remain untouched because they may
    be part of one official event name.
    """

    lines = [line.strip() for line in re.split(r"[\r\n]+", name) if line.strip()]
    for index, line in enumerate(lines):
        parts = [part.strip() for part in re.split(r"[；;]", line) if part.strip()]
        if len(parts) < 2:
            continue
        prefix = " ".join(lines[:index]).strip()
        trailing = " ".join(lines[index + 1 :]).strip()
        if trailing:
            parts[-1] = f"{parts[-1]} {trailing}"
        return tuple(((f"{prefix} {part}" if prefix else part).strip(), part) for part in parts)
    return ((name, name),)


def _manual_aliases_by_variant(
    raw_name: str,
    variants: tuple[tuple[str, str], ...],
    manual_aliases: dict[str, list[str]],
) -> dict[str, set[str]]:
    assigned = {canonical_name: set(manual_aliases.get(canonical_name, [])) for canonical_name, _ in variants}
    raw_aliases = manual_aliases.get(raw_name, [])
    if len(variants) == 1:
        assigned[variants[0][0]].update(raw_aliases)
        return assigned
    for alias in raw_aliases:
        alias_key = compact_event_name(alias)
        best_name = max(
            variants,
            key=lambda variant: (
                compact_event_name(variant[1]) in alias_key,
                SequenceMatcher(None, alias_key, compact_event_name(variant[0])).ratio(),
            ),
        )[0]
        assigned[best_name].add(alias)
    return assigned


@dataclass(frozen=True)
class BEvent:
    event_id: str
    canonical_name: str
    display_name: str
    classification: str
    allowed_b1_types: tuple[str, ...]
    expected_b2_level: str | None
    level_policy: str
    department: str
    note: str
    source_sheets: tuple[str, ...]
    source_rows: tuple[int, ...]
    aliases: tuple[str, ...]
    conditional_type: bool = False

    def as_option(self, *, score: float | None = None, confidence: str | None = None) -> dict[str, Any]:
        item: dict[str, Any] = {
            "event_id": self.event_id,
            "canonical_name": self.canonical_name,
            "display_name": self.display_name,
            "classification": self.classification,
            "allowed_b1_types": list(self.allowed_b1_types),
            "expected_b2_level": self.expected_b2_level,
            "level_policy": self.level_policy,
            "department": self.department,
            "note": self.note,
            "source_sheets": list(self.source_sheets),
            "conditional_type": self.conditional_type,
        }
        if score is not None:
            item["score"] = round(score, 4)
        if confidence is not None:
            item["confidence"] = confidence
        return item


@dataclass(frozen=True)
class EventRecommendation:
    event: BEvent | None
    score: float
    confidence: str
    alternatives: tuple[tuple[BEvent, float], ...]


class BEventCatalog:
    def __init__(self, entries: Iterable[BEvent], version: str):
        self.entries = tuple(entries)
        self.version = version
        self._by_id = {entry.event_id: entry for entry in self.entries}
        self._exact_names = {exact_event_name(entry.canonical_name): entry for entry in self.entries}

    def get(self, event_id: str) -> BEvent | None:
        return self._by_id.get(event_id)

    def exact(self, title: str) -> BEvent | None:
        return self._exact_names.get(exact_event_name(title))

    def _score(self, query: str, event: BEvent) -> float:
        query_norm = compact_event_name(query)
        if not query_norm:
            return 0.0
        candidate_norms = {compact_event_name(event.canonical_name)}
        candidate_norms.update(compact_event_name(alias) for alias in event.aliases)
        candidate_norms.discard("")
        best = 0.0
        for candidate in candidate_norms:
            if query_norm == candidate:
                return 1.0
            if min(len(query_norm), len(candidate)) >= 5 and (query_norm in candidate or candidate in query_norm):
                score = 0.9 + 0.08 * min(len(query_norm), len(candidate)) / max(len(query_norm), len(candidate))
            else:
                ratio = SequenceMatcher(None, query_norm, candidate).ratio()
                query_grams = {query_norm[index : index + 2] for index in range(max(0, len(query_norm) - 1))}
                candidate_grams = {candidate[index : index + 2] for index in range(max(0, len(candidate) - 1))}
                union = query_grams | candidate_grams
                jaccard = len(query_grams & candidate_grams) / len(union) if union else 0.0
                score = 0.68 * ratio + 0.32 * jaccard
            query_domains = {token for token in _DOMAIN_TOKENS if token in query_norm}
            candidate_domains = {token for token in _DOMAIN_TOKENS if token in candidate}
            if query_domains and candidate_domains and query_domains.isdisjoint(candidate_domains):
                score -= 0.28
            query_brands = {token for token in _BRAND_TOKENS if token in query_norm}
            candidate_brands = {token for token in _BRAND_TOKENS if token in candidate}
            if query_brands and candidate_brands and query_brands.isdisjoint(candidate_brands):
                score -= 0.32
            best = max(best, score)
        return max(0.0, min(best, 1.0))

    def ranked(self, query: str, limit: int = 20) -> list[tuple[BEvent, float]]:
        ranked = sorted(
            ((entry, self._score(query, entry)) for entry in self.entries),
            key=lambda item: (-item[1], item[0].display_name),
        )
        if not query.strip():
            return [(entry, 0.0) for entry in sorted(self.entries, key=lambda item: item.display_name)[:limit]]
        return [item for item in ranked if item[1] > 0][:limit]

    def recommend(self, title: str) -> EventRecommendation:
        ranked = self.ranked(title, limit=5)
        if not ranked:
            return EventRecommendation(None, 0.0, "none", ())
        best_event, best_score = ranked[0]
        margin = best_score - (ranked[1][1] if len(ranked) > 1 else 0.0)
        if best_score >= 0.88 and margin >= 0.08:
            confidence = "high"
            event: BEvent | None = best_event
        elif best_score >= 0.72:
            confidence = "medium"
            event = best_event
        else:
            confidence = "low"
            event = None
        return EventRecommendation(event, best_score, confidence, tuple(ranked))


def _classification(sheet_name: str) -> str:
    if sheet_name == "计入C3文体加分":
        return "c3"
    if sheet_name == "目前不加综测":
        return "no_credit"
    return "b_event"


def _row_types(sheet_name: str, row: list[Any]) -> tuple[set[str], bool]:
    raw = ""
    if sheet_name == "固定赛事":
        raw = str(row[2]).strip() if len(row) > 2 else ""
    elif sheet_name == "动态赛事—竞赛":
        raw = "竞赛"
    elif sheet_name == "动态赛事—科创":
        raw = "科创"
    types: set[str] = set()
    if "竞赛" in raw:
        types.add(B1_COMPETITION)
    if "科创" in raw:
        types.add(B1_INNOVATION)
    return types, "竞赛" in raw and "科创" in raw


def _level(note: str) -> tuple[str | None, str]:
    if any(token in note for token in ("按证明", "按证书", "按奖状", "实际获奖等级", "证书实际", "奖状实际", "按实际情况")):
        return None, "proof_required"
    found: list[str] = []
    for level in _LEVELS:
        if level in note and not (level == "校级" and "学校级" in note):
            found.append(level)
    normalized = ["学校级" if value == "校级" else value for value in found]
    unique = list(dict.fromkeys(normalized))
    return (unique[0], "explicit") if len(unique) == 1 else (None, "unknown")


def _manual_aliases(path: str | Path | None) -> dict[str, list[str]]:
    if not path:
        return {}
    source = Path(path)
    if not source.is_file():
        return {}
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(name): [str(alias) for alias in aliases] for name, aliases in payload.items() if isinstance(aliases, list)}


def load_b_event_catalog(source_path: str | Path, aliases_path: str | Path | None = None) -> BEventCatalog:
    source = Path(source_path)
    payload = json.loads(source.read_text(encoding="utf-8"))
    manual_aliases = _manual_aliases(aliases_path)
    merged: dict[tuple[str, str], BEvent] = {}
    for sheet in payload.get("sheets", []):
        sheet_name = str(sheet.get("name", ""))
        classification = _classification(sheet_name)
        for row_number, raw_row in enumerate(sheet.get("rows", []), start=1):
            row = list(raw_row) if isinstance(raw_row, list) else []
            if len(row) < 2:
                continue
            name = str(row[1] or "").strip()
            if (
                not name
                or name in {"赛事", "竞赛", "科创", "A组为竞赛，C组为科创", "实践赛为竞赛，创新赛为科创"}
                or re.fullmatch(r"<text#\d+>", name)
            ):
                continue
            department = str(row[2] or "").strip() if len(row) > 2 else ""
            note = str(row[3] or "").strip() if len(row) > 3 else ""
            types, conditional = _row_types(sheet_name, row)
            expected_level, level_policy = _level(note)
            variants = _event_name_variants(name)
            variant_manual_aliases = _manual_aliases_by_variant(name, variants, manual_aliases)
            for canonical_name, short_name in variants:
                key = (classification, comparable_event_name(canonical_name))
                aliases = _alias_parts(canonical_name)
                aliases.add(short_name)
                aliases.update(variant_manual_aliases[canonical_name])
                event_id = "event_" + hashlib.sha256(f"{classification}|{key[1]}".encode("utf-8")).hexdigest()[:16]
                item = BEvent(
                    event_id=event_id,
                    canonical_name=canonical_name,
                    display_name=re.sub(r"\s+", " ", canonical_name).strip(),
                    classification=classification,
                    allowed_b1_types=tuple(sorted(types)),
                    expected_b2_level=expected_level,
                    level_policy=level_policy,
                    department=department,
                    note=note,
                    source_sheets=(sheet_name,),
                    source_rows=(row_number,),
                    aliases=tuple(sorted(aliases)),
                    conditional_type=conditional,
                )
                previous = merged.get(key)
                if previous is None:
                    merged[key] = item
                    continue
                combined_types = tuple(sorted(set(previous.allowed_b1_types) | set(item.allowed_b1_types)))
                combined_aliases = tuple(sorted(set(previous.aliases) | set(item.aliases)))
                explicit_levels = {
                    level
                    for level, item_level_policy in (
                        (previous.expected_b2_level, previous.level_policy),
                        (item.expected_b2_level, item.level_policy),
                    )
                    if level and item_level_policy == "explicit"
                }
                expected = next(iter(explicit_levels)) if len(explicit_levels) == 1 else None
                policy = (
                    "explicit"
                    if expected
                    else "proof_required"
                    if not explicit_levels and "proof_required" in {previous.level_policy, item.level_policy}
                    else "unknown"
                )
                merged[key] = replace(
                    previous,
                    allowed_b1_types=combined_types,
                    expected_b2_level=expected,
                    level_policy=policy,
                    department=" / ".join(dict.fromkeys(filter(None, (previous.department, item.department)))),
                    note=" / ".join(dict.fromkeys(filter(None, (previous.note, item.note)))),
                    source_sheets=tuple(dict.fromkeys((*previous.source_sheets, *item.source_sheets))),
                    source_rows=(*previous.source_rows, *item.source_rows),
                    aliases=combined_aliases,
                    conditional_type=previous.conditional_type or item.conditional_type,
                )
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    extracted_at = payload.get("extracted_at")
    manifest_path = source.parent / "manifest.json"
    if not extracted_at and manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            extracted_at = manifest.get("extracted_at")
        except (OSError, json.JSONDecodeError):
            extracted_at = None
    version = f"{extracted_at or payload.get('title') or 'catalog'}:{source_hash}"
    return BEventCatalog(merged.values(), version)
