from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    table2_template_path: str | None
    max_upload_bytes: int
    max_table2_files: int

    @classmethod
    def from_environment(cls) -> "Settings":
        template = os.getenv("TABLE2_TEMPLATE_PATH", "").strip() or None
        return cls(
            table2_template_path=template,
            max_upload_bytes=int(os.getenv("MAX_UPLOAD_BYTES", str(30 * 1024 * 1024))),
            max_table2_files=int(os.getenv("MAX_TABLE2_FILES", "100")),
        )

    def as_flask_config(self) -> dict[str, object]:
        return {
            "TABLE2_TEMPLATE_PATH": self.table2_template_path,
            "MAX_UPLOAD_BYTES": self.max_upload_bytes,
            "MAX_TABLE2_FILES": self.max_table2_files,
            "MAX_CONTENT_LENGTH": self.max_upload_bytes,
        }
