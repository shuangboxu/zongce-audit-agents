---
name: zongce-table2-generator
description: Generate 北京理工大学睿信书院综合测评 Table 2 workbooks from one or more Table 1 Excel files while preserving the Table 2 template format, headers, formulas, and Sheet3 class metadata. Use when the user asks to create, fill, regenerate, or batch-generate 表2 from 表1.
---

# 综测表2生成

## 快速执行

当用户只要求“根据表1生成表2/表二”，只运行本 skill 内置的参考程序，不启动完整审核、不检查证明材料、不额外修改用户材料。

在项目根目录运行：

```powershell
python .agents\skills\zongce-table2-generator\scripts\generate_table2_reference.py `
  --table1 "<表1文件或目录>" `
  --output "<输出表2.xlsx>"
```

可选参数：

- `--template`：表2模板路径。默认使用本 skill 内置参考程序的 `raw/张三+2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx`。
- `--table1-sheet`：表1 sheet 名，默认 `Sheet1`。
- `--table2-sheet`：表2主 sheet 名，默认 `Sheet1`。
- `--meta-sheet`：表2班级/辅导员/专业映射 sheet，默认 `Sheet3`。

## 行为说明

- `scripts/generate_table2_reference.py` 只负责补齐默认模板路径，然后执行 `scripts/reference_fill_table2/main_fill_table2.py`。
- `scripts/reference_fill_table2/` 是从 `references-temp/综测审核程序-不含agent-用于参考` 放入 skill 的表2填充程序和默认模板。
- 从表1读取基础信息、B1/B2/C1/C2/C3/C4 明细与总分。
- 按表2模板列名写入，不依赖固定列号。
- 保留表2模板样式、合并表头、公式列、Sheet3 班级映射。
- 自动忽略 Excel 临时文件 `~$*.xlsx`。
- 保留表2模板示例行，不把“张三”“示例姓名”等样例记录当作正式学生。

## 使用边界

本技能只负责从表1生成表2，不判断证明材料是否真实有效。生成后如需审核材料，继续使用 `zongce-human-audit`。

如果用户要求完整审核、表1表2一致性检查或证明材料审核，按对应审核 skill 的流程执行；不要把单独生成表2的请求升级成完整审核。

## 故障处理

- 如果提示缺少模块标记，先确认表1是否为睿信书院综测模板。
- 如果提示模板列映射失败，检查表2表头是否包含姓名、学号、B1/B2/C1/C2/C3/C4 总分和明细列。
- 如果表2专业或辅导员为空，检查 Sheet3 是否包含行政班级映射。
