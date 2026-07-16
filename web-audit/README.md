# 综测审核程序（Python）

本项目用于自动审核“表1（综合测评表）”与“表2（个人及班级综测汇总表）”之间的数据一致性，重点检查：

- 漏填：基础信息、明细必填字段、分数字段未填写
- 不对应：两表基础信息不一致、分项总分不一致、明细项目不一致
- 缺失记录：某学生只在表1或只在表2出现

项目已做成可复用工具，不依赖你当前 `raw` 目录的示例文件名，换数据也可使用。

## 1. 安装

```bash
pip install -r requirements.txt
```

或：

```bash
pip install -e .
```

## 2. 使用

```bash
python -m zongce_audit.cli --table1 raw --table2 "raw/你的表2文件.xlsx"
```

也可以：

```bash
python main.py --table1 raw --table2 "raw/你的表2文件.xlsx"
```

参数说明：

- `--table1`：表1文件路径，或包含多个表1文件的目录
- `--table2`：表2文件路径
- `--config`：可选，JSON配置文件（默认规则见 `configs/default_config.json`）
- `--table1-sheet`：可选，覆盖表1的sheet名
- `--table2-sheet`：可选，覆盖表2的sheet名
- `--output`：可选，输出目录（默认 `output/audit_时间戳`）
- `--fail-on-error`：可选，若有 error 问题则返回非0退出码

安装后也可直接使用命令：

```bash
zongce-audit --table1 raw --table2 "raw/你的表2文件.xlsx"
```

## 3. 输出

每次运行会生成：

- `issues.csv`：完整问题清单（可直接筛选）
- `summary.md`：统计摘要（总数、分类型计数、前50条问题预览）

## 4. 审核规则（默认）

- 以学号为主键匹配学生；学号缺失时回退到 `姓名 + 班级`
- 检查基础信息字段：统计学期、姓名、学号、年级、班级、专业
- 检查分数字段：`B1/B2/B/C1/C2/C3/C4/C` 总分
- 检查明细字段：B1、B2、C1、C2、C3、C4 的活动名称集合是否一致
- 检查漏填：明细中主项已填但必填列为空、表2分数>0但明细为空等

## 5. 适配新模板

若学校后续调整模板，可复制 `configs/default_config.json` 并修改：

- 表1中各模块定位关键字（`table1.markers`）
- 表1/表2sheet名（`table1.sheet_name`, `table2.sheet_name`）
- 需比对的字段列表（`comparison`）

然后运行：

```bash
python -m zongce_audit.cli --table1 <表1路径> --table2 <表2路径> --config <你的配置.json>
```
