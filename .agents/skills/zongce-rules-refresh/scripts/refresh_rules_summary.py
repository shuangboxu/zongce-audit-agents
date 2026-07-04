#!/usr/bin/env python
"""从综测填写说明 PDF 提取并生成运行期规则摘要。"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path


DEFAULT_PERIOD = "2025年8月22日-2025年2月26日"


def iter_pdf_files(input_paths: list[str]) -> list[Path]:
    """收集 PDF 文件，目录按递归扫描处理。"""

    files: list[Path] = []
    for raw in input_paths:
        path = Path(raw)
        if path.is_file() and path.suffix.lower() == ".pdf":
            files.append(path)
        elif path.is_dir():
            files.extend(sorted(path.rglob("*.pdf")))
    return sorted(dict.fromkeys(files))


def extract_pdf_text(path: Path) -> str:
    """优先用 pdftotext 保留版面，失败时回退到 pdfplumber。"""

    exe = shutil.which("pdftotext")
    if exe:
        try:
            result = subprocess.run(
                [exe, "-layout", str(path), "-"],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if result.stdout.strip():
                return result.stdout
        except Exception:
            pass

    try:
        import pdfplumber  # type: ignore

        pages: list[str] = []
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                pages.append(page.extract_text() or "")
        return "\n".join(pages)
    except Exception as exc:  # noqa: BLE001
        return f"[无法抽取 {path.name}: {exc}]"


def snippet(text: str, pattern: str, fallback: str, max_chars: int = 600) -> str:
    """按关键词截取原文片段，便于摘要保留每学期变化项。"""

    match = re.search(pattern, text, flags=re.S)
    if not match:
        return fallback
    value = re.sub(r"\s+", " ", match.group(0)).strip()
    return value[:max_chars]


def build_summary(source_text: str, source_names: list[str]) -> str:
    """生成固定结构摘要；关键日期按当前项目口径保留 PDF 原文。"""

    b_notes = snippet(source_text, r"【B类说明】.*?【C类说明】", "未抽取到完整 B 类说明。")
    c_notes = snippet(source_text, r"【C类说明】.*?请认真查看", "未抽取到完整 C 类说明。")

    return "\n".join(
        [
            "# 睿信书院综测审核规则摘要",
            "",
            f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"来源文件：{', '.join(source_names) if source_names else '未指定'}",
            "",
            "## 本学期口径",
            "",
            "- 适用对象：2024 级，2025-2026-1 学期综合测评。",
            f"- 原文统计时间段：{DEFAULT_PERIOD}。",
            "- 风险提示：原文日期顺序异常；当前按用户要求严格保留原文，不自动更正。",
            "- 表1和相关证明材料按每个同学一个文件夹提交，文件夹命名为“姓名+学号”或“姓名+学号+证明材料”。",
            "- 表2由班长汇总，粘贴时保持表格原格式和公式不变。",
            "- 多人一份证明材料必须在截图、扫描、照片等材料中明显标注本人姓名、学号所在位置。",
            "- 证明材料按项目顺序命名，例如 `B1-1`、`B1-2`、`B2-1`、`C4-1`。",
            "",
            "## 总分与上限",
            "",
            "- 综合测评排序：`S = rank(A) * 80% + rank(B) * 10% + rank(C) * 10%`，S 越小排名越靠前。",
            "- `B = min(B1 + B2, 100)`，`B1 <= 40`，`B2 <= 100`，B 项总分最高 100 分。",
            "- `C = C1 + C2 + C3 + C4`，`C1 <= 40`，`C2 <= 20`，`C3 <= 30`，`C4 <= 10`。",
            "- C4 志愿服务按每 1 小时 0.5 分，最高 10 分。",
            "",
            "## B 类审核要点",
            "",
            "- B 类赛事以项目根目录缓存的《睿信书院B类综测赛事名单》为准。",
            "- 未在名单中的赛事，需要赛事相关单位给出比赛类别与比赛级别建议、主办单位负责人签字、主办单位公章。",
            "- 美赛奖项：O/F 为一等奖，M 为二等奖，H 为三等奖，S 是参与且不计算奖项。",
            "- 同一比赛不同赛道或不同赛区：B1 只计算一次，获奖后可在 B2 累计叠加。",
            "- 同一比赛不同级别：B1 可累加，B2 按最高奖项计算。",
            "- 中国国际大学生创新大赛、挑战杯、世纪杯等项目按原文特殊规则处理，避免重复填写。",
            "- 团队获奖作者排序以证书人名顺序为准；证书明确队长/队员时，队长系数为 1，队员系数为 0.8。",
            "- 学术成果原则上以北京理工大学为第一署名单位，同一成果不能跨年度重复使用。",
            "",
            "## C 类审核要点",
            "",
            "- C1 社会工作：班级任职须经班主任主持述职和班级评议；书院/校级组织任职需对应证明。兴趣社团任职不加分。",
            "- C2 社会实践：寒假社会实践参与分需上传团长企业微信截图；暑假社会实践获奖只加获奖分，证明材料为获奖证书。",
            "- C3 文体活动：睿信书院组织活动按书院名单统计；非睿信活动需对应单位证明并按规则系数得分。",
            "- C4 志愿服务：提交带公章志愿时长证明照片，或青春北京等网站截图，需包含姓名和对应时间段志愿时长。",
            "",
            "## 原文片段索引",
            "",
            f"- B 类片段：{b_notes}",
            f"- C 类片段：{c_notes}",
            "",
            "## 审核输出分级",
            "",
            "- 明显错误：证据明确不符合规则或表格数据可确定错误。",
            "- 可能错误：需要补充证明或人工复核才能确定。",
            "- 较小风险：材料格式、图片清晰度、命名等存在风险但不能直接判错。",
            "",
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="刷新综测审核规则摘要。")
    parser.add_argument("--input", nargs="+", required=True, help="PDF 文件或包含 PDF 的目录。")
    parser.add_argument("--output", required=True, help="主输出 Markdown 路径。")
    parser.add_argument("--mirror", default=None, help="可选：同步写入第二份摘要。")
    args = parser.parse_args()

    pdf_files = iter_pdf_files(args.input)
    source_text = "\n\n".join(extract_pdf_text(path) for path in pdf_files)
    summary = build_summary(source_text, [p.name for p in pdf_files])

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(summary, encoding="utf-8")

    if args.mirror:
        mirror = Path(args.mirror)
        mirror.parent.mkdir(parents=True, exist_ok=True)
        mirror.write_text(summary, encoding="utf-8")

    print(f"已生成规则摘要: {output}")
    if args.mirror:
        print(f"已同步摘要: {args.mirror}")
    print(f"PDF 文件数: {len(pdf_files)}")


if __name__ == "__main__":
    main()
