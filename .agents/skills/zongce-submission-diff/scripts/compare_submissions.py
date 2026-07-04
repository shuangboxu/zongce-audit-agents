#!/usr/bin/env python
"""对比同一学生两次综测材料，生成增量审核目标。"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[4]
AUDIT_SCRIPTS = PROJECT_ROOT / ".agents" / "skills" / "zongce-human-audit" / "scripts"
if str(AUDIT_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(AUDIT_SCRIPTS))

import audit_materials as audit  # noqa: E402


CHANGED_FIELDS = [
    "change_type",
    "category",
    "student_key",
    "item_code",
    "section",
    "field",
    "old_value",
    "new_value",
    "old_file",
    "new_file",
    "message",
]

TARGET_FIELDS = [
    "target_type",
    "student_key",
    "item_code",
    "section",
    "reason",
    "source",
    "evidence_file",
    "suggested_review",
    "previous_issue_type",
    "previous_severity",
    "message",
]


@dataclass
class PreviousContext:
    output_dir: Path | None
    issues: list[dict[str, str]]


def normalize_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def read_csv_if_exists(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as fp:
        return [dict(row) for row in csv.DictReader(fp)]


def add_change(
    changes: list[dict[str, Any]],
    *,
    change_type: str,
    category: str,
    student_key: str,
    item_code: str = "",
    section: str = "",
    field: str = "",
    old_value: Any = "",
    new_value: Any = "",
    old_file: str = "",
    new_file: str = "",
    message: str = "",
) -> None:
    changes.append(
        {
            "change_type": change_type,
            "category": category,
            "student_key": student_key,
            "item_code": item_code,
            "section": section,
            "field": field,
            "old_value": normalize_value(old_value),
            "new_value": normalize_value(new_value),
            "old_file": old_file,
            "new_file": new_file,
            "message": message,
        }
    )


def add_target(
    targets: list[dict[str, Any]],
    *,
    target_type: str,
    student_key: str,
    item_code: str = "",
    section: str = "",
    reason: str,
    source: str,
    evidence_file: str = "",
    suggested_review: str = "",
    previous_issue_type: str = "",
    previous_severity: str = "",
    message: str = "",
) -> None:
    targets.append(
        {
            "target_type": target_type,
            "student_key": student_key,
            "item_code": item_code,
            "section": section,
            "reason": reason,
            "source": source,
            "evidence_file": evidence_file,
            "suggested_review": suggested_review,
            "previous_issue_type": previous_issue_type,
            "previous_severity": previous_severity,
            "message": message,
        }
    )


def build_manifest_from_folder(folder: Path) -> dict[str, Any]:
    issues: list[audit.Issue] = []
    table1_files, table2_files = audit.find_table_files(folder)
    table1 = audit.parse_table1_file(table1_files[0], issues) if table1_files else None
    table2_records = audit.parse_table2_file(table2_files[0], issues) if table2_files else []
    _, proof_records = audit.build_proof_index(folder, table1)
    return audit.build_submission_manifest(folder, table1, table2_records, proof_records)


def load_manifest(path: Path, student_key: str = "") -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if "submissions" not in payload:
        return payload
    submissions = payload.get("submissions", [])
    if student_key:
        for item in submissions:
            if item.get("student_key") == student_key:
                return item
    if submissions:
        return submissions[0]
    raise ValueError(f"manifest 中没有 submissions: {path}")


def manifest_from_output(output_dir: Path, student_key: str = "") -> dict[str, Any] | None:
    manifest_path = output_dir / "submission_manifest.json"
    if not manifest_path.exists():
        return None
    return load_manifest(manifest_path, student_key)


def record_root_path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def resolve_previous_output(student_key: str, previous_output: str | None, record_root: str) -> Path | None:
    if previous_output:
        path = Path(previous_output).resolve()
        return path if path.exists() else None
    candidate = record_root_path(record_root) / student_key
    return candidate if candidate.exists() else None


def load_previous_context(student_key: str, previous_output: str | None, record_root: str) -> PreviousContext:
    output_dir = resolve_previous_output(student_key, previous_output, record_root)
    if output_dir is None:
        return PreviousContext(None, [])
    issues = read_csv_if_exists(output_dir / "final_issues.csv") or read_csv_if_exists(output_dir / "issues.csv")
    return PreviousContext(output_dir, issues)


def table_items_by_code(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item.get("item_code", ""): item for item in manifest.get("table1_items", []) if item.get("item_code")}


def item_similarity(left: dict[str, Any], right: dict[str, Any]) -> float:
    if left.get("section") != right.get("section"):
        return 0.0
    left_title = audit.comparable_text(left.get("title", ""))
    right_title = audit.comparable_text(right.get("title", ""))
    if not left_title or not right_title:
        return 0.0
    if left_title == right_title:
        return 1.0
    if left_title in right_title or right_title in left_title:
        return 0.92
    return SequenceMatcher(None, left_title, right_title).ratio()


def pair_renumbered_items(old_items: dict[str, dict[str, Any]], new_items: dict[str, dict[str, Any]], removed_codes: set[str], added_codes: set[str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    used_new: set[str] = set()
    for old_code in sorted(removed_codes):
        best_code = ""
        best_score = 0.0
        for new_code in sorted(added_codes - used_new):
            score = item_similarity(old_items[old_code], new_items[new_code])
            if score > best_score:
                best_score = score
                best_code = new_code
        if best_code and best_score >= 0.85:
            pairs.append((old_code, best_code))
            used_new.add(best_code)
    return pairs


def compare_item_fields(old_item: dict[str, Any], new_item: dict[str, Any], changes: list[dict[str, Any]], student_key: str, item_code: str, change_type: str = "modified") -> None:
    section = new_item.get("section") or old_item.get("section", "")
    for field in ["title", "score", "proof_status"]:
        if normalize_value(old_item.get(field)) != normalize_value(new_item.get(field)):
            add_change(
                changes,
                change_type=change_type,
                category="table1_item",
                student_key=student_key,
                item_code=item_code,
                section=section,
                field=field,
                old_value=old_item.get(field, ""),
                new_value=new_item.get(field, ""),
                message=f"{item_code} {field} 发生变化。",
            )
    old_fields = old_item.get("fields", {}) or {}
    new_fields = new_item.get("fields", {}) or {}
    for field in sorted(set(old_fields) | set(new_fields)):
        if normalize_value(old_fields.get(field)) != normalize_value(new_fields.get(field)):
            add_change(
                changes,
                change_type=change_type,
                category="table1_item",
                student_key=student_key,
                item_code=item_code,
                section=section,
                field=field,
                old_value=old_fields.get(field, ""),
                new_value=new_fields.get(field, ""),
                message=f"{item_code} 字段“{field}”发生变化。",
            )


def compare_profile(old: dict[str, Any] | None, new: dict[str, Any], changes: list[dict[str, Any]]) -> None:
    if not old:
        return
    student_key = new.get("student_key", "") or old.get("student_key", "")
    old_profile = old.get("profile", {}) or {}
    new_profile = new.get("profile", {}) or {}
    for field in sorted(set(old_profile) | set(new_profile)):
        if normalize_value(old_profile.get(field)) != normalize_value(new_profile.get(field)):
            add_change(changes, change_type="modified", category="profile", student_key=student_key, field=field, old_value=old_profile.get(field, ""), new_value=new_profile.get(field, ""), message=f"基础信息“{field}”发生变化。")


def compare_table1(old: dict[str, Any] | None, new: dict[str, Any], changes: list[dict[str, Any]]) -> None:
    student_key = new.get("student_key", "")
    new_items = table_items_by_code(new)
    if not old:
        for code, item in sorted(new_items.items()):
            add_change(changes, change_type="added", category="table1_item", student_key=student_key, item_code=code, section=item.get("section", ""), new_value=item.get("title", ""), message=f"新增表1项目 {code}：{item.get('title', '')}")
        return

    old_items = table_items_by_code(old)
    common_codes = set(old_items) & set(new_items)
    removed_codes = set(old_items) - set(new_items)
    added_codes = set(new_items) - set(old_items)
    renumbered_pairs = pair_renumbered_items(old_items, new_items, removed_codes, added_codes)
    for old_code, new_code in renumbered_pairs:
        removed_codes.discard(old_code)
        added_codes.discard(new_code)
        add_change(changes, change_type="renumbered", category="table1_item", student_key=student_key, item_code=new_code, section=new_items[new_code].get("section", ""), old_value=old_code, new_value=new_code, message=f"项目疑似从 {old_code} 改为 {new_code}。")
        compare_item_fields(old_items[old_code], new_items[new_code], changes, student_key, new_code, change_type="modified")

    for code in sorted(common_codes):
        compare_item_fields(old_items[code], new_items[code], changes, student_key, code)
    for code in sorted(removed_codes):
        item = old_items[code]
        add_change(changes, change_type="removed", category="table1_item", student_key=student_key, item_code=code, section=item.get("section", ""), old_value=item.get("title", ""), message=f"删除表1项目 {code}：{item.get('title', '')}")
    for code in sorted(added_codes):
        item = new_items[code]
        add_change(changes, change_type="added", category="table1_item", student_key=student_key, item_code=code, section=item.get("section", ""), new_value=item.get("title", ""), message=f"新增表1项目 {code}：{item.get('title', '')}")


def first_table2_record(manifest: dict[str, Any]) -> dict[str, Any] | None:
    records = manifest.get("table2_records", []) or []
    student_key = manifest.get("student_key", "")
    for record in records:
        if record.get("student_key") == student_key:
            return record
    return records[0] if records else None


def compare_table2(old: dict[str, Any] | None, new: dict[str, Any], changes: list[dict[str, Any]]) -> None:
    if not old:
        return
    old_record = first_table2_record(old)
    new_record = first_table2_record(new)
    if not old_record and not new_record:
        return
    student_key = new.get("student_key", "")
    if old_record and not new_record:
        add_change(changes, change_type="removed", category="table2", student_key=student_key, message="本次未找到表2记录。")
        return
    if new_record and not old_record:
        add_change(changes, change_type="added", category="table2", student_key=student_key, message="本次新增表2记录。")
        return
    assert old_record is not None and new_record is not None
    for group in ["profile", "totals", "details"]:
        old_group = old_record.get(group, {}) or {}
        new_group = new_record.get(group, {}) or {}
        for field in sorted(set(old_group) | set(new_group)):
            if normalize_value(old_group.get(field)) != normalize_value(new_group.get(field)):
                add_change(changes, change_type="modified", category="table2", student_key=student_key, field=f"{group}.{field}", old_value=old_group.get(field, ""), new_value=new_group.get(field, ""), message=f"表2 {group}.{field} 发生变化。")


def proof_key_by_path(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item.get("relative_path", ""): item for item in manifest.get("proof_files", []) if item.get("relative_path")}


def compare_proofs(old: dict[str, Any] | None, new: dict[str, Any], changes: list[dict[str, Any]]) -> None:
    student_key = new.get("student_key", "")
    new_proofs = proof_key_by_path(new)
    if not old:
        for rel_path, proof in sorted(new_proofs.items()):
            add_change(changes, change_type="added", category="proof", student_key=student_key, item_code=";".join(proof.get("codes", [])), section=proof_section(proof), new_file=proof.get("file_path", ""), new_value=proof.get("sha256", ""), message=f"新增证明材料：{rel_path}")
        return

    old_proofs = proof_key_by_path(old)
    for rel_path in sorted(set(old_proofs) & set(new_proofs)):
        old_proof = old_proofs[rel_path]
        new_proof = new_proofs[rel_path]
        if old_proof.get("sha256") != new_proof.get("sha256") or old_proof.get("size") != new_proof.get("size"):
            add_change(changes, change_type="modified", category="proof", student_key=student_key, item_code=";".join(new_proof.get("codes", [])), section=proof_section(new_proof), field="file_content", old_value=old_proof.get("sha256", ""), new_value=new_proof.get("sha256", ""), old_file=old_proof.get("file_path", ""), new_file=new_proof.get("file_path", ""), message=f"证明材料内容变化：{rel_path}")
    for rel_path in sorted(set(old_proofs) - set(new_proofs)):
        proof = old_proofs[rel_path]
        add_change(changes, change_type="removed", category="proof", student_key=student_key, item_code=";".join(proof.get("codes", [])), section=proof_section(proof), old_file=proof.get("file_path", ""), old_value=proof.get("sha256", ""), message=f"删除证明材料：{rel_path}")
    for rel_path in sorted(set(new_proofs) - set(old_proofs)):
        proof = new_proofs[rel_path]
        add_change(changes, change_type="added", category="proof", student_key=student_key, item_code=";".join(proof.get("codes", [])), section=proof_section(proof), new_file=proof.get("file_path", ""), new_value=proof.get("sha256", ""), message=f"新增证明材料：{rel_path}")


def proof_section(proof: dict[str, Any]) -> str:
    codes = proof.get("codes", []) or []
    if not codes:
        return ""
    return str(codes[0]).split("-", maxsplit=1)[0]


def compare_manifests(old: dict[str, Any] | None, new: dict[str, Any]) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    compare_profile(old, new, changes)
    compare_table1(old, new, changes)
    compare_table2(old, new, changes)
    compare_proofs(old, new, changes)
    return changes


def change_matches_issue(change: dict[str, Any], issue: dict[str, str]) -> bool:
    issue_item = (issue.get("item_code") or "").strip()
    issue_section = (issue.get("section") or "").strip()
    change_item = (change.get("item_code") or "").strip()
    change_section = (change.get("section") or "").strip()
    if issue_item and (issue_item == change_item or issue_item in change_item.split(";")):
        return True
    if issue_section and issue_section == change_section:
        return True
    return False


def new_item_exists(manifest: dict[str, Any], item_code: str) -> bool:
    return item_code in table_items_by_code(manifest)


def build_incremental_targets(new_manifest: dict[str, Any], old_manifest: dict[str, Any] | None, changes: list[dict[str, Any]], previous: PreviousContext) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    student_key = new_manifest.get("student_key", "")
    for change in changes:
        category = change.get("category")
        change_type = change.get("change_type")
        if category == "table1_item" and change_type in {"added", "modified", "renumbered"}:
            add_target(targets, target_type="新增项目" if change_type == "added" else "变更项目", student_key=student_key, item_code=change.get("item_code", ""), section=change.get("section", ""), reason=change.get("message", ""), source="diff", suggested_review="复核表1该项目填写、规则归属和对应证明材料。", message=change.get("message", ""))
        if category == "proof" and change_type in {"added", "modified"}:
            add_target(targets, target_type="新增/替换证明材料", student_key=student_key, item_code=change.get("item_code", ""), section=change.get("section", ""), reason=change.get("message", ""), source="diff", evidence_file=change.get("new_file", ""), suggested_review="复核新增或替换后的证明材料；图片/PDF 不做 OCR，必要时进入视觉审核。", message=change.get("message", ""))

    for issue in previous.issues:
        issue_item = (issue.get("item_code") or "").strip()
        matched_changes = [change for change in changes if change_matches_issue(change, issue)]
        if issue_item and "-" in issue_item and old_manifest and not new_item_exists(new_manifest, issue_item):
            reason = "疑似已删除原问题项"
        elif matched_changes:
            reason = "需要复查是否已修正"
        else:
            reason = "上次问题疑似未修改"
        add_target(
            targets,
            target_type="历史问题复查",
            student_key=student_key,
            item_code=issue_item,
            section=issue.get("section", ""),
            reason=reason,
            source="previous_issue",
            evidence_file=issue.get("evidence_file", ""),
            suggested_review="对照上次问题、差异清单和本次材料，确认是否已经改正。",
            previous_issue_type=issue.get("issue_type", ""),
            previous_severity=issue.get("severity", ""),
            message=issue.get("message", ""),
        )

    return dedupe_targets(targets)


def dedupe_targets(targets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, ...]] = set()
    result: list[dict[str, Any]] = []
    for target in targets:
        if target.get("source") == "diff":
            key = (target.get("target_type", ""), target.get("item_code", ""), target.get("section", ""), target.get("source", ""), target.get("evidence_file", ""))
        else:
            key = (target.get("target_type", ""), target.get("item_code", ""), target.get("section", ""), target.get("source", ""), target.get("previous_issue_type", ""), target.get("message", ""))
        if key in seen:
            continue
        seen.add(key)
        result.append(target)
    return result


def write_report(path: Path, old_manifest: dict[str, Any] | None, new_manifest: dict[str, Any], changes: list[dict[str, Any]], targets: list[dict[str, Any]], previous: PreviousContext) -> None:
    counts: dict[str, int] = {}
    for change in changes:
        key = f"{change.get('category')}:{change.get('change_type')}"
        counts[key] = counts.get(key, 0) + 1
    lines = [
        "# 综测材料版本差异报告",
        "",
        f"- 学生：{new_manifest.get('student_key', '')}",
        f"- 旧材料/记录：{old_manifest.get('source_folder', '') if old_manifest else (previous.output_dir or '未找到')}",
        f"- 新材料：{new_manifest.get('source_folder', '')}",
        f"- 差异条目数：{len(changes)}",
        f"- 增量审核目标数：{len(targets)}",
        f"- 历史问题数：{len(previous.issues)}",
        "",
        "## 差异概览",
        "",
    ]
    if counts:
        for key, count in sorted(counts.items()):
            lines.append(f"- {key}：{count}")
    else:
        lines.append("- 未发现结构化差异。")

    lines.extend(["", "## 需要重点审核", ""])
    if not targets:
        lines.append("暂无增量审核目标。")
    for index, target in enumerate(targets, start=1):
        lines.append(f"{index}. {target.get('target_type', '')} {target.get('item_code') or target.get('section') or '-'}：{target.get('reason', '')}")
        if target.get("message"):
            lines.append(f"   - 说明：{target.get('message')}")
        if target.get("evidence_file"):
            lines.append(f"   - 证据：{target.get('evidence_file')}")
        if target.get("suggested_review"):
            lines.append(f"   - 建议：{target.get('suggested_review')}")

    lines.extend(["", "## 差异明细", ""])
    if not changes:
        lines.append("未发现结构化差异。")
    for index, change in enumerate(changes, start=1):
        lines.append(f"{index}. [{change.get('category', '')}/{change.get('change_type', '')}] {change.get('item_code') or change.get('section') or '-'}：{change.get('message', '')}")
        if change.get("field"):
            lines.append(f"   - 字段：{change.get('field')}")
        if change.get("old_value") or change.get("new_value"):
            lines.append(f"   - 旧值：{change.get('old_value', '')}")
            lines.append(f"   - 新值：{change.get('new_value', '')}")
        if change.get("old_file") or change.get("new_file"):
            lines.append(f"   - 旧文件：{change.get('old_file', '')}")
            lines.append(f"   - 新文件：{change.get('new_file', '')}")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_outputs(output_dir: Path, old_manifest: dict[str, Any] | None, new_manifest: dict[str, Any], changes: list[dict[str, Any]], targets: list[dict[str, Any]], previous: PreviousContext) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / "changed_items.csv", changes, CHANGED_FIELDS)
    write_csv(output_dir / "incremental_review_targets.csv", targets, TARGET_FIELDS)
    payload = {
        "schema_version": 1,
        "student_key": new_manifest.get("student_key", ""),
        "old_manifest_found": old_manifest is not None,
        "previous_output": str(previous.output_dir) if previous.output_dir else "",
        "changes": changes,
        "incremental_review_targets": targets,
    }
    (output_dir / "submission_diff.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(output_dir / "submission_diff.md", old_manifest, new_manifest, changes, targets, previous)


def resolve_old_manifest(args: argparse.Namespace, new_manifest: dict[str, Any], previous: PreviousContext) -> dict[str, Any] | None:
    if args.old:
        return build_manifest_from_folder(Path(args.old).resolve())
    if previous.output_dir:
        return manifest_from_output(previous.output_dir, new_manifest.get("student_key", ""))
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="对比同一学生两次综测材料，生成增量审核目标。")
    parser.add_argument("--new", required=True, help="本次材料文件夹。")
    parser.add_argument("--output", required=True, help="差异输出目录。")
    parser.add_argument("--old", default=None, help="可选：上次材料文件夹。")
    parser.add_argument("--previous-output", default=None, help="可选：上次审核输出目录。")
    parser.add_argument("--record-root", default="audit-output", help="历史审核记录根目录，默认项目根 audit-output。")
    args = parser.parse_args()

    new_manifest = build_manifest_from_folder(Path(args.new).resolve())
    student_key = new_manifest.get("student_key", "")
    previous = load_previous_context(student_key, args.previous_output, args.record_root)
    old_manifest = resolve_old_manifest(args, new_manifest, previous)
    changes = compare_manifests(old_manifest, new_manifest)
    targets = build_incremental_targets(new_manifest, old_manifest, changes, previous)
    write_outputs(Path(args.output).resolve(), old_manifest, new_manifest, changes, targets, previous)

    print(f"学生: {student_key}")
    print(f"差异条目数: {len(changes)}")
    print(f"增量审核目标数: {len(targets)}")
    print(f"报告: {Path(args.output).resolve() / 'submission_diff.md'}")


if __name__ == "__main__":
    main()
