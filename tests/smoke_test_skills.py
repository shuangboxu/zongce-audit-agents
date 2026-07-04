#!/usr/bin/env python
"""综测 skills 轻量回归测试，可直接用 python 运行。"""

from __future__ import annotations

import importlib.util
import csv
import json
import os
import sys
import tempfile
from pathlib import Path

from openpyxl import Workbook, load_workbook


ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载模块: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


audit = load_module("audit_materials", ROOT / ".agents/skills/zongce-human-audit/scripts/audit_materials.py")
generator = load_module("generate_table2", ROOT / ".agents/skills/zongce-table2-generator/scripts/generate_table2.py")
render_visual = load_module("render_visual_queue", ROOT / ".agents/skills/zongce-proof-visual-review/scripts/render_visual_queue.py")
merge_visual = load_module("merge_visual_findings", ROOT / ".agents/skills/zongce-proof-visual-review/scripts/merge_visual_findings.py")
submission_diff = load_module("compare_submissions", ROOT / ".agents/skills/zongce-submission-diff/scripts/compare_submissions.py")


def make_table1_for_tests(tmpdir: Path, item_code: str = "B1-1") -> audit.Table1Data:
    section, index_text = item_code.split("-", maxsplit=1)
    item = audit.TableItem(
        section=section,
        index=int(index_text),
        title="测试项目",
        row=10,
        proof_status="有",
        fields={"证明材料": "有"},
        source=str(tmpdir / "测试表1.xlsx"),
    )
    return audit.Table1Data(
        source=tmpdir / "测试表1.xlsx",
        profile={"name": "测试学生", "student_id": "1120240001"},
        items=[item],
        totals={section: 1.0},
    )


def test_audit_script_has_no_ocr_dependencies() -> None:
    content = (ROOT / ".agents/skills/zongce-human-audit/scripts/audit_materials.py").read_text(encoding="utf-8").lower()
    forbidden = ["pytesseract", "tesseract", "run_ocr", "extract_text_from_image", "--skip-ocr"]
    for token in forbidden:
        assert token not in content


def test_agents_rule_covers_single_certificate_consultation() -> None:
    content = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "这是否在比赛名单中" in content
    assert "不要回答“与综测无关”" in content
    assert "单项赛事/奖状咨询" in content


def test_deploy_policy_guard_manifest_exists() -> None:
    assert (ROOT / "deploy/openclaw-zongce/skills/zongce-policy-guard/agents/openai.yaml").exists()


def test_deploy_bootstrap_is_sanitized() -> None:
    identity = (ROOT / "deploy/openclaw-zongce/workspace-bootstrap/IDENTITY.md").read_text(encoding="utf-8")
    deploy_agents = (ROOT / "deploy/openclaw-zongce/workspace-bootstrap/AGENTS.md").read_text(encoding="utf-8")
    admins_example = json.loads((ROOT / "deploy/openclaw-zongce/policy/admins.example.json").read_text(encoding="utf-8"))

    assert "c004110fa96b9b9e" not in identity
    assert "<user_hash>" in identity
    assert r"C:\Users\xsb" not in deploy_agents
    assert isinstance(admins_example.get("admins"), list)


def test_proof_multi_code() -> None:
    codes = audit.proof_codes_from_path(Path("证明材料/C1-2&C2-3&C3.pdf"))
    assert codes == ["C1-2", "C2-3"]


def test_proof_shorthand_code() -> None:
    codes = audit.proof_codes_from_path(Path("证明材料/B1-1，2-1.jpg"))
    assert codes == ["B1-1", "B2-1"]


def test_image_enters_visual_review_queue() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        proof = folder / "B1-1.png"
        proof.write_bytes(b"not-a-real-image")
        table1 = make_table1_for_tests(folder, "B1-1")

        proof_by_code, proof_records = audit.build_proof_index(folder, table1)
        tasks = audit.build_visual_review_queue(table1, proof_by_code, proof_records)

        assert "B1-1" in proof_by_code
        assert proof_records[0].kind == "visual"
        assert len(tasks) == 1
        assert tasks[0].evidence_file.endswith("B1-1.png")
        assert Path(tasks[0].evidence_file).is_absolute()
        assert tasks[0].task_id
        assert tasks[0].review_images == [tasks[0].evidence_file]


def test_searchable_excel_hits_student_identity() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        proof = folder / "C4-1.xlsx"
        wb = Workbook()
        ws = wb.active
        ws["A1"] = "测试学生 1120240001 志愿服务 3小时"
        wb.save(proof)
        table1 = make_table1_for_tests(folder, "C4-1")

        _, proof_records = audit.build_proof_index(folder, table1)

        assert len(proof_records) == 1
        assert proof_records[0].kind == "searchable_text"
        assert proof_records[0].contains_student_name
        assert proof_records[0].contains_student_id


def test_b_total_uses_100_point_cap() -> None:
    assert audit.capped_sum_present([40.0, 100.0], 100.0) == 100.0
    assert audit.capped_sum_present([20.0, 30.0], 100.0) == 50.0


def test_render_queue_keeps_image_review_path() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        image = folder / "C1-1.png"
        image.write_bytes(b"fake-image")
        queue = [
            {
                "task_id": "task1",
                "student_key": "1120240001",
                "item_code": "C1-1",
                "section": "C1",
                "item_title": "测试任职",
                "evidence_file": str(image),
                "evidence_type": "image",
                "review_images": [str(image)],
                "visual_question": "是否有本人姓名？",
            }
        ]

        enriched = render_visual.enrich_queue(queue, folder / "visual_pages", max_pages=1, zoom=1.0)

        assert enriched[0]["render_status"] == "图片原件可直接查看。"
        assert Path(enriched[0]["review_images"][0]).is_absolute()


def test_merge_visual_findings_removes_passed_item() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        issues_path = folder / "issues.csv"
        findings_path = folder / "visual_findings.csv"

        with issues_path.open("w", encoding="utf-8-sig", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=audit.ISSUE_FIELDS)
            writer.writeheader()
            writer.writerow(
                {
                    "student_key": "1120240001",
                    "item_code": "C1-1",
                    "section": "C1",
                    "severity": "较小风险",
                    "issue_type": "需要AI视觉审核",
                    "message": "图片需要查看",
                    "evidence_file": str((folder / "C1-1.png").resolve()),
                    "review_source": "ai_visual",
                    "needs_visual_review": "True",
                    "visual_question": "是否有本人姓名？",
                }
            )
            writer.writerow(
                {
                    "student_key": "1120240001",
                    "item_code": "B",
                    "section": "B",
                    "severity": "明显错误",
                    "issue_type": "表1合计分不一致",
                    "message": "B项合计错误",
                    "review_source": "script",
                    "needs_visual_review": "False",
                }
            )

        with findings_path.open("w", encoding="utf-8-sig", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=merge_visual.FINDING_FIELDS)
            writer.writeheader()
            writer.writerow(
                {
                    "student_key": "1120240001",
                    "item_code": "C1-1",
                    "section": "C1",
                    "evidence_file": str((folder / "C1-1.png").resolve()),
                    "visual_result": "通过",
                    "conclusion": "图片中有本人姓名，任职信息可支持表1。",
                }
            )

        merge_visual.merge_outputs(folder)
        rows = list(csv.DictReader((folder / "final_issues.csv").open("r", encoding="utf-8-sig", newline="")))
        report = (folder / "final_report.md").read_text(encoding="utf-8")

        assert len(rows) == 1
        assert rows[0]["issue_type"] == "表1合计分不一致"
        assert "视觉审核通过项：1" in report


def test_submission_diff_detects_proof_changes_and_multicode() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        old_dir = root / "old" / "测试学生+1120240001"
        new_dir = root / "new" / "测试学生+1120240001"
        old_dir.mkdir(parents=True)
        new_dir.mkdir(parents=True)
        (old_dir / "B1-1.pdf").write_bytes(b"old-proof")
        (old_dir / "B1-2.pdf").write_bytes(b"deleted-proof")
        (old_dir / "C1-2&C2-3.pdf").write_bytes(b"same-proof")
        (new_dir / "B1-1.pdf").write_bytes(b"new-proof")
        (new_dir / "B1-3.png").write_bytes(b"added-proof")
        (new_dir / "C1-2&C2-3.pdf").write_bytes(b"same-proof")

        old_manifest = submission_diff.build_manifest_from_folder(old_dir)
        new_manifest = submission_diff.build_manifest_from_folder(new_dir)
        changes = submission_diff.compare_manifests(old_manifest, new_manifest)

        proof_changes = {(change["change_type"], change["category"], change["item_code"]) for change in changes}
        assert ("modified", "proof", "B1-1") in proof_changes
        assert ("removed", "proof", "B1-2") in proof_changes
        assert ("added", "proof", "B1-3") in proof_changes
        multicode = [proof for proof in new_manifest["proof_files"] if proof["relative_path"] == "C1-2&C2-3.pdf"][0]
        assert multicode["codes"] == ["C1-2", "C2-3"]


def test_submission_diff_maps_previous_issue_to_changed_item() -> None:
    old_manifest = {
        "student_key": "1120240001",
        "profile": {},
        "table1_items": [{"item_code": "B1-1", "section": "B1", "title": "旧项目", "score": 1, "proof_status": "有", "fields": {"证明材料": "有"}}],
        "table2_records": [],
        "proof_files": [],
    }
    new_manifest = {
        "student_key": "1120240001",
        "profile": {},
        "table1_items": [{"item_code": "B1-1", "section": "B1", "title": "新项目", "score": 1, "proof_status": "有", "fields": {"证明材料": "有"}}],
        "table2_records": [],
        "proof_files": [],
    }
    changes = submission_diff.compare_manifests(old_manifest, new_manifest)
    previous = submission_diff.PreviousContext(None, [{"student_key": "1120240001", "item_code": "B1-1", "section": "B1", "issue_type": "证明材料缺失", "severity": "可能错误", "message": "旧问题"}])

    targets = submission_diff.build_incremental_targets(new_manifest, old_manifest, changes, previous)

    assert any(target["target_type"] == "历史问题复查" and target["reason"] == "需要复查是否已修正" for target in targets)


def test_submission_diff_new_item_becomes_review_target() -> None:
    old_manifest = {"student_key": "1120240001", "profile": {}, "table1_items": [], "table2_records": [], "proof_files": []}
    new_manifest = {
        "student_key": "1120240001",
        "profile": {},
        "table1_items": [{"item_code": "C4-1", "section": "C4", "title": "志愿服务", "score": 1, "proof_status": "有", "fields": {"证明材料": "有"}}],
        "table2_records": [],
        "proof_files": [],
    }
    changes = submission_diff.compare_manifests(old_manifest, new_manifest)
    targets = submission_diff.build_incremental_targets(new_manifest, old_manifest, changes, submission_diff.PreviousContext(None, []))

    assert any(target["target_type"] == "新增项目" and target["item_code"] == "C4-1" for target in targets)


def test_submission_diff_loads_manifest_from_record_root() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        student_key = "测试学生+1120240001"
        record_dir = root / "audit-output" / student_key
        record_dir.mkdir(parents=True)
        manifest = {"schema_version": 1, "student_key": student_key, "profile": {}, "table1_items": [], "table2_records": [], "proof_files": []}
        (record_dir / "submission_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        with (record_dir / "final_issues.csv").open("w", encoding="utf-8-sig", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=audit.ISSUE_FIELDS)
            writer.writeheader()
            writer.writerow({"student_key": student_key, "item_code": "B1-1", "section": "B1", "severity": "可能错误", "issue_type": "证明材料缺失", "message": "旧问题"})

        previous = submission_diff.load_previous_context(student_key, None, str(root / "audit-output"))
        loaded = submission_diff.manifest_from_output(previous.output_dir, student_key)

        assert previous.output_dir == record_dir
        assert loaded["student_key"] == student_key
        assert len(previous.issues) == 1


def test_template_sample_row_detection() -> None:
    assert audit.is_template_sample_row("张三", "112024xxxx", ["AAAA大赛"])
    assert not audit.is_template_sample_row("张三", "1120240001", ["真实竞赛"])


def test_numbered_items_keep_decimal_scores() -> None:
    text = "1、活动A，3小时，有证明，1.5分\n\n2、活动B，3小时，有证明，1.5分"
    items = audit.extract_numbered_items(text)
    assert items == ["活动A，3小时，有证明，1.5分", "活动B，3小时，有证明，1.5分"]
    assert [audit.item_title(item) for item in items] == ["活动A", "活动B"]


def test_event_match() -> None:
    events = [
        audit.EventEntry(sheet="固定赛事", name="全国大学生数学竞赛-数学类、非数学类"),
        audit.EventEntry(sheet="目前不加综测", name="华中杯"),
    ]
    match, score = audit.best_event_match("全国大学生数学竞赛", events)
    assert match is not None
    assert match.sheet == "固定赛事"
    assert score > 0.45


def test_event_match_ignores_level_suffix() -> None:
    events = [audit.EventEntry(sheet="固定赛事", name="全国大学生数学竞赛-数学类、非数学类")]
    match, score = audit.best_event_match("全国大学生数学竞赛国家级", events)
    assert match is not None
    assert score > 0.45


def test_event_match_ignores_leading_year_and_series_suffix() -> None:
    events = [audit.EventEntry(sheet="动态赛事—竞赛", name="人文知识竞赛暨诗词大会")]
    match, score = audit.best_event_match("2025人文知识竞赛", events)
    assert match is not None
    assert match.name == "人文知识竞赛暨诗词大会"
    assert score >= 0.85


def test_c_item_matching_b_event_list_becomes_module_issue() -> None:
    item = audit.TableItem(
        section="C3",
        index=3,
        title="2025人文知识竞赛",
        row=58,
        source="测试表1.xlsx",
    )
    table1 = audit.Table1Data(
        source=Path("测试表1.xlsx"),
        profile={"name": "测试学生", "student_id": "1120240001"},
        items=[item],
        totals={"C3": 1.0},
    )
    events = [audit.EventEntry(sheet="动态赛事—竞赛", name="人文知识竞赛暨诗词大会", note="按B类竞赛审核")]
    issues: list[audit.Issue] = []

    audit.event_list_checks(table1, events, {}, [], issues)

    assert any(issue.issue_type == "C类项目疑似应填B类" and issue.severity == "明显错误" for issue in issues)


def test_b_visual_question_requires_event_list_precedence() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        table1 = make_table1_for_tests(folder, "B2-1")
        question = audit.make_visual_question(table1, table1.items[0], folder / "B1-1，2-1.jpg", "图片证明需要查看")

        assert "B类赛事名单" in question
        assert "不要仅凭证书字面" in question


def test_large_list_visual_question_requires_marked_screenshot() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        table1 = make_table1_for_tests(folder, "C1-2")
        question = audit.make_visual_question(table1, table1.items[0], folder / "C1-2.docx", "文本层疑似包含超过10人名单，需要确认是否另附本人位置截图且明显标记")

        assert "只有文本层搜到姓名/学号不能判通过" in question
        assert "明显标记" in question


def test_c4_visual_question_requires_exact_hours() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        table1 = make_table1_for_tests(folder, "C4-1")
        question = audit.make_visual_question(table1, table1.items[0], folder / "C4-1.png", "图片证明需要查看")
        task = audit.VisualReviewTask(
            student_key="1120240001",
            item_code="C4-1",
            section="C4",
            item_title="志愿服务",
            evidence_file=str(folder / "C4-1.png"),
            reason="图片证明需要查看",
            visual_question=question,
        )

        assert "表1填报时长必须与证明材料一致" in question
        assert "证明时长大于或小于表1填报时长都应提示核对修改" in question
        assert "证明多于或少于表1都应提示修改" in audit.visual_review_suggestion(task)


def test_generate_table2_smoke() -> None:
    raw = ROOT / "references-temp/综测审核程序-不含agent-用于参考/测试数据"
    template = raw / "24xx班+2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx"
    if not raw.exists() or not template.exists():
        return

    records, logs = generator.parse_table1_source(raw, "Sheet1")
    assert len(records) >= 1
    assert isinstance(logs, list)

    with tempfile.TemporaryDirectory() as tmpdir:
        output = Path(tmpdir) / "generated_table2.xlsx"
        generator.fill_template(
            template_path=template,
            output_path=output,
            records=records,
            sheet1_name="Sheet1",
            sheet3_name="Sheet3",
        )
        assert output.exists()
        wb = load_workbook(output, data_only=True)
        ws = wb["Sheet1"]
        # 第 4 行是模板示例行，正式数据从第 5 行开始。
        assert ws.cell(4, 3).value is not None
        assert ws.cell(5, 3).value is not None


def main() -> None:
    tests = [
        test_audit_script_has_no_ocr_dependencies,
        test_agents_rule_covers_single_certificate_consultation,
        test_deploy_policy_guard_manifest_exists,
        test_deploy_bootstrap_is_sanitized,
        test_proof_multi_code,
        test_proof_shorthand_code,
        test_image_enters_visual_review_queue,
        test_searchable_excel_hits_student_identity,
        test_b_total_uses_100_point_cap,
        test_render_queue_keeps_image_review_path,
        test_merge_visual_findings_removes_passed_item,
        test_submission_diff_detects_proof_changes_and_multicode,
        test_submission_diff_maps_previous_issue_to_changed_item,
        test_submission_diff_new_item_becomes_review_target,
        test_submission_diff_loads_manifest_from_record_root,
        test_template_sample_row_detection,
        test_numbered_items_keep_decimal_scores,
        test_event_match,
        test_event_match_ignores_level_suffix,
        test_event_match_ignores_leading_year_and_series_suffix,
        test_c_item_matching_b_event_list_becomes_module_issue,
        test_b_visual_question_requires_event_list_precedence,
        test_large_list_visual_question_requires_marked_screenshot,
        test_c4_visual_question_requires_exact_hours,
        test_generate_table2_smoke,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")


if __name__ == "__main__":
    os.chdir(ROOT)
    main()
