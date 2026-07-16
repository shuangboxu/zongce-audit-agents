from __future__ import annotations

from typing import Any

from .models import Issue, StudentRecord
from .normalization import (
    comparable_item_name,
    equivalent_number,
    equivalent_text,
    normalize_student_id,
    normalize_text,
)


def _record_key(record: StudentRecord, config: dict[str, Any]) -> str:
    primary_field = config["matching"]["primary_key"]
    fallback_fields = config["matching"]["fallback_key_fields"]

    primary_value = normalize_text(record.get_field(primary_field))
    if primary_field == "student_id":
        primary_value = normalize_student_id(primary_value)
    if primary_value:
        return f"id:{primary_value}"

    fallback = []
    for field in fallback_fields:
        fallback.append(normalize_text(record.get_field(field)))
    fallback_key = "|".join(fallback).strip("|")
    if fallback_key:
        return f"fallback:{fallback_key}"
    return ""


def _build_record_index(
    records: list[StudentRecord],
    config: dict[str, Any],
    source_name: str,
) -> tuple[dict[str, StudentRecord], list[Issue]]:
    issues: list[Issue] = []
    index: dict[str, StudentRecord] = {}

    for record in records:
        key = _record_key(record, config)
        if not key:
            issues.append(
                Issue(
                    level="error",
                    code=f"{source_name}_missing_key",
                    message=f"{source_name} 记录缺少可匹配主键",
                    source=record.source,
                    row_hint=record.row_hint,
                )
            )
            continue
        if key in index:
            issues.append(
                Issue(
                    level="error",
                    code=f"{source_name}_duplicate_key",
                    message=f"{source_name} 出现重复主键: {key}",
                    source=record.source,
                    row_hint=record.row_hint,
                    student_key=key,
                )
            )
            continue
        index[key] = record
    return index, issues


def _compare_detail_items(
    table1_items: list[str],
    table2_items: list[str],
) -> tuple[list[str], list[str]]:
    normalized_1 = [(item, comparable_item_name(item)) for item in table1_items if comparable_item_name(item)]
    normalized_2 = [(item, comparable_item_name(item)) for item in table2_items if comparable_item_name(item)]
    used_2: set[int] = set()
    matched_1: set[int] = set()

    for idx1, (_, key1) in enumerate(normalized_1):
        best_idx2 = None
        best_score = 0.0
        for idx2, (_, key2) in enumerate(normalized_2):
            if idx2 in used_2:
                continue
            score = _item_similarity_score(key1, key2)
            if score > best_score:
                best_score = score
                best_idx2 = idx2
        if best_idx2 is not None and best_score >= 0.45:
            matched_1.add(idx1)
            used_2.add(best_idx2)

    missing_in_table2 = [normalized_1[idx][0] for idx in range(len(normalized_1)) if idx not in matched_1]
    extra_in_table2 = [normalized_2[idx][0] for idx in range(len(normalized_2)) if idx not in used_2]
    return missing_in_table2, extra_in_table2


def _item_similarity_score(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    if left in right or right in left:
        return 0.9 * min(len(left), len(right)) / max(len(left), len(right))

    left_chars = set(left)
    right_chars = set(right)
    union = left_chars | right_chars
    jaccard = len(left_chars & right_chars) / len(union) if union else 0.0

    lcs = _longest_common_substring(left, right)
    lcs_ratio = lcs / max(1, min(len(left), len(right)))
    return max(jaccard, lcs_ratio)


def _longest_common_substring(left: str, right: str) -> int:
    if not left or not right:
        return 0
    dp = [0] * (len(right) + 1)
    best = 0
    for i in range(1, len(left) + 1):
        prev = 0
        for j in range(1, len(right) + 1):
            current = dp[j]
            if left[i - 1] == right[j - 1]:
                dp[j] = prev + 1
                best = max(best, dp[j])
            else:
                dp[j] = 0
            prev = current
    return best


def run_audit(
    table1_records: list[StudentRecord],
    table2_records: list[StudentRecord],
    config: dict[str, Any],
) -> list[Issue]:
    issues: list[Issue] = []

    table1_index, idx_issues_1 = _build_record_index(table1_records, config, "table1")
    table2_index, idx_issues_2 = _build_record_index(table2_records, config, "table2")
    issues.extend(idx_issues_1)
    issues.extend(idx_issues_2)

    matched_keys = set(table1_index).intersection(table2_index)
    only_table1 = set(table1_index).difference(table2_index)
    only_table2 = set(table2_index).difference(table1_index)

    for key in sorted(only_table1):
        record = table1_index[key]
        issues.append(
            Issue(
                level="error",
                code="student_missing_in_table2",
                message="表1中存在该学生，但表2未找到匹配记录",
                student_key=key,
                source=record.source,
                row_hint=record.row_hint,
            )
        )

    for key in sorted(only_table2):
        record = table2_index[key]
        issues.append(
            Issue(
                level="error",
                code="student_missing_in_table1",
                message="表2中存在该学生，但表1未找到匹配记录",
                student_key=key,
                source=record.source,
                row_hint=record.row_hint,
            )
        )

    profile_fields = config["comparison"]["profile_fields"]
    score_fields = config["comparison"]["score_fields"]
    detail_fields = config["comparison"]["detail_fields"]

    for key in sorted(matched_keys):
        table1_record = table1_index[key]
        table2_record = table2_index[key]

        for field in profile_fields:
            table1_value = table1_record.get_field(field)
            table2_value = table2_record.get_field(field)
            if field == "student_id":
                table1_value = normalize_student_id(table1_value)
                table2_value = normalize_student_id(table2_value)
            if not equivalent_text(table1_value, table2_value):
                issues.append(
                    Issue(
                        level="error",
                        code="profile_mismatch",
                        message=f"基础信息不一致: {field}",
                        student_key=key,
                        field=field,
                        source=table1_record.source,
                        row_hint=table1_record.row_hint,
                        table1_value=str(table1_value),
                        table2_value=str(table2_value),
                    )
                )

        for field in score_fields:
            table1_score = table1_record.scores.get(field)
            table2_score = table2_record.scores.get(field)
            if not equivalent_number(table1_score, table2_score):
                issues.append(
                    Issue(
                        level="error",
                        code="score_mismatch",
                        message=f"分数不一致: {field}",
                        student_key=key,
                        field=field,
                        source=table1_record.source,
                        row_hint=table1_record.row_hint,
                        table1_value=str(table1_score),
                        table2_value=str(table2_score),
                    )
                )

        for field in detail_fields:
            table1_items = table1_record.detail_items.get(field, [])
            table2_items = table2_record.detail_items.get(field, [])
            missing_items, extra_items = _compare_detail_items(table1_items, table2_items)
            if missing_items or extra_items:
                detail_msg = []
                if missing_items:
                    detail_msg.append(f"表2缺少: {', '.join(missing_items)}")
                if extra_items:
                    detail_msg.append(f"表2多填: {', '.join(extra_items)}")
                issues.append(
                    Issue(
                        level="error",
                        code="detail_mismatch",
                        message=f"{field} 明细不一致; {'; '.join(detail_msg)}",
                        student_key=key,
                        field=field,
                        source=table1_record.source,
                        row_hint=table1_record.row_hint,
                        table1_value=" | ".join(table1_items),
                        table2_value=" | ".join(table2_items),
                    )
                )
            elif len(table1_items) != len(table2_items):
                issues.append(
                    Issue(
                        level="warning",
                        code="detail_count_mismatch",
                        message=f"{field} 明细条数不一致",
                        student_key=key,
                        field=field,
                        source=table1_record.source,
                        row_hint=table1_record.row_hint,
                        table1_value=str(len(table1_items)),
                        table2_value=str(len(table2_items)),
                    )
                )

    return issues
