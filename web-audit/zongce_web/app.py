from __future__ import annotations

import base64
import io
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Flask, render_template, request, send_file

from zongce_fill_table2.table1_completeness import check_table1_source
from zongce_fill_table2.table1_reader import parse_table1_source
from zongce_fill_table2.table2_merger import merge_table2_files
from zongce_fill_table2.template_writer import fill_template_with_records


ALLOWED_EXCEL_EXT = {".xlsx", ".xlsm", ".xls"}
BEIJING_TZ = ZoneInfo("Asia/Shanghai")
MAX_WARNING_LINES = 200
MAX_WARNING_CHARS = 3500
TABLE2_NAME_SUFFIX = "表2：北京理工大学睿信书院个人及班级综测成绩汇总版"


def _donate_enabled() -> bool:
    value = os.getenv("DONATE_ENABLED", "0").strip().lower()
    return value not in {"0", "false", "off", "no"}


def _usage_log_path() -> Path:
    return Path(os.getenv("USAGE_LOG_FILE", "runtime/usage_events.jsonl"))


def _beijing_now() -> datetime:
    return datetime.now(BEIJING_TZ)


def _record_usage(service_name: str, extra: dict | None = None) -> None:
    now = _beijing_now()
    path = _usage_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    event: dict = {
        "service": service_name,
        "used_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "used_at_iso": now.isoformat(),
    }
    if extra:
        event.update(extra)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")


def _usage_stats(limit_recent: int = 20) -> dict:
    stats = {
        "timezone": "Asia/Shanghai",
        "log_file": str(_usage_log_path()),
        "services": {
            "generate_table2": {"count": 0, "last_used_at": None, "recent_used_at": []},
            "merge_table2": {"count": 0, "last_used_at": None, "recent_used_at": []},
        },
        "generated_at": _beijing_now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    path = _usage_log_path()
    if not path.exists():
        return stats

    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            service = item.get("service")
            used_at = item.get("used_at")
            if service not in stats["services"]:
                continue
            service_stats = stats["services"][service]
            service_stats["count"] += 1
            if used_at:
                service_stats["recent_used_at"].append(used_at)

    for service_stats in stats["services"].values():
        if service_stats["recent_used_at"]:
            service_stats["last_used_at"] = service_stats["recent_used_at"][-1]
            service_stats["recent_used_at"] = service_stats["recent_used_at"][-limit_recent:]

    return stats


def _discover_default_template() -> Path | None:
    configured = os.getenv("TABLE2_TEMPLATE_PATH", "").strip()
    if configured:
        path = Path(configured)
        if path.exists():
            return path

    raw_dir = Path("raw")
    if raw_dir.exists():
        files = sorted(raw_dir.glob("*.xlsx"))
        for p in files:
            if "表2" in p.name and "张三" in p.name:
                return p
        for p in files:
            if "表2" in p.name:
                return p
    return None


def _save_uploaded_excel(file_obj, target_dir: Path, prefix: str, index: int) -> Path:
    suffix = Path(file_obj.filename or "").suffix.lower()
    if suffix not in ALLOWED_EXCEL_EXT:
        raise ValueError(f"Unsupported file type: {file_obj.filename}")
    out = target_dir / f"{prefix}_{index}{suffix}"
    file_obj.save(out)
    return out


def _flatten_issues_for_display(
    issues_by_file: dict[str, list[str]],
    file_name_map: dict[str, str],
) -> tuple[int, str]:
    total_count = sum(len(items) for items in issues_by_file.values())
    if total_count <= 0:
        return 0, ""

    lines: list[str] = [f"检测到表1存在 {total_count} 处疑似漏填/不完整项："]
    for file_path, file_issues in issues_by_file.items():
        display_name = file_name_map.get(file_path, Path(file_path).name)
        lines.append(f"【{display_name}】")
        for issue in file_issues:
            lines.append(f"- {issue}")

    if len(lines) > MAX_WARNING_LINES:
        keep = max(10, MAX_WARNING_LINES - 2)
        hidden = len(lines) - keep
        lines = lines[:keep]
        lines.append(f"...（还有 {hidden} 行提示，已省略）")

    lines.append("")
    lines.append("建议先完善表1后重新生成，再向班委提交。")
    text = "\n".join(lines)
    if len(text) > MAX_WARNING_CHARS:
        text = text[:MAX_WARNING_CHARS] + "\n...(提示内容过长，已截断)"
    return total_count, text


def _encode_warning_to_b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def _build_table2_download_name(uploaded_names: list[str]) -> str:
    if not uploaded_names:
        ts = _beijing_now().strftime("%Y%m%d_%H%M%S")
        return f"表2自动填充结果_{ts}.xlsx"

    first_name = Path(uploaded_names[0]).stem.strip()
    prefix = first_name

    match = re.match(r"^(.*?)表1(?:[:：].*)?$", first_name)
    if match and match.group(1):
        prefix = match.group(1).strip()
    elif "：" in first_name:
        prefix = first_name.split("：", maxsplit=1)[0].strip()
    elif ":" in first_name:
        prefix = first_name.split(":", maxsplit=1)[0].strip()

    prefix = prefix.rstrip("_- ")
    if not prefix:
        ts = _beijing_now().strftime("%Y%m%d_%H%M%S")
        return f"表2自动填充结果_{ts}.xlsx"
    return f"{prefix}{TABLE2_NAME_SUFFIX}.xlsx"


def create_app() -> Flask:
    app = Flask(__name__, template_folder="templates")
    app.config["MAX_CONTENT_LENGTH"] = 30 * 1024 * 1024

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "time": _beijing_now().isoformat()}

    @app.get("/usage-stats")
    def usage_stats():
        return _usage_stats()

    @app.get("/")
    def index():
        default_template = _discover_default_template()
        return render_template(
            "index.html",
            default_template=str(default_template) if default_template else "",
            show_donate=_donate_enabled(),
            error_message="",
            warn_logs=[],
        )

    @app.get("/donate")
    def donate():
        donate_image = Path(app.static_folder or "static") / "donate.jpg"
        return render_template("donate.html", image_exists=donate_image.exists())

    @app.get("/agreement")
    def agreement():
        return render_template("agreement.html")

    @app.post("/generate")
    def generate():
        default_template = _discover_default_template()
        files = [f for f in request.files.getlist("table1_files") if f and f.filename]
        template_upload = request.files.get("template_file")

        if not files:
            return render_template(
                "index.html",
                default_template=str(default_template) if default_template else "",
                show_donate=_donate_enabled(),
                error_message="请至少上传一个表1文件。",
                warn_logs=[],
            )

        try:
            with tempfile.TemporaryDirectory(prefix="zongce_web_") as tmp:
                tmp_dir = Path(tmp)
                table1_dir = tmp_dir / "table1"
                table1_dir.mkdir(parents=True, exist_ok=True)

                file_name_map: dict[str, str] = {}
                for idx, f in enumerate(files, start=1):
                    saved_path = _save_uploaded_excel(f, table1_dir, "table1", idx)
                    file_name_map[str(saved_path)] = Path(f.filename).name if f.filename else saved_path.name

                if template_upload and template_upload.filename:
                    template_path = _save_uploaded_excel(template_upload, tmp_dir, "template", 1)
                else:
                    if default_template is None:
                        return render_template(
                            "index.html",
                            default_template="",
                            show_donate=_donate_enabled(),
                            error_message="服务器未配置默认表2模板，请上传模板文件或联系管理员。",
                            warn_logs=[],
                        )
                    template_path = default_template

                records, logs = parse_table1_source(table1_dir, sheet_name="Sheet1")
                if not records:
                    raise ValueError("未从上传文件中识别到有效表1数据，请检查表格模板。")

                issues_by_file = check_table1_source(table1_dir, sheet_name="Sheet1")
                issue_count, warning_text = _flatten_issues_for_display(issues_by_file, file_name_map)
                issue_details_for_log = {
                    file_name_map.get(path, Path(path).name): items for path, items in issues_by_file.items()
                }

                output_path = tmp_dir / "filled_table2.xlsx"
                fill_template_with_records(
                    template_path=template_path,
                    output_path=output_path,
                    records=records,
                    sheet1_name="Sheet1",
                    sheet3_name="Sheet3",
                )

                _record_usage(
                    "generate_table2",
                    extra={
                        "table1_file_count": len(files),
                        "issue_count": issue_count,
                        "issues": issue_details_for_log,
                    },
                )

                payload = output_path.read_bytes()
                original_names = [Path(f.filename).name for f in files if f.filename]
                download_name = _build_table2_download_name(original_names)
                response = send_file(
                    io.BytesIO(payload),
                    mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    as_attachment=True,
                    download_name=download_name,
                )
                response.headers["X-Table1-Issue-Count"] = str(issue_count)
                if issue_count > 0 and warning_text:
                    response.headers["X-Table1-Issues-B64"] = _encode_warning_to_b64(warning_text)
                return response
        except Exception as exc:  # noqa: BLE001
            return render_template(
                "index.html",
                default_template=str(default_template) if default_template else "",
                show_donate=_donate_enabled(),
                error_message=f"生成失败: {exc}",
                warn_logs=logs if "logs" in locals() else [],
            )

    @app.post("/merge-table2")
    def merge_table2():
        default_template = _discover_default_template()
        table2_files = [f for f in request.files.getlist("table2_files") if f and f.filename]
        sort_by = (request.form.get("sort_by") or "keep").strip()

        if len(table2_files) < 1:
            return render_template(
                "index.html",
                default_template=str(default_template) if default_template else "",
                show_donate=_donate_enabled(),
                error_message="请至少上传一个表2文件。",
                warn_logs=[],
            )

        try:
            with tempfile.TemporaryDirectory(prefix="zongce_merge_") as tmp:
                tmp_dir = Path(tmp)
                input_files: list[Path] = []
                for idx, f in enumerate(table2_files, start=1):
                    input_files.append(_save_uploaded_excel(f, tmp_dir, "table2", idx))

                output_path = tmp_dir / "merged_table2.xlsx"
                merged_path, row_count = merge_table2_files(
                    input_files,
                    output_path,
                    sheet_name="Sheet1",
                    sort_by=sort_by,
                )

                _record_usage(
                    "merge_table2",
                    extra={
                        "table2_file_count": len(table2_files),
                        "merged_row_count": row_count,
                        "sort_by": sort_by or "keep",
                    },
                )

                payload = merged_path.read_bytes()
                ts = _beijing_now().strftime("%Y%m%d_%H%M%S")
                download_name = f"表2汇总结果_{row_count}条_{ts}.xlsx"
                return send_file(
                    io.BytesIO(payload),
                    mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    as_attachment=True,
                    download_name=download_name,
                )
        except Exception as exc:  # noqa: BLE001
            return render_template(
                "index.html",
                default_template=str(default_template) if default_template else "",
                show_donate=_donate_enabled(),
                error_message=f"表2汇总失败: {exc}",
                warn_logs=[],
            )

    return app


app = create_app()


def run() -> None:
    host = os.getenv("WEB_HOST", "0.0.0.0")
    port = int(os.getenv("WEB_PORT", "8000"))
    debug = os.getenv("WEB_DEBUG", "0") == "1"
    app.run(host=host, port=port, debug=debug)


if __name__ == "__main__":
    run()
