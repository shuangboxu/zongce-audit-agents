from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class StudentFillRecord:
    source: str
    term: str = ""
    name: str = ""
    student_id: str = ""
    grade: str = ""
    class_name: str = ""
    advisor: str = ""
    major: str = ""

    b1_detail: str = ""
    b2_detail: str = ""
    c1_detail: str = ""
    c2_detail: str = ""
    c3_detail: str = ""
    c4_detail: str = ""

    b1_total: float = 0.0
    b2_total: float = 0.0
    b_total: float = 0.0
    c1_total: float = 0.0
    c2_total: float = 0.0
    c3_total: float = 0.0
    c4_total: float = 0.0
    c_total: float = 0.0

    warnings: list[str] = field(default_factory=list)

    def sort_key(self) -> tuple[str, str, str]:
        return (self.class_name, self.student_id, self.name)
