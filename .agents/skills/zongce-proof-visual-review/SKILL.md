---
name: zongce-proof-visual-review
description: Review 综合测评 proof images, screenshots, and scan-like PDFs without OCR by directly viewing files, while using text-layer search results for Word/Excel/searchable PDFs. Use when proof materials need AI visual judgement.
---

# 综测证明材料视觉审核

本 skill 专门处理证明材料。禁止使用 OCR；图片和截图由 AI 直接看，Word/Excel/可搜索 PDF 只依赖文本层搜索。

## 输入

优先读取审核输出目录：

- `proof_index.json`：证明文件、关联编号、文本层是否命中姓名/学号。
- `visual_review_queue.md`：需要 AI 直接查看的文件和具体问题。
- `visual_findings_template.csv`：视觉审核结论填写模板。
- `issues.csv`：带有 `needs_visual_review=True` 的待审项。

## PDF 渲染

先把队列中的 PDF 渲染为图片页，方便 AI 逐页查看；此步骤不做 OCR：

```powershell
python .agents\skills\zongce-proof-visual-review\scripts\render_visual_queue.py `
  --audit-output "<审核输出目录>"
```

输出：

- `visual_review_queue_rendered.json`
- `visual_review_queue_rendered.md`
- `visual_pages/`：PDF 渲染出的页面图片。

## 视觉审核方式

对 `visual_review_queue_rendered.md` 或 `visual_review_queue.md` 中每个文件，直接打开图片或渲染页查看：

- 是否出现表1学生姓名或学号。
- 多人名单中本人姓名/学号是否有圈出、框选、高亮、箭头等明显标记。
- 对疑似超过 10 人的 Word/PDF/Excel 长名单，文本层搜到姓名/学号只说明可定位候选位置，不能直接判“通过”；必须看到另附截图、渲染页或原文件中本人位置有明显标记。
- 证明内容是否对应表1项目名称、活动/赛事/职务/志愿时长/获奖等级。
- C1 宿舍长/寝室长证明可对应表1“层长≤10”选项；表1无单独宿舍长选项时，只要本人、宿舍长身份和加分建议匹配，不要因名称字面不同判错。
- C2 团队社会实践普通参与项，结项/成果上报截图出现队长或团长姓名是正常情况；只要同一项目能看到团队队员名单且本人姓名在名单中，即可支持队员参与。若填报获奖分，还必须核对获奖证书与结项项目名称对应。
- B 类未在名单中时，是否有赛事综测加分证明、类别/级别建议、负责人签字、公章等要素。
- B1/B2 视觉复核只确认材料是否能支持本人、赛事、获奖等级、作者/团队信息；综测级别必须回到 B 类赛事名单和规则摘要判断。
- 当证书字面“全国/国际/一等奖/二等奖”等与赛事名单备注冲突时，以赛事名单口径为准，不要仅凭图片文字把表1填写判错。
- 团队奖是否能判断作者排序、队长/队员或名单顺序。

## 结论写回

把 `visual_findings_template.csv` 另存或填写为 `visual_findings.csv`。字段要求：

- `visual_result`：只能使用 `通过`、`明显问题`、`可能问题`、`较小风险`、`无法判断`。
- `severity`：可留空；留空时脚本按 `visual_result` 自动映射。
- `conclusion`：写清楚看图结论，例如“证书中有本人姓名，奖项与表1一致”。
- `suggestion`：有问题时写修改建议；通过项可留空。

生成终版报告：

```powershell
python .agents\skills\zongce-proof-visual-review\scripts\merge_visual_findings.py `
  --audit-output "<审核输出目录>"
```

输出：

- `final_report.md`：终版审核报告，已移除视觉审核通过项。
- `final_issues.csv`：终版问题清单。

## 文本层材料

- Word、Excel、可搜索 PDF：脚本会搜索姓名/学号并给出摘要。
- 搜索不到姓名/学号时，不直接判错；结合文件标题、表格位置和视觉复核决定。
- 文本层疑似超过 10 人名单时，必须检查是否另附本人位置截图并明显标记；若没有标记截图或可视标记，即使文本层命中本人，也应列为 `可能错误`。

## 输出口径

- 原件清楚显示本人且支持填报：可在最终报告中消除对应风险。
- 原件找不到本人、无明显标记或无法支持项目：列 `可能错误`。
- 文件打不开、截图不清、页数过多无法定位：列 `较小风险`，要求补充清晰截图或标记页。
- C4 志愿服务的表1填报时长必须与证明材料一致；证明时长大于或小于表1填报时长都应列为问题，建议按证明材料修改表1或补充能支持表1时长的证明。
