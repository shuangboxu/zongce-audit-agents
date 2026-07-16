#!/usr/bin/env python
"""将视觉审核队列中的 PDF 渲染成图片页，不做任何 OCR。"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


def safe_name(value: str) -> str:
    text = re.sub(r"[^A-Za-z0-9_\-\u4e00-\u9fff]+", "_", value).strip("_")
    return text[:80] or "item"


def load_queue(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"未找到视觉审核队列: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("visual_review_queue.json 应为数组。")
    return payload


def render_pdf_pages(pdf_path: Path, output_dir: Path, max_pages: int, zoom: float) -> tuple[list[str], str]:
    try:
        import fitz  # type: ignore
    except Exception as exc:  # noqa: BLE001
        return [], f"PyMuPDF不可用，未渲染PDF: {exc}"

    if not pdf_path.exists():
        return [], "PDF文件不存在"

    rendered: list[str] = []
    doc = fitz.open(pdf_path)
    try:
        page_count = len(doc)
        page_limit = min(page_count, max_pages)
        matrix = fitz.Matrix(zoom, zoom)
        output_dir.mkdir(parents=True, exist_ok=True)
        for page_index in range(page_limit):
            page = doc[page_index]
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            image_path = output_dir / f"page-{page_index + 1:03d}.png"
            pix.save(image_path)
            rendered.append(str(image_path.resolve()))
        if page_count > page_limit:
            return rendered, f"已渲染前 {page_limit} 页，共 {page_count} 页；其余页按需再打开原PDF。"
        return rendered, f"已渲染 {page_count} 页。"
    finally:
        doc.close()


def enrich_queue(queue: list[dict[str, Any]], render_root: Path, max_pages: int, zoom: float) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    for task in queue:
        item = dict(task)
        evidence = Path(str(item.get("evidence_file", "")))
        evidence_type = str(item.get("evidence_type", "")).lower()
        existing_images = [str(Path(path).resolve()) for path in item.get("review_images", []) if path]

        if evidence_type == "pdf" or evidence.suffix.lower() == ".pdf":
            task_id = str(item.get("task_id") or safe_name(f"{item.get('student_key', '')}_{item.get('item_code', '')}_{evidence.stem}"))
            pdf_output = render_root / safe_name(task_id)
            rendered, status = render_pdf_pages(evidence, pdf_output, max_pages=max_pages, zoom=zoom)
            item["review_images"] = rendered
            item["render_status"] = status
        elif existing_images:
            item["review_images"] = existing_images
            item["render_status"] = "图片原件可直接查看。"
        else:
            item["review_images"] = []
            item["render_status"] = "非图片/PDF队列项，请打开原文件复核。"
        enriched.append(item)
    return enriched


def write_queue_md(path: Path, queue: list[dict[str, Any]]) -> None:
    lines = ["# AI 视觉审核队列（已渲染）", ""]
    if not queue:
        lines.append("无需要 AI 直接查看的证明材料。")
    for index, task in enumerate(queue, start=1):
        lines.append(f"{index}. {task.get('student_key', '')} {task.get('item_code', '')} {task.get('item_title', '')}")
        lines.append(f"   - 任务ID：{task.get('task_id', '')}")
        lines.append(f"   - 原文件：{task.get('evidence_file', '')}")
        lines.append(f"   - 渲染状态：{task.get('render_status', '')}")
        review_images = task.get("review_images") or []
        if review_images:
            lines.append("   - AI应直接查看：")
            for image_path in review_images:
                lines.append(f"     - {image_path}")
        lines.append(f"   - 问题：{task.get('visual_question', '')}")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="将 visual_review_queue.json 中的 PDF 渲染为图片页，不做 OCR。")
    parser.add_argument("--audit-output", required=True, help="审核输出目录，需包含 visual_review_queue.json。")
    parser.add_argument("--max-pages", type=int, default=8, help="每个 PDF 最多渲染页数，默认 8。")
    parser.add_argument("--zoom", type=float, default=2.0, help="PDF 渲染缩放倍数，默认 2.0。")
    args = parser.parse_args()

    audit_output = Path(args.audit_output).resolve()
    queue_path = audit_output / "visual_review_queue.json"
    render_root = audit_output / "visual_pages"
    queue = load_queue(queue_path)
    enriched = enrich_queue(queue, render_root, max_pages=args.max_pages, zoom=args.zoom)

    rendered_json = audit_output / "visual_review_queue_rendered.json"
    rendered_md = audit_output / "visual_review_queue_rendered.md"
    rendered_json.write_text(json.dumps(enriched, ensure_ascii=False, indent=2), encoding="utf-8")
    write_queue_md(rendered_md, enriched)
    print(f"视觉队列项: {len(enriched)}")
    print(f"渲染队列: {rendered_json}")
    print(f"Markdown: {rendered_md}")


if __name__ == "__main__":
    main()
