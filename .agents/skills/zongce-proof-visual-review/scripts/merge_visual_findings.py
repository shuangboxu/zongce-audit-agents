#!/usr/bin/env python
"""合并 AI 视觉审核结论，生成终版综测审核报告。"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import Any


ISSUE_FIELDS = [
    "student_key",
    "item_code",
    "section",
    "severity",
    "issue_type",
    "message",
    "evidence_file",
    "table_cell",
    "suggestion",
    "review_source",
    "needs_visual_review",
    "visual_question",
]

FINDING_FIELDS = [
    "task_id",
    "student_key",
    "item_code",
    "section",
    "evidence_file",
    "visual_result",
    "severity",
    "conclusion",
    "confidence",
    "suggestion",
]

RESULT_SEVERITY = {
    "通过": "",
    "无问题": "",
    "明显问题": "明显错误",
    "明显错误": "明显错误",
    "可能问题": "可能错误",
    "可能错误": "可能错误",
    "较小风险": "较小风险",
    "无法判断": "较小风险",
}


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        raise FileNotFoundError(f"未找到文件: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as fp:
        return [dict(row) for row in csv.DictReader(fp)]


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def normalize_path(value: str) -> str:
    if not value:
        return ""
    path = Path(value)
    try:
        return str(path.resolve()).lower()
    except Exception:  # noqa: BLE001
        return str(path).replace("/", "\\").lower()


def issue_key(row: dict[str, str]) -> tuple[str, str, str]:
    return (row.get("student_key", ""), row.get("item_code", ""), normalize_path(row.get("evidence_file", "")))


def finding_key(row: dict[str, str]) -> tuple[str, str, str]:
    return (row.get("student_key", ""), row.get("item_code", ""), normalize_path(row.get("evidence_file", "")))


def is_visual_issue(row: dict[str, str]) -> bool:
    return row.get("review_source") == "ai_visual" or row.get("needs_visual_review", "").lower() in {"true", "1", "yes", "是"}


def normalize_result(value: str) -> str:
    return value.strip()


def severity_for_finding(finding: dict[str, str]) -> str:
    explicit = finding.get("severity", "").strip()
    if explicit:
        return explicit
    return RESULT_SEVERITY.get(normalize_result(finding.get("visual_result", "")), "较小风险")


def build_finding_maps(findings: list[dict[str, str]]) -> tuple[dict[tuple[str, str, str], dict[str, str]], dict[tuple[str, str], list[dict[str, str]]]]:
    by_full_key: dict[tuple[str, str, str], dict[str, str]] = {}
    by_item_key: dict[tuple[str, str], list[dict[str, str]]] = {}
    for finding in findings:
        # 模板行只有任务信息、没有视觉结论时，视为尚未审核。
        if not any(finding.get(field, "").strip() for field in ["visual_result", "severity", "conclusion", "confidence", "suggestion"]):
            continue
        by_full_key[finding_key(finding)] = finding
        by_item_key.setdefault((finding.get("student_key", ""), finding.get("item_code", "")), []).append(finding)
    return by_full_key, by_item_key


def find_matching_finding(issue: dict[str, str], by_full_key: dict[tuple[str, str, str], dict[str, str]], by_item_key: dict[tuple[str, str], list[dict[str, str]]]) -> dict[str, str] | None:
    direct = by_full_key.get(issue_key(issue))
    if direct:
        return direct
    candidates = by_item_key.get((issue.get("student_key", ""), issue.get("item_code", "")), [])
    return candidates[0] if len(candidates) == 1 else None


def final_issue_from_visual(issue: dict[str, str], finding: dict[str, str]) -> dict[str, str] | None:
    result = normalize_result(finding.get("visual_result", ""))
    if result in {"通过", "无问题"}:
        return None

    row = dict(issue)
    row["severity"] = severity_for_finding(finding)
    row["issue_type"] = "视觉审核确认问题" if row["severity"] != "较小风险" else "视觉审核仍需复核"
    row["message"] = finding.get("conclusion", "").strip() or issue.get("message", "")
    row["suggestion"] = finding.get("suggestion", "").strip() or issue.get("suggestion", "")
    row["review_source"] = "ai_visual"
    row["needs_visual_review"] = False
    row["visual_question"] = ""
    return row


def merge_issues(issues: list[dict[str, str]], findings: list[dict[str, str]]) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    by_full_key, by_item_key = build_finding_maps(findings)
    final_rows: list[dict[str, str]] = []
    passed_visual: list[dict[str, str]] = []
    unmatched_findings: list[dict[str, str]] = []
    matched_finding_ids: set[int] = set()

    for issue in issues:
        if not is_visual_issue(issue):
            final_rows.append(issue)
            continue

        finding = find_matching_finding(issue, by_full_key, by_item_key)
        if finding is None:
            pending = dict(issue)
            pending["severity"] = "较小风险"
            pending["issue_type"] = "视觉审核未完成"
            pending["message"] = "该证明材料尚未填写 AI 视觉审核结论。"
            final_rows.append(pending)
            continue

        matched_finding_ids.add(id(finding))
        result = normalize_result(finding.get("visual_result", ""))
        if result in {"通过", "无问题"}:
            passed_visual.append(finding)
            continue
        final_issue = final_issue_from_visual(issue, finding)
        if final_issue is not None:
            final_rows.append(final_issue)

    for finding in findings:
        if id(finding) in matched_finding_ids:
            continue
        if not normalize_result(finding.get("visual_result", "")):
            continue
        if normalize_result(finding.get("visual_result", "")) in {"通过", "无问题"}:
            passed_visual.append(finding)
            continue
        unmatched_findings.append(finding)
        final_rows.append(
            {
                "student_key": finding.get("student_key", ""),
                "item_code": finding.get("item_code", ""),
                "section": finding.get("section", ""),
                "severity": severity_for_finding(finding),
                "issue_type": "视觉审核新增问题",
                "message": finding.get("conclusion", ""),
                "evidence_file": finding.get("evidence_file", ""),
                "table_cell": "",
                "suggestion": finding.get("suggestion", ""),
                "review_source": "ai_visual",
                "needs_visual_review": False,
                "visual_question": "",
            }
        )

    return final_rows, passed_visual, unmatched_findings


def severity_rank(row: dict[str, str]) -> tuple[int, str, str, str]:
    order = {"明显错误": 0, "可能错误": 1, "较小风险": 2}
    return (order.get(row.get("severity", ""), 9), row.get("student_key", ""), row.get("section", ""), row.get("item_code", ""))


def normalize_text(value: str) -> str:
    return " ".join((value or "").split())


def final_row_key(row: dict[str, str]) -> tuple[str, str, str, str, str]:
    # 同一视觉结论可能同时覆盖“脚本判断项”和“通用视觉待审项”，终版只保留一条反馈。
    return (
        row.get("student_key", ""),
        row.get("item_code", ""),
        normalize_path(row.get("evidence_file", "")),
        row.get("severity", ""),
        normalize_text(row.get("message", "")),
    )


def merge_duplicate_row(base: dict[str, str], candidate: dict[str, str]) -> dict[str, str]:
    merged = dict(base)
    # 保留表格定位、建议等更完整的信息，避免去重后丢失可操作证据。
    for field in ISSUE_FIELDS:
        if not merged.get(field) and candidate.get(field):
            merged[field] = candidate[field]
    return merged


def deduplicate_final_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    deduped: list[dict[str, str]] = []
    seen: dict[tuple[str, str, str, str, str], int] = {}
    for row in rows:
        key = final_row_key(row)
        if key not in seen:
            seen[key] = len(deduped)
            deduped.append(row)
            continue
        index = seen[key]
        deduped[index] = merge_duplicate_row(deduped[index], row)
    return deduped


def deduplicate_findings(findings: list[dict[str, str]]) -> list[dict[str, str]]:
    deduped: list[dict[str, str]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for finding in findings:
        key = (
            finding.get("student_key", ""),
            finding.get("item_code", ""),
            normalize_path(finding.get("evidence_file", "")),
            normalize_text(finding.get("conclusion", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(finding)
    return deduped


def write_final_report(path: Path, final_rows: list[dict[str, str]], passed_visual: list[dict[str, str]], unmatched_findings: list[dict[str, str]]) -> None:
    final_rows = deduplicate_final_rows(final_rows)
    passed_visual = deduplicate_findings(passed_visual)
    unmatched_findings = deduplicate_findings(unmatched_findings)

    counts: dict[str, int] = {}
    for row in final_rows:
        counts[row.get("severity", "")] = counts.get(row.get("severity", ""), 0) + 1

    lines = [
        "# 综测材料终版审核报告",
        "",
        f"- 终版问题数：{len(final_rows)}",
        f"- 明显错误：{counts.get('明显错误', 0)}",
        f"- 可能错误：{counts.get('可能错误', 0)}",
        f"- 较小风险：{counts.get('较小风险', 0)}",
        f"- 视觉审核通过项：{len(passed_visual)}",
        f"- 未匹配视觉结论：{len(unmatched_findings)}",
        "",
        "## 问题明细",
        "",
    ]
    if not final_rows:
        lines.append("未发现需要反馈的问题。")
    for index, row in enumerate(sorted(final_rows, key=severity_rank), start=1):
        lines.append(f"{index}. [{row.get('severity', '')}] {row.get('student_key', '')} {row.get('item_code') or row.get('section') or '-'}：{row.get('message', '')}")
        if row.get("evidence_file"):
            lines.append(f"   - 证据：{row.get('evidence_file')}")
        if row.get("table_cell"):
            lines.append(f"   - 表格位置：{row.get('table_cell')}")
        if row.get("suggestion"):
            lines.append(f"   - 建议：{row.get('suggestion')}")

    if passed_visual:
        lines.extend(["", "## 视觉审核通过项", ""])
        for finding in passed_visual:
            conclusion = finding.get("conclusion", "").strip() or "视觉审核未发现问题。"
            lines.append(f"- {finding.get('student_key', '')} {finding.get('item_code', '')}：{conclusion}")

    path.write_text("\n".join(lines), encoding="utf-8")


def merge_outputs(audit_output: Path, findings_path: Path | None = None) -> None:
    audit_output = audit_output.resolve()
    issues = read_csv(audit_output / "issues.csv")
    findings_file = findings_path or audit_output / "visual_findings.csv"
    findings = read_csv(findings_file)
    final_rows, passed_visual, unmatched_findings = merge_issues(issues, findings)
    final_rows = deduplicate_final_rows(final_rows)
    write_csv(audit_output / "final_issues.csv", final_rows, ISSUE_FIELDS)
    write_final_report(audit_output / "final_report.md", final_rows, passed_visual, unmatched_findings)


def main() -> None:
    parser = argparse.ArgumentParser(description="合并视觉审核结论，生成 final_report.md 和 final_issues.csv。")
    parser.add_argument("--audit-output", required=True, help="审核输出目录，需包含 issues.csv。")
    parser.add_argument("--visual-findings", default=None, help="视觉审核结论 CSV，默认读取 <审核输出目录>/visual_findings.csv。")
    args = parser.parse_args()

    merge_outputs(Path(args.audit_output), Path(args.visual_findings) if args.visual_findings else None)
    audit_output = Path(args.audit_output).resolve()
    print(f"终版报告: {audit_output / 'final_report.md'}")
    print(f"终版CSV: {audit_output / 'final_issues.csv'}")


if __name__ == "__main__":
    main()
