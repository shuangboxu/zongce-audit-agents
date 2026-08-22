from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping

from werkzeug.datastructures import FileStorage

from ..core.errors import ApiError
from .proof_marking_service import _targets, inspect_scanned_pdf, ocr_scanned_pdf
from .resource_capacity import queue_limit, resource_snapshot


ACTIVE_STATUSES = {"queued", "running"}
TERMINAL_STATUSES = {"completed", "failed", "cancelled"}


def _now() -> datetime:
    return datetime.now(UTC)


def _parse_time(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return datetime.fromtimestamp(0, UTC)


def _root(config: Mapping[str, object]) -> Path:
    root = Path(str(config["OCR_JOB_DIR"]))
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        root.chmod(0o700)
    except OSError:
        pass
    return root


def _job_directory(config: Mapping[str, object], job_id: str) -> Path:
    try:
        normalized = uuid.UUID(job_id).hex
    except (ValueError, AttributeError) as exc:
        raise ApiError(404, "OCR_JOB_NOT_FOUND", "PDF OCR任务不存在或已过期。") from exc
    return _root(config) / normalized


def _read_job(directory: Path) -> dict[str, Any]:
    try:
        value = json.loads((directory / "job.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError) as exc:
        raise ApiError(404, "OCR_JOB_NOT_FOUND", "PDF OCR任务不存在或已过期。") from exc
    if not isinstance(value, dict):
        raise ApiError(404, "OCR_JOB_NOT_FOUND", "PDF OCR任务不存在或已过期。")
    return value


def _write_job(directory: Path, job: dict[str, Any]) -> None:
    temporary = directory / f".job-{uuid.uuid4().hex}.tmp"
    temporary.write_text(json.dumps(job, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    try:
        temporary.chmod(0o600)
    except OSError:
        pass
    os.replace(temporary, directory / "job.json")


def cleanup_ocr_jobs(config: Mapping[str, object]) -> int:
    root = _root(config)
    now = _now()
    removed = 0
    stale_seconds = max(3600, int(config.get("OCR_JOB_TTL_SECONDS", 600)) * 6)
    for directory in root.iterdir():
        if not directory.is_dir():
            continue
        try:
            job = _read_job(directory)
            status = str(job.get("status", ""))
            expires = _parse_time(str(job.get("expires_at", "")))
            created = _parse_time(str(job.get("created_at", "")))
            if (status in TERMINAL_STATUSES and expires <= now) or (status in ACTIVE_STATUSES and (now - created).total_seconds() > stale_seconds):
                shutil.rmtree(directory, ignore_errors=True)
                removed += 1
        except ApiError:
            shutil.rmtree(directory, ignore_errors=True)
            removed += 1
    return removed


def _active_jobs(config: Mapping[str, object]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for directory in _root(config).iterdir():
        if not directory.is_dir():
            continue
        try:
            job = _read_job(directory)
            if job.get("status") in ACTIVE_STATUSES:
                result.append(job)
        except ApiError:
            continue
    return result


def _public_job(job: dict[str, Any], config: Mapping[str, object]) -> dict[str, Any]:
    response: dict[str, Any] = {
        "job_id": job["job_id"], "status": job["status"],
        "created_at": job["created_at"], "expires_at": job.get("expires_at"),
        "processed_pages": int(job.get("processed_pages", 0)),
        "total_pages": int(job.get("requested_pages", 0)),
        "retention": "temporary",
    }
    if job["status"] == "queued":
        queued = sorted(
            (item for item in _active_jobs(config) if item.get("status") == "queued"),
            key=lambda item: str(item.get("created_at", "")),
        )
        response["queue_position"] = next((index for index, item in enumerate(queued, 1) if item["job_id"] == job["job_id"]), 1)
    if job["status"] == "completed":
        response["candidates"] = job.get("candidates", [])
    if job["status"] in {"failed", "cancelled"}:
        response["message"] = job.get("message", "任务未完成。")
        response["code"] = job.get("code", "OCR_JOB_FAILED")
    return response


def enqueue_pdf_ocr(
    upload: FileStorage,
    name: str,
    student_id: str,
    start_page: int,
    requested_pages: int,
    config: Mapping[str, object],
) -> dict[str, Any]:
    if not bool(config.get("PDF_OCR_ENABLED", False)):
        raise ApiError(503, "PDF_OCR_UNAVAILABLE", "服务器当前未启用扫描PDF OCR。")
    _targets(name, student_id)
    cleanup_ocr_jobs(config)
    if len(_active_jobs(config)) >= queue_limit(config, resource_snapshot()):
        raise ApiError(429, "OCR_QUEUE_FULL", "PDF OCR队列当前已满，请稍后重试或自行查找。")
    if Path(upload.filename or "").suffix.lower() != ".pdf":
        raise ApiError(415, "UNSUPPORTED_FILE_TYPE", "扫描文档OCR只支持PDF。", {"field": "proof_file"})
    try:
        upload.stream.seek(0, 2)
        size = upload.stream.tell()
        upload.stream.seek(0)
    except OSError as exc:
        raise ApiError(400, "INVALID_REQUEST", "PDF文件无法读取。") from exc
    if not size:
        raise ApiError(400, "INVALID_REQUEST", "PDF文件不能为空。")
    if size > int(config.get("PDF_OCR_MAX_FILE_BYTES", config["MAX_UPLOAD_BYTES"])):
        raise ApiError(413, "UPLOAD_TOO_LARGE", "PDF超过OCR大小限制。")

    job_id = uuid.uuid4().hex
    directory = _root(config) / job_id
    directory.mkdir(mode=0o700)
    source = directory / "source.pdf"
    try:
        upload.save(source)
        try:
            source.chmod(0o600)
        except OSError:
            pass
        total_pages = inspect_scanned_pdf(source)
        max_pages = int(config.get("PDF_OCR_MAX_PAGES_PER_JOB", 3))
        if start_page < 1 or requested_pages < 1 or requested_pages > max_pages:
            raise ApiError(400, "INVALID_REQUEST", f"单次最多OCR {max_pages}页。")
        if start_page + requested_pages - 1 > total_pages:
            raise ApiError(400, "INVALID_REQUEST", "PDF OCR页码范围超出文档页数。")
        created = _now()
        job = {
            "job_id": job_id, "status": "queued", "created_at": created.isoformat(), "expires_at": None,
            "name": name.strip(), "student_id": student_id.strip(),
            "start_page": start_page, "requested_pages": requested_pages, "document_pages": total_pages,
            "processed_pages": 0, "cancel_requested": False,
        }
        _write_job(directory, job)
        return _public_job(job, config)
    except Exception:
        shutil.rmtree(directory, ignore_errors=True)
        raise


def get_pdf_ocr_job(job_id: str, config: Mapping[str, object]) -> dict[str, Any]:
    cleanup_ocr_jobs(config)
    directory = _job_directory(config, job_id)
    if not directory.is_dir():
        raise ApiError(404, "OCR_JOB_NOT_FOUND", "PDF OCR任务不存在或已过期。")
    return _public_job(_read_job(directory), config)


def cancel_pdf_ocr_job(job_id: str, config: Mapping[str, object]) -> dict[str, Any]:
    directory = _job_directory(config, job_id)
    job = _read_job(directory)
    if job["status"] in TERMINAL_STATUSES:
        return _public_job(job, config)
    job["cancel_requested"] = True
    if job["status"] == "queued":
        job["status"] = "cancelled"
        job["code"] = "OCR_JOB_CANCELLED"
        job["message"] = "PDF OCR任务已取消。"
        job.pop("name", None)
        job.pop("student_id", None)
        job["expires_at"] = (_now() + timedelta(seconds=int(config.get("OCR_JOB_TTL_SECONDS", 600)))).isoformat()
        try:
            (directory / "source.pdf").unlink()
        except FileNotFoundError:
            pass
    _write_job(directory, job)
    return _public_job(job, config)


def claim_next_ocr_job(config: Mapping[str, object]) -> str | None:
    queued: list[tuple[str, Path]] = []
    for directory in _root(config).iterdir():
        if not directory.is_dir():
            continue
        try:
            job = _read_job(directory)
            if job.get("status") == "queued":
                queued.append((str(job.get("created_at", "")), directory))
        except ApiError:
            continue
    for _created, directory in sorted(queued):
        lock = directory / "claim.lock"
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(descriptor)
        except FileExistsError:
            continue
        job = _read_job(directory)
        if job.get("status") != "queued":
            lock.unlink(missing_ok=True)
            continue
        job["status"] = "running"
        job["started_at"] = _now().isoformat()
        _write_job(directory, job)
        return str(job["job_id"])
    return None


def process_claimed_ocr_job(job_id: str, config: Mapping[str, object]) -> None:
    directory = _job_directory(config, job_id)
    source = directory / "source.pdf"

    def update_progress(processed: int, total: int) -> None:
        job = _read_job(directory)
        job["processed_pages"] = processed
        job["requested_pages"] = total
        _write_job(directory, job)

    def cancelled() -> bool:
        return bool(_read_job(directory).get("cancel_requested"))

    try:
        job = _read_job(directory)
        candidates = ocr_scanned_pdf(
            source, str(job["name"]), str(job["student_id"]), int(job["start_page"]), int(job["requested_pages"]),
            dict(config), progress=update_progress, cancelled=cancelled,
        )
        job = _read_job(directory)
        if job.get("cancel_requested"):
            job.update(status="cancelled", code="OCR_JOB_CANCELLED", message="PDF OCR任务已取消。")
        else:
            job.update(status="completed", candidates=candidates)
        _write_job(directory, job)
    except ApiError as exc:
        job = _read_job(directory)
        status = "cancelled" if exc.code == "OCR_JOB_CANCELLED" else "failed"
        job.update(status=status, code=exc.code, message=exc.message)
        _write_job(directory, job)
    except Exception:  # noqa: BLE001
        job = _read_job(directory)
        job.update(status="failed", code="OCR_JOB_FAILED", message="PDF OCR处理失败，请稍后重试或自行查找。")
        _write_job(directory, job)
    finally:
        job = _read_job(directory)
        job.pop("name", None)
        job.pop("student_id", None)
        job["expires_at"] = (_now() + timedelta(seconds=int(config.get("OCR_JOB_TTL_SECONDS", 600)))).isoformat()
        _write_job(directory, job)
        try:
            source.unlink()
        except FileNotFoundError:
            pass
        (directory / "claim.lock").unlink(missing_ok=True)


def process_next_ocr_job(config: Mapping[str, object]) -> bool:
    job_id = claim_next_ocr_job(config)
    if not job_id:
        return False
    process_claimed_ocr_job(job_id, config)
    return True


def recover_interrupted_ocr_jobs(config: Mapping[str, object]) -> int:
    recovered = 0
    for directory in _root(config).iterdir():
        if not directory.is_dir():
            continue
        try:
            job = _read_job(directory)
        except ApiError:
            continue
        if job.get("status") == "running":
            job["status"] = "queued"
            job["processed_pages"] = 0
            _write_job(directory, job)
            recovered += 1
        (directory / "claim.lock").unlink(missing_ok=True)
    return recovered
