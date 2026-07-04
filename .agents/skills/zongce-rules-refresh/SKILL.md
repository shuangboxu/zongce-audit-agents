---
name: zongce-rules-refresh
description: Refresh and maintain reusable 综合测评审核规则摘要 from the semester filling-instruction PDFs and stable score-calculation PDF. Use when the user asks to summarize, update, refresh, or rebuild the semester 综合测评 rules reference; do not use for ordinary material audits unless the rules reference is missing or stale.
---

# 综测规则刷新

## 使用原则

仅在每学期规则文件变化、用户明确要求刷新规则摘要，或审核 skill 提示缺少规则摘要时使用本技能。日常材料审核应直接读取 `zongce-human-audit/references/rules_summary.md`，不要每次重新读取完整 PDF。

## 快速执行

在项目根目录运行：

```powershell
python .agents\skills\zongce-rules-refresh\scripts\refresh_rules_summary.py `
  --input "references-temp\综测填写说明" `
  --output ".agents\skills\zongce-human-audit\references\rules_summary.md" `
  --mirror ".agents\skills\zongce-rules-refresh\references\current_rules_summary.md"
```

## 输出内容

脚本会生成可被其他 skill 长期引用的精简规则摘要，包含：

- 统计学期、材料提交与文件命名要求。
- B1/B2/C1/C2/C3/C4 计分上限、系数、重复计算规则。
- 每学期变化的特殊说明，例如 B 类赛事名单、互联网+、挑战杯、世纪杯、美赛说明。
- 证明材料审核要点，例如多人证明需标注本人姓名学号、C4 志愿时长截图、公章/签字要求。

## 当前口径

本项目当前按用户要求严格记录 PDF 原文统计时间段：`2025年8月22日-2025年2月26日`。该日期顺序异常必须在摘要中保留提示，不要擅自更正为 2026 年，除非用户明确要求更新口径。

## 维护要求

- 运行期规则必须写入 `.agents/skills` 下的 `references/`，不要依赖 `references-temp`。
- 生成摘要后，应抽查原 PDF 文本提取结果，确认关键日期和特殊规则未丢失。
- 如果 PDF 无法抽取文本，先人工读取 PDF，再把确认后的摘要写入 `references/current_rules_summary.md`。
