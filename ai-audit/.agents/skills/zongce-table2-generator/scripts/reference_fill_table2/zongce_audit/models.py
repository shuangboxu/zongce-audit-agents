from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Issue:
    level: str
    code: str
    message: str
    student_key: str = ""
    source: str = ""
    field: str = ""
    table1_value: str = ""
    table2_value: str = ""
    row_hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StudentRecord:
    source: str
    row_hint: str
    term: str = ""
    name: str = ""
    student_id: str = ""
    grade: str = ""
    class_name: str = ""
    advisor: str = ""
    major: str = ""
    scores: dict[str, float | None] = field(default_factory=dict)
    detail_items: dict[str, list[str]] = field(default_factory=dict)
    raw_detail_text: dict[str, str] = field(default_factory=dict)

    def identity_key(self) -> str:
        sid = self.student_id.strip()
        if sid:
            return sid
        fallback = f"{self.name.strip()}|{self.class_name.strip()}".strip("|")
        return fallback

    def get_field(self, field: str) -> str:
        return getattr(self, field, "")
