---
name: zongce-form-check
description: Check 综合测评 Table 1 and Table 2 form completeness, required fields, section limits, totals, duplicate Table 2 records, and basic file/folder naming risks. Use within zongce-human-audit or when the user asks specifically to inspect table completeness.
---

# 综测表格完整性检查

本 skill 只检查表格结构和确定性字段，不判断证明材料真实性。

## 执行方式

优先运行总控脚本：

```powershell
python .agents\skills\zongce-human-audit\scripts\audit_materials.py `
  --input "<学生材料文件夹或班级材料文件夹>" `
  --output "<审核输出目录>"
```

读取 `table_findings.csv` 和 `issues.csv` 中 `review_source=script` 的记录。

## 检查范围

- 表1基础信息：统计学期、年级、班级、专业、姓名、学号。
- 表1 B1/B2/C1/C2/C3/C4 明细行：项目名称、时间、级别/职务/时长、证明材料、得分等必填项。
- 表1分数：B1/B2/C1/C2/C3/C4 上限，B 项按 `min(B1+B2, 100)` 封顶，C=C1+C2+C3+C4。
- 表2：表头可识别、跳过模板示例行、同一学生重复正式记录、基础信息和分项总分。
- 文件整理：忽略 `~$` Excel 临时文件；提示未按 `B1-1`、`C4-1` 等编号命名的证明。

## 输出口径

- 表格必填项漏填、公式合计明显不一致、重复正式记录：`明显错误`。
- 表1表2分数或明细差异：`可能错误`，交给 `zongce-table2-diff` 进一步判断。
- 文件夹或证明命名不规范：`较小风险`。
