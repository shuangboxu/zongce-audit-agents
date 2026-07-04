---
name: zongce-submission-diff
description: Compare two submissions or a new submission against prior audit records for the same 北京理工大学睿信书院综合测评 student, listing Table 1/Table 2 item changes, proof-material file changes, previous unresolved issues, and incremental review targets. Use when the user asks to compare versions, audit only changed content, reuse previous audit logs, or check whether prior 综合测评 issues were fixed.
---

# 综测材料版本差异

本 skill 用于增量审核：先对比同一学生两次提交材料，再只重点检查上次未通过项和本次新增/变更内容。

## 快速执行

显式比较两份材料：

```powershell
python .agents\skills\zongce-submission-diff\scripts\compare_submissions.py `
  --old "<上次材料文件夹>" `
  --new "<本次材料文件夹>" `
  --output "<差异输出目录>"
```

只传本次材料时，默认从项目根目录 `audit-output/<student_key>` 查找历史记录：

```powershell
python .agents\skills\zongce-submission-diff\scripts\compare_submissions.py `
  --new "<本次材料文件夹>" `
  --output "<差异输出目录>"
```

## 输出

- `submission_diff.md`：给 agent 阅读的差异摘要。
- `submission_diff.json`：结构化差异。
- `changed_items.csv`：表格小条目、分数、基础信息、证明材料增删改。
- `incremental_review_targets.csv`：本次重点审核目标。

## 审核口径

- 表1小条目按 `section + item_code` 优先匹配；编号变化时，再按同模块项目名称相似度匹配。
- 证明材料按相对路径、证明编号、文件大小和 sha256 判断新增、删除、替换或内容变化。
- 图片/PDF 不做 OCR；新增或替换的图片/PDF 只进入后续视觉审核目标。
- 历史问题优先读取 `final_issues.csv`，没有时读取 `issues.csv`。

## 与人工审核入口协作

- 如果发现历史审核记录，`zongce-human-audit` 默认先运行本 skill，按 `incremental_review_targets.csv` 聚焦复查。
- 用户明确要求“重新审核”“删除旧记录”“当作新材料审核”时，跳过增量差异，执行全量审核。
- 正式运行不读取 `references-temp`；该目录只用于开发样本验证。
