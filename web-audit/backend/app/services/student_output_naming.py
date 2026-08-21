from __future__ import annotations

import re
from dataclasses import dataclass

from zongce_fill_table2.models import StudentFillRecord


INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
TABLE1_SUFFIX = "表1：北京理工大学睿信书院综合测评表"
TABLE2_SUFFIX = "表2：北京理工大学睿信书院个人及班级综测成绩汇总版"


@dataclass(frozen=True)
class StudentOutputNames:
    table1: str
    table2: str
    archive: str


def _safe_part(value: str, fallback: str = "") -> str:
    text = " ".join(str(value or "").split())
    text = INVALID_FILENAME_CHARS.sub("", text).strip(" .")
    return text[:80] or fallback


def _safe_grade(value: str) -> str:
    text = _safe_part(value)
    match = re.search(r"(20\d{2})\s*级", text)
    return f"{match.group(1)}级" if match else text


def student_output_names(record: StudentFillRecord) -> StudentOutputNames:
    name = _safe_part(record.name, "学生")
    student_id = _safe_part(record.student_id)
    grade = _safe_grade(record.grade)
    student_prefix = f"{name}+{student_id}" if student_id else name
    workbook_prefix = f"{name}{grade}"
    return StudentOutputNames(
        table1=f"{workbook_prefix}{TABLE1_SUFFIX}.xlsx",
        table2=f"{workbook_prefix}{TABLE2_SUFFIX}.xlsx",
        archive=f"{student_prefix}.zip",
    )
