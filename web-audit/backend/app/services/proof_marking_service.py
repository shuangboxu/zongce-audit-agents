from __future__ import annotations

import base64
import csv
import io
import math
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.datastructures import FileStorage

from zongce_fill_table2.table1_repair import _resolve_libreoffice

from ..core.errors import ApiError


IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
DOCUMENT_SUFFIXES = {".pdf", ".doc", ".docx", ".xls", ".xlsx"}
MAX_IMAGE_PIXELS = 50_000_000
MAX_DOCUMENT_PAGES = 60
MAX_CANDIDATES = 10
COLOR_MARK_SATURATION_THRESHOLD = 64


def _save_upload(upload: FileStorage, directory: Path, allowed: set[str], max_bytes: int) -> Path:
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in allowed:
        raise ApiError(415, "UNSUPPORTED_FILE_TYPE", "该证明材料类型不支持此操作。", {"field": "proof_file"})
    upload.stream.seek(0, 2)
    size = upload.stream.tell()
    upload.stream.seek(0)
    if not size:
        raise ApiError(400, "INVALID_REQUEST", "证明材料不能为空。", {"field": "proof_file"})
    if size > max_bytes:
        raise ApiError(413, "UPLOAD_TOO_LARGE", "证明材料超过大小限制。", {"field": "proof_file"})
    path = directory / f"proof{suffix}"
    upload.save(path)
    return path


def _targets(name: str, student_id: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    clean_name = name.strip()
    clean_id = re.sub(r"\s+", "", student_id)
    if clean_name:
        if len(clean_name) > 40:
            raise ApiError(400, "INVALID_REQUEST", "姓名长度无效。", {"field": "name"})
        result.append(("name", clean_name))
    if clean_id:
        if not re.fullmatch(r"\d{6,20}", clean_id):
            raise ApiError(400, "INVALID_REQUEST", "学号格式无效。", {"field": "student_id"})
        result.append(("student_id", clean_id))
    if not result:
        raise ApiError(400, "INVALID_REQUEST", "姓名和学号至少填写一项。")
    return result


def _key(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z\u3400-\u9fff]", "", value).lower()


def _normalized_image(source: Path, target: Path) -> tuple[int, int]:
    try:
        with Image.open(source) as opened:
            opened.verify()
        with Image.open(source) as opened:
            image = ImageOps.exif_transpose(opened).convert("RGB")
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ApiError(413, "IMAGE_TOO_LARGE", "图片像素尺寸过大。")
            image.save(target, "PNG")
            return image.size
    except ApiError:
        raise
    except (UnidentifiedImageError, OSError) as exc:
        raise ApiError(422, "INVALID_IMAGE", "图片无法读取。") from exc


def _suppress_color_marks(source: Path, target: Path) -> None:
    """Remove saturated annotation strokes while preserving grayscale document text."""
    try:
        with Image.open(source) as opened:
            image = opened.convert("RGB")
            saturation = image.convert("HSV").getchannel("S")
            mask = saturation.point(
                lambda value: 255 if value >= COLOR_MARK_SATURATION_THRESHOLD else 0,
            )
            image.paste((255, 255, 255), mask=mask)
            image.save(target, "PNG")
    except (UnidentifiedImageError, OSError) as exc:
        raise ApiError(422, "INVALID_IMAGE", "图片无法读取。") from exc


def _tesseract_tsv(image: Path, config: dict) -> str:
    executable = str(config.get("TESSERACT_PATH") or shutil.which("tesseract") or "")
    if not executable:
        raise ApiError(503, "OCR_UNAVAILABLE", "服务器OCR暂不可用，仍可手动标记。")
    command = [executable, str(image), "stdout", "-l", "chi_sim+eng", "--psm", "11", "tsv"]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=int(config.get("OCR_PAGE_TIMEOUT_SECONDS", 45)), check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ApiError(503, "OCR_UNAVAILABLE", "服务器OCR暂不可用，仍可手动标记。") from exc
    if completed.returncode != 0:
        raise ApiError(503, "OCR_UNAVAILABLE", "服务器OCR暂不可用，仍可手动标记。")
    return completed.stdout


def _ocr_candidates(tsv: str, targets: list[tuple[str, str]], width: int, height: int) -> list[dict[str, Any]]:
    lines: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    # Tesseract TSV is tab-delimited but not CSV-quoted. OCR output may legitimately
    # contain a standalone `"` (for example from certificate decoration). Letting
    # DictReader apply CSV quote rules would merge all following TSV rows into that
    # text field and silently hide otherwise valid name/student-id matches.
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = str(row.get("text") or "").strip()
        if not text or str(row.get("level")) != "5":
            continue
        try:
            word = {
                "text": text,
                "left": int(row["left"]), "top": int(row["top"]),
                "width": int(row["width"]), "height": int(row["height"]),
                "confidence": max(0.0, float(row.get("conf") or 0)),
            }
        except (KeyError, TypeError, ValueError):
            continue
        key = tuple(str(row.get(part) or "") for part in ("page_num", "block_num", "par_num", "line_num"))
        lines.setdefault(key, []).append(word)

    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, int, int, int, int]] = set()
    for words in lines.values():
        for kind, target in targets:
            target_key = _key(target)
            matches: list[list[dict[str, Any]]] = []
            for start in range(len(words)):
                combined = ""
                for end in range(start, len(words)):
                    combined += _key(str(words[end]["text"]))
                    if kind == "student_id":
                        digits = re.sub(r"\D", "", combined)
                        matched_target = digits == target
                        still_possible = len(digits) < len(target)
                    else:
                        matched_target = target_key in combined
                        still_possible = len(combined) < len(target_key)
                    if not matched_target:
                        if still_possible:
                            continue
                        break
                    matches.append(words[start:end + 1])
                    break
            if matches:
                smallest = min(len(match) for match in matches)
                matches = [match for match in matches if len(match) == smallest]
            for matched in matches:
                left = min(int(word["left"]) for word in matched)
                top = min(int(word["top"]) for word in matched)
                right = max(int(word["left"]) + int(word["width"]) for word in matched)
                bottom = max(int(word["top"]) + int(word["height"]) for word in matched)
                marker = (kind, left, top, right, bottom)
                if marker not in seen:
                    seen.add(marker)
                    candidates.append({
                        "target": kind,
                        "confidence": round(sum(float(word["confidence"]) for word in matched) / len(matched), 1),
                        "box": [left / width, top / height, (right - left) / width, (bottom - top) / height],
                    })
    return candidates[:MAX_CANDIDATES]


def _locate_ocr_candidates(
    image_path: Path,
    targets: list[tuple[str, str]],
    width: int,
    height: int,
    config: dict,
    retry_path: Path,
) -> list[dict[str, Any]]:
    candidates = _ocr_candidates(_tesseract_tsv(image_path, config), targets, width, height)
    if candidates:
        return candidates

    # Colored boxes and highlights sometimes make Tesseract treat enclosed Chinese
    # text as a single graphic. Retry after removing only highly saturated pixels.
    # This is intentionally a miss-only fallback so ordinary pages pay no extra OCR
    # cost and colored text still has a chance to match in the original pass.
    _suppress_color_marks(image_path, retry_path)
    return _ocr_candidates(_tesseract_tsv(retry_path, config), targets, width, height)


def locate_image(upload: FileStorage, name: str, student_id: str, config: dict) -> dict[str, Any]:
    targets = _targets(name, student_id)
    with tempfile.TemporaryDirectory(prefix="assistant_proof_ocr_") as temporary:
        workspace = Path(temporary)
        source = _save_upload(upload, workspace, IMAGE_SUFFIXES, int(config["MAX_UPLOAD_BYTES"]))
        normalized = workspace / "normalized.png"
        width, height = _normalized_image(source, normalized)
        candidates = _locate_ocr_candidates(
            normalized,
            targets,
            width,
            height,
            config,
            workspace / "color-suppressed.png",
        )
    return {"method": "ocr", "width": width, "height": height, "candidates": candidates, "retention": "deleted"}


def _convert_office_to_pdf(source: Path, workspace: Path, config: dict) -> Path:
    executable = _resolve_libreoffice(str(config.get("LIBREOFFICE_PATH") or "") or None)
    if executable is None:
        raise ApiError(503, "DOCUMENT_CONVERTER_UNAVAILABLE", "服务器暂时无法转换Word或Excel文档。")
    output = workspace / "converted"
    profile = workspace / "profile"
    output.mkdir()
    profile.mkdir()
    command = [
        str(executable), "--headless", f"-env:UserInstallation={profile.resolve().as_uri()}",
        "--convert-to", "pdf", "--outdir", str(output), str(source),
    ]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ApiError(503, "DOCUMENT_CONVERTER_UNAVAILABLE", "服务器暂时无法转换Word文档。") from exc
    result = output / f"{source.stem}.pdf"
    if completed.returncode != 0 or not result.is_file():
        raise ApiError(422, "INVALID_DOCUMENT", "Word或Excel文档无法转换为可读页面。")
    return result


def _document_candidates(pdf_path: Path, targets: list[tuple[str, str]]) -> tuple[bool, int, list[dict[str, Any]]]:
    try:
        import pymupdf as fitz
    except ImportError as exc:
        raise ApiError(503, "PDF_RENDERER_UNAVAILABLE", "服务器PDF渲染功能暂不可用。") from exc

    candidates: list[dict[str, Any]] = []
    try:
        document = fitz.open(pdf_path)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(422, "INVALID_DOCUMENT", "PDF文档无法读取。") from exc
    try:
        if document.page_count > MAX_DOCUMENT_PAGES:
            raise ApiError(413, "DOCUMENT_TOO_LARGE", f"文档页数不能超过{MAX_DOCUMENT_PAGES}页。")
        text_layer = any(page.get_text("text").strip() for page in document)
        if not text_layer:
            return False, document.page_count, []
        for page_index, page in enumerate(document):
            for kind, target in targets:
                if kind == "student_id":
                    rectangles = [
                        fitz.Rect(word[:4]) for word in page.get_text("words")
                        if re.sub(r"\D", "", str(word[4])) == target
                    ]
                else:
                    rectangles = list(page.search_for(target))
                    if not rectangles and len(target) <= 20:
                        rectangles = list(page.search_for(" ".join(target)))
                for rectangle in rectangles:
                    clip = fitz.Rect(0, max(0, rectangle.y0 - 72), page.rect.width, min(page.rect.height, rectangle.y1 + 72))
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(1.6, 1.6), clip=clip, alpha=False)
                    image = base64.b64encode(pixmap.tobytes("png")).decode("ascii")
                    candidates.append({
                        "target": kind,
                        "page": page_index + 1,
                        "image_data_url": f"data:image/png;base64,{image}",
                        "box": [
                            (rectangle.x0 - clip.x0) / clip.width,
                            (rectangle.y0 - clip.y0) / clip.height,
                            rectangle.width / clip.width,
                            rectangle.height / clip.height,
                        ],
                    })
                    if len(candidates) >= MAX_CANDIDATES:
                        return True, document.page_count, candidates
        return True, document.page_count, candidates
    finally:
        document.close()


def analyze_document(upload: FileStorage, name: str, student_id: str, config: dict) -> dict[str, Any]:
    targets = _targets(name, student_id)
    with tempfile.TemporaryDirectory(prefix="assistant_proof_document_") as temporary:
        workspace = Path(temporary)
        source = _save_upload(upload, workspace, DOCUMENT_SUFFIXES, int(config["MAX_UPLOAD_BYTES"]))
        # Word 与 Excel 都先由隔离的 LibreOffice 进程生成临时 PDF，原始证明材料不会被修改。
        pdf_path = source if source.suffix == ".pdf" else _convert_office_to_pdf(source, workspace, config)
        text_layer, page_count, candidates = _document_candidates(pdf_path, targets)
        ocr_available = bool(config.get("PDF_OCR_ENABLED", False)) and source.suffix == ".pdf" and not text_layer
    return {
        "method": "document_text", "text_layer": text_layer,
        "page_count": page_count, "ocr_available": ocr_available,
        "ocr_max_pages": int(config.get("PDF_OCR_MAX_PAGES_PER_JOB", 3)) if ocr_available else 0,
        "candidates": candidates, "retention": "deleted",
    }


def inspect_scanned_pdf(pdf_path: Path) -> int:
    try:
        import pymupdf as fitz
    except ImportError as exc:
        raise ApiError(503, "PDF_RENDERER_UNAVAILABLE", "服务器PDF渲染功能暂不可用。") from exc
    try:
        document = fitz.open(pdf_path)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(422, "INVALID_DOCUMENT", "PDF文档无法读取。") from exc
    try:
        if document.needs_pass:
            raise ApiError(422, "INVALID_DOCUMENT", "加密PDF暂不支持OCR。")
        if document.page_count < 1 or document.page_count > MAX_DOCUMENT_PAGES:
            raise ApiError(413, "DOCUMENT_TOO_LARGE", f"文档页数必须为1至{MAX_DOCUMENT_PAGES}页。")
        if any(page.get_text("text").strip() for page in document):
            raise ApiError(409, "PDF_HAS_TEXT_LAYER", "该PDF包含文字层，请使用普通标记截图功能。")
        return document.page_count
    finally:
        document.close()


def _candidate_screenshot(image_path: Path, candidate: dict[str, Any]) -> tuple[str, list[float]]:
    with Image.open(image_path) as opened:
        image = opened.convert("RGB")
        width, height = image.size
        x, y, box_width, box_height = [float(value) for value in candidate["box"]]
        top = max(0, int((y * height) - max(48, height * 0.045)))
        bottom = min(height, int(((y + box_height) * height) + max(48, height * 0.045)))
        if bottom <= top:
            top, bottom = 0, height
        clipped = image.crop((0, top, width, bottom))
        payload = io.BytesIO()
        clipped.save(payload, "PNG", optimize=True)
        clip_height = bottom - top
        adjusted = [x, ((y * height) - top) / clip_height, box_width, (box_height * height) / clip_height]
        return f"data:image/png;base64,{base64.b64encode(payload.getvalue()).decode('ascii')}", adjusted


def ocr_scanned_pdf(
    pdf_path: Path,
    name: str,
    student_id: str,
    start_page: int,
    page_count: int,
    config: dict,
    progress: Callable[[int, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> list[dict[str, Any]]:
    targets = _targets(name, student_id)
    try:
        import pymupdf as fitz
    except ImportError as exc:
        raise ApiError(503, "PDF_RENDERER_UNAVAILABLE", "服务器PDF渲染功能暂不可用。") from exc

    total_pages = inspect_scanned_pdf(pdf_path)
    if start_page < 1 or page_count < 1 or start_page > total_pages or start_page + page_count - 1 > total_pages:
        raise ApiError(400, "INVALID_REQUEST", "PDF OCR页码范围无效。")
    max_pages = int(config.get("PDF_OCR_MAX_PAGES_PER_JOB", 3))
    if page_count > max_pages:
        raise ApiError(400, "INVALID_REQUEST", f"单次最多OCR {max_pages}页。")

    document = fitz.open(pdf_path)
    try:
        with tempfile.TemporaryDirectory(prefix="assistant_pdf_ocr_") as temporary:
            workspace = Path(temporary)
            for offset, page_number in enumerate(range(start_page, start_page + page_count), start=1):
                if cancelled and cancelled():
                    raise ApiError(409, "OCR_JOB_CANCELLED", "PDF OCR任务已取消。")
                page = document[page_number - 1]
                dpi = int(config.get("PDF_OCR_DPI", 180))
                scale = dpi / 72
                estimated_pixels = page.rect.width * scale * page.rect.height * scale
                pixel_limit = int(config.get("PDF_OCR_MAX_PIXELS_PER_PAGE", 5_000_000))
                if estimated_pixels > pixel_limit:
                    scale *= math.sqrt(pixel_limit / estimated_pixels)
                pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                image_path = workspace / f"page-{page_number}.png"
                pixmap.save(image_path)
                candidates = _locate_ocr_candidates(
                    image_path,
                    targets,
                    pixmap.width,
                    pixmap.height,
                    config,
                    workspace / f"page-{page_number}-color-suppressed.png",
                )
                if progress:
                    progress(offset, page_count)
                if candidates:
                    result: list[dict[str, Any]] = []
                    for candidate in candidates:
                        screenshot, adjusted_box = _candidate_screenshot(image_path, candidate)
                        result.append({**candidate, "page": page_number, "image_data_url": screenshot, "box": adjusted_box})
                    return result
        return []
    finally:
        document.close()
