# 表1自动填充表2（Python）

本项目可根据一批“表1”自动生成并填充“表2（汇总版）”。

默认支持你给的模板：

- `raw/张三+2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx`

## 1. 安装依赖

```bash
pip install -r requirements.txt
```

## 2. 运行方式

### 方式A（推荐）

```bash
python main_fill_table2.py --table1 raw --output output/自动填充表2.xlsx
```

### 方式B（模块方式）

```bash
python -m zongce_fill_table2.cli --table1 raw --output output/自动填充表2.xlsx
```

### 方式C（安装后命令）

```bash
zongce-fill-table2 --table1 raw --output output/自动填充表2.xlsx
```

## 3. 关键参数

- `--table1`：必填。表1文件，或表1所在目录（可批量）
- `--template`：可选。表2模板路径  
  不传时会自动在 `raw` 中优先找包含“张三”和“表2”的文件
- `--output`：可选。输出文件路径  
  默认：`output/filled_table2_时间戳.xlsx`
- `--table1-sheet`：可选。表1 sheet名，默认 `Sheet1`
- `--table2-sheet`：可选。表2主sheet名，默认 `Sheet1`
- `--meta-sheet`：可选。班级映射sheet名，默认 `Sheet3`

## 4. 自动填充内容

从表1自动填充到表2：

- 基础信息：统计学期、姓名、学号、书院年级、行政班级、专业
- 评分明细：B1/B2/C1/C2/C3/C4 文本明细
- 总分：B1/B2/B/C1/C2/C3/C4/C
- 辅导员：优先用模板 `Sheet3` 班级映射自动补齐
- `Sheet3` 统计学期：会自动更新为本次数据学期

## 5. 你的实际命令（按你提供路径）

```bash
python main_fill_table2.py ^
  --table1 "D:\HuaweiMoveData\Users\xsb\Desktop\综测审核程序\raw" ^
  --template "D:\HuaweiMoveData\Users\xsb\Desktop\综测审核程序\raw\张三+2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx" ^
  --output "D:\HuaweiMoveData\Users\xsb\Desktop\综测审核程序\output\表2自动填充结果.xlsx"
```
