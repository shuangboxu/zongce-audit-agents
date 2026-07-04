---
name: zongce-table2-diff
description: Generate a reference 综合测评 Table 2 from Table 1, compare it with the submitted Table 2, and classify differences for AI judgement. Use when auditing Table 2 submissions or investigating Table 1/Table 2 inconsistencies.
---

# 综测表2差异复核

本 skill 负责“表1生成参考表2”和“学生提交表2差异判断”。学生未交表2时，不直接判错；生成参考表2作为审核依据。

## 生成参考表2

```powershell
python .agents\skills\zongce-table2-generator\scripts\generate_table2.py `
  --table1 "<表1文件或目录>" `
  --template "<表2模板.xlsx>" `
  --output "<审核输出目录>\reference_table2.xlsx"
```

如没有单独模板，可先根据班级材料中已有表2模板或项目参考模板判断；不要读取 `references-temp` 作为正式运行依赖。

## 差异判断

先运行：

```powershell
python .agents\skills\zongce-human-audit\scripts\audit_materials.py `
  --input "<学生材料文件夹或班级材料文件夹>" `
  --output "<审核输出目录>"
```

然后查看 `issues.csv` 中：

- `issue_type=未提交表2`：记录为 `较小风险`，说明已用表1生成参考表2，不作为扣分问题。
- `issue_type=表1表2基础信息不一致`：通常为 `明显错误`。
- `issue_type=表1表2分数差异`、`表1表2明细差异`：列出差异清单，由 AI 判断是否只是格式、换行、合并同类项造成。

## 忽略规则

- 模板示例行不算学生记录。
- 明细顺序轻微不同、标点不同、同一项目描述略有压缩，可在报告中说明“可忽略”。
- 分项总分、姓名、学号、班级、专业不一致，一般不能忽略。
