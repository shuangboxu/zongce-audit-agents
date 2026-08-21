from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    table2_template_path: str | None
    max_upload_bytes: int
    max_table2_files: int
    repair_job_dir: str
    repair_session_ttl_seconds: int
    libreoffice_path: str | None
    b_event_catalog_path: str | None
    b_event_aliases_path: str | None

    @classmethod
    def from_environment(cls) -> "Settings":
        template = os.getenv("TABLE2_TEMPLATE_PATH", "").strip() or None
        project_root = Path(__file__).resolve().parents[3]
        repository_root = project_root.parent
        bundled_catalog = repository_root / "ai-audit" / "睿信书院B类综测赛事名单" / "睿信书院B类综测赛事名单.json"
        bundled_aliases = project_root / "configs" / "b_event_aliases.json"
        catalog_override = os.getenv("B_EVENT_CATALOG_PATH")
        aliases_override = os.getenv("B_EVENT_ALIASES_PATH")
        return cls(
            table2_template_path=template,
            max_upload_bytes=int(os.getenv("MAX_UPLOAD_BYTES", str(30 * 1024 * 1024))),
            max_table2_files=int(os.getenv("MAX_TABLE2_FILES", "100")),
            repair_job_dir=os.getenv("REPAIR_JOB_DIR", str(project_root / "runtime" / "repair-jobs")),
            repair_session_ttl_seconds=int(os.getenv("REPAIR_SESSION_TTL_SECONDS", "3600")),
            libreoffice_path=os.getenv("LIBREOFFICE_PATH", "").strip() or None,
            b_event_catalog_path=(
                catalog_override.strip() if catalog_override is not None and catalog_override.strip()
                else str(bundled_catalog) if bundled_catalog.is_file()
                else None
            ),
            b_event_aliases_path=(
                aliases_override.strip() if aliases_override is not None and aliases_override.strip()
                else str(bundled_aliases) if bundled_aliases.is_file()
                else None
            ),
        )

    def as_flask_config(self) -> dict[str, object]:
        return {
            "TABLE2_TEMPLATE_PATH": self.table2_template_path,
            "MAX_UPLOAD_BYTES": self.max_upload_bytes,
            "MAX_TABLE2_FILES": self.max_table2_files,
            "MAX_CONTENT_LENGTH": self.max_upload_bytes,
            "REPAIR_JOB_DIR": self.repair_job_dir,
            "REPAIR_SESSION_TTL_SECONDS": self.repair_session_ttl_seconds,
            "LIBREOFFICE_PATH": self.libreoffice_path,
            "REPAIR_RECALCULATE": True,
            "B_EVENT_CATALOG_PATH": self.b_event_catalog_path,
            "B_EVENT_ALIASES_PATH": self.b_event_aliases_path,
        }
