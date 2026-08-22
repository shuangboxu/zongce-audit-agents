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
    tesseract_path: str | None
    b_event_catalog_path: str | None
    b_event_aliases_path: str | None
    assistant_template_dir: str
    ocr_job_dir: str
    ocr_job_ttl_seconds: int
    pdf_ocr_enabled: bool
    pdf_ocr_max_file_bytes: int
    pdf_ocr_max_pages_per_job: int
    pdf_ocr_dpi: int
    pdf_ocr_max_pixels_per_page: int
    ocr_page_timeout_seconds: int
    heavy_job_concurrency: str
    heavy_job_queue_limit: str
    heavy_job_cpu_reserve_ratio: float
    heavy_job_memory_reserve_bytes: int
    heavy_job_memory_estimate_bytes: int
    heavy_job_load_start_ratio: float
    heavy_worker_poll_seconds: float

    @classmethod
    def from_environment(cls) -> "Settings":
        template = os.getenv("TABLE2_TEMPLATE_PATH", "").strip() or None
        app_root = Path(__file__).resolve().parents[1]
        project_root = Path(__file__).resolve().parents[3]
        repository_root = project_root.parent
        bundled_catalog = repository_root / "ai-audit" / "睿信书院B类综测赛事名单" / "睿信书院B类综测赛事名单.json"
        bundled_aliases = project_root / "configs" / "b_event_aliases.json"
        bundled_assistant_templates = app_root / "resources" / "templates" / "2025-v1"
        catalog_override = os.getenv("B_EVENT_CATALOG_PATH")
        aliases_override = os.getenv("B_EVENT_ALIASES_PATH")
        max_upload_bytes = int(os.getenv("MAX_UPLOAD_BYTES", str(30 * 1024 * 1024)))
        pdf_ocr_max_file_bytes = int(os.getenv("PDF_OCR_MAX_FILE_BYTES", str(15 * 1024 * 1024)))
        return cls(
            table2_template_path=template,
            max_upload_bytes=max_upload_bytes,
            max_table2_files=int(os.getenv("MAX_TABLE2_FILES", "100")),
            repair_job_dir=os.getenv("REPAIR_JOB_DIR", str(project_root / "runtime" / "repair-jobs")),
            repair_session_ttl_seconds=int(os.getenv("REPAIR_SESSION_TTL_SECONDS", "3600")),
            libreoffice_path=os.getenv("LIBREOFFICE_PATH", "").strip() or None,
            tesseract_path=os.getenv("TESSERACT_PATH", "").strip() or None,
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
            assistant_template_dir=os.getenv("ASSISTANT_TEMPLATE_DIR", str(bundled_assistant_templates)),
            ocr_job_dir=os.getenv("OCR_JOB_DIR", str(project_root / "runtime" / "ocr-jobs")),
            ocr_job_ttl_seconds=max(60, int(os.getenv("OCR_JOB_TTL_SECONDS", "600"))),
            pdf_ocr_enabled=os.getenv("PDF_OCR_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"},
            pdf_ocr_max_file_bytes=min(max_upload_bytes, pdf_ocr_max_file_bytes),
            pdf_ocr_max_pages_per_job=max(1, int(os.getenv("PDF_OCR_MAX_PAGES_PER_JOB", "3"))),
            pdf_ocr_dpi=max(96, int(os.getenv("PDF_OCR_DPI", "180"))),
            pdf_ocr_max_pixels_per_page=max(1_000_000, int(os.getenv("PDF_OCR_MAX_PIXELS_PER_PAGE", "5000000"))),
            ocr_page_timeout_seconds=max(5, int(os.getenv("OCR_PAGE_TIMEOUT_SECONDS", "45"))),
            heavy_job_concurrency=os.getenv("HEAVY_JOB_CONCURRENCY", "auto").strip().lower() or "auto",
            heavy_job_queue_limit=os.getenv("HEAVY_JOB_QUEUE_LIMIT", "auto").strip().lower() or "auto",
            heavy_job_cpu_reserve_ratio=min(0.9, max(0.0, float(os.getenv("HEAVY_JOB_CPU_RESERVE_RATIO", "0.30")))),
            heavy_job_memory_reserve_bytes=max(0, int(os.getenv("HEAVY_JOB_MEMORY_RESERVE_MB", "1024"))) * 1024 * 1024,
            heavy_job_memory_estimate_bytes=max(64, int(os.getenv("HEAVY_JOB_MEMORY_ESTIMATE_MB", "512"))) * 1024 * 1024,
            heavy_job_load_start_ratio=max(0.1, float(os.getenv("HEAVY_JOB_LOAD_START_RATIO", "0.85"))),
            heavy_worker_poll_seconds=max(0.1, float(os.getenv("HEAVY_WORKER_POLL_SECONDS", "0.5"))),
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
            "TESSERACT_PATH": self.tesseract_path,
            "REPAIR_RECALCULATE": True,
            "B_EVENT_CATALOG_PATH": self.b_event_catalog_path,
            "B_EVENT_ALIASES_PATH": self.b_event_aliases_path,
            "ASSISTANT_TEMPLATE_DIR": self.assistant_template_dir,
            "OCR_JOB_DIR": self.ocr_job_dir,
            "OCR_JOB_TTL_SECONDS": self.ocr_job_ttl_seconds,
            "PDF_OCR_ENABLED": self.pdf_ocr_enabled,
            "PDF_OCR_MAX_FILE_BYTES": self.pdf_ocr_max_file_bytes,
            "PDF_OCR_MAX_PAGES_PER_JOB": self.pdf_ocr_max_pages_per_job,
            "PDF_OCR_DPI": self.pdf_ocr_dpi,
            "PDF_OCR_MAX_PIXELS_PER_PAGE": self.pdf_ocr_max_pixels_per_page,
            "OCR_PAGE_TIMEOUT_SECONDS": self.ocr_page_timeout_seconds,
            "HEAVY_JOB_CONCURRENCY": self.heavy_job_concurrency,
            "HEAVY_JOB_QUEUE_LIMIT": self.heavy_job_queue_limit,
            "HEAVY_JOB_CPU_RESERVE_RATIO": self.heavy_job_cpu_reserve_ratio,
            "HEAVY_JOB_MEMORY_RESERVE_BYTES": self.heavy_job_memory_reserve_bytes,
            "HEAVY_JOB_MEMORY_ESTIMATE_BYTES": self.heavy_job_memory_estimate_bytes,
            "HEAVY_JOB_LOAD_START_RATIO": self.heavy_job_load_start_ratio,
            "HEAVY_WORKER_POLL_SECONDS": self.heavy_worker_poll_seconds,
        }
