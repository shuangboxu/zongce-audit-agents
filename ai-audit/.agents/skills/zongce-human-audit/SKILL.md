---
name: zongce-human-audit
description: Perform no-OCR, human-review-style audits for 北京理工大学睿信书院综合测评 materials by orchestrating form checks, Table 2 comparison, B/C category review, AI visual proof review queues, and Markdown plus CSV findings. Use when the user asks to audit, review, check, inspect, or give improvement suggestions for student or class 综合测评 submission folders.
---

# 综测人工式审核总控

本 skill 是正式入口，负责组织完整审核流程。不要把图片或扫描件交给 OCR；图片、截图、无文本层 PDF 进入 `visual_review_queue`，由 AI 直接查看原件判断。

## 快速执行

在项目根目录运行：

```powershell
python .agents\skills\zongce-human-audit\scripts\audit_materials.py `
  --input "<学生材料文件夹或班级材料文件夹>" `
  --output "<审核输出目录>"
```

输出：

- `report.md`：按风险等级整理的审核准备报告。
- `issues.csv`：完整结构化问题清单。
- `table_findings.csv`：脚本可确定的表格、名单、命名类问题。
- `proof_index.json`：证明材料索引、编号关联、文本层搜索结果。
- `visual_review_queue.json` / `visual_review_queue.md`：需要 AI 直接看图或看 PDF 页面的证明材料队列。
- `visual_findings_template.csv`：AI 视觉审核结论填写模板。
- `submission_manifest.json`：本次提交快照，供下一次增量审核对比使用。

## 编排流程

1. 读取 `references/rules_summary.md` 和 `references/audit_experience.md`。
2. 读取项目根目录缓存的 `睿信书院B类综测赛事名单/睿信书院B类综测赛事名单.json`；只有用户明确要求刷新时才使用 `ruxin-b-events-extractor`。
3. 如果项目根目录 `audit-output/<student_key>` 存在历史记录，先使用 `zongce-submission-diff` 生成差异和增量审核目标；用户明确要求全量重审时才跳过。
4. 运行 `scripts/audit_materials.py` 定位表1、表2、证明材料，完成表格完整性、表1表2一致性、B 类名单匹配、证明材料索引和视觉队列生成。
5. 按需使用细分 skills 复核：
   - `zongce-form-check`：表1/表2基础信息、模块漏填、上限和合计。
   - `zongce-table2-diff`：用表1生成参考表2，并判断学生表2差异。
   - `zongce-submission-diff`：对比历史提交，聚焦上次未通过项和新增/变更内容。
   - `zongce-b-review`：B1/B2 赛事名单、级别、名次、团队/参与系数。
   - `zongce-c-review`：C1/C2/C3/C4 对应证明支持度。
   - `zongce-proof-visual-review`：直接查看图片、截图和无文本层 PDF。
6. 视觉审核完成后，用 `zongce-proof-visual-review/scripts/merge_visual_findings.py` 生成 `final_report.md` 和 `final_issues.csv`。
7. 汇总结论时优先使用 `final_report.md`；先列 `明显错误`，再列 `可能错误`，最后列 `较小风险`，每条必须说明证据文件、表格位置或不确定原因。

## 审核口径

- `明显错误`：表格漏填、总分不一致、表2重复正式记录、赛事明确在“不加综测”名单、证明材料明确缺失。
- `可能错误`：赛事未在名单中且缺少加分证明、表1表2明细差异、B2 级别/名次/团队信息疑似不匹配、C 类证明支持不足。
- `较小风险`：未提交表2但可生成参考表2、材料命名不规范、图片/截图/无文本层 PDF 需要 AI 视觉确认。

## 证明材料处理

- 图片、截图、扫描 PDF：不做 OCR，进入视觉审核队列，由 AI 直接查看本人姓名/学号、明显标记、活动/赛事/职务/时长/奖项信息。
- Word、Excel、可搜索 PDF：只做文本层搜索姓名和学号；搜索不到不直接判错，结合视觉队列或材料内容判断。
- PDF/Word/Excel 若文本层疑似超过 10 人名单，必须检查是否另附本人姓名所在处截图，且截图中有明显标记；仅文本命中本人不能判通过。
- C1 宿舍长/寝室长证明可对应表1“层长≤10”选项；表1没有单独宿舍长选项时，只要本人、职务和加分建议匹配，不因字面名称差异判错。
- C2 团队社会实践普通参与项可由结项/成果上报截图和团队队员名单共同证明；结项页显示队长/团长姓名不代表队员无效。若填报获奖分，获奖证书、结项截图和项目名称必须能对应。
- C4 志愿服务表1填报时长必须与证明材料一致；证明多于或少于表1都应反馈核对修改。

## 能力边界

- 脚本不替代人工式判断；它负责整理证据和高置信问题，最终结论需要 agent 按规则摘要与证明原件复核。
- 脚本会尽量自动关联 `B1-1`、`C4-2`、`C1-2&C2-3` 等命名证明；命名混乱时会降级为风险提示。
- `references-temp` 只用于开发验证，正式审核不要依赖其中的历史样本。
- 报告格式示例见 `references/report_example.md`。
