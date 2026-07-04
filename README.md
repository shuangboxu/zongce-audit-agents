# 综测审核 Agents

这个仓库整理了北京理工大学睿信书院综合测评材料审核相关的 Codex/OpenClaw agents 资产，来源于 `us2` 服务器上正在使用的综测审核项目，并额外补齐了更适合开源仓库维护的目录和校验文件。

## 仓库结构

- `.agents/skills`：核心综测审核 skills，包含表格检查、表2生成、B/C 类审核、证明材料视觉复核和版本差异对比。
- `睿信书院B类综测赛事名单`：正式运行使用的 B 类赛事名单缓存。
- `deploy/openclaw-zongce`：分发版 QQ 机器人专用的部署文件，包括策略守卫、工作区 bootstrap、隔离脚本和 systemd 配置。
- `quick_validate.py`：快速检查 skill 结构、无 OCR 约束和开源前的脱敏状态。
- `tests/smoke_test_skills.py`：轻量回归测试。

## Skills

- `ruxin-b-events-extractor`：按需刷新《睿信书院B类综测赛事名单》缓存。
- `zongce-rules-refresh`：从每学期综测填写说明 PDF 生成精简规则摘要。
- `zongce-table2-generator`：从一个或多个表 1 生成表 2。
- `zongce-human-audit`：正式审核入口，编排表格检查、表 2 差异、B/C 类审核和证明材料视觉队列。
- `zongce-form-check`：检查表 1 / 表 2 基础信息、必填项、上限、合计和命名风险。
- `zongce-table2-diff`：生成参考表 2 并判断学生表 2 差异。
- `zongce-submission-diff`：比较两次提交，生成差异清单和增量审核目标。
- `zongce-b-review`：审核 B1 / B2 赛事名单、类别、级别、奖项和证明支持度。
- `zongce-c-review`：审核 C1 / C2 / C3 / C4 的模块归属和证明支持度。
- `zongce-proof-visual-review`：无 OCR 查看图片、截图、无文本层 PDF，并合并视觉复核结论。

## 安装依赖

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 常用命令

刷新规则摘要：

```powershell
python .agents\skills\zongce-rules-refresh\scripts\refresh_rules_summary.py `
  --input "references-temp\综测填写说明" `
  --output ".agents\skills\zongce-human-audit\references\rules_summary.md" `
  --mirror ".agents\skills\zongce-rules-refresh\references\current_rules_summary.md"
```

根据表 1 生成表 2：

```powershell
python .agents\skills\zongce-table2-generator\scripts\generate_table2.py `
  --table1 "<表1文件或目录>" `
  --template "<表2模板.xlsx>" `
  --output "<输出表2.xlsx>"
```

审核综测材料：

```powershell
python .agents\skills\zongce-human-audit\scripts\audit_materials.py `
  --input "<学生材料文件夹或班级材料文件夹>" `
  --output "<审核输出目录>"
```

执行校验与烟测：

```powershell
python quick_validate.py
python tests\smoke_test_skills.py
```

## 部署相关

`deploy/openclaw-zongce` 收口了 `us2` 分发版综测审核 QQ 机器人特有的文件：

- `skills/zongce-policy-guard`：私聊范围守卫与限流/禁言逻辑。
- `workspace-bootstrap`：只读挂载到用户工作区根目录的提示文件。
- `scripts`：用户隔离目录、沙箱准备、清理和备份清理脚本。
- `systemd`：分发版服务与定时任务单元文件。
- `policy/admins.example.json`：管理员白名单示例，真实名单不入仓库。

核心审核 skill 的通用实现仍以仓库根目录 `.agents/skills` 为准；部署目录只保留分发版专用补充内容。

## 开源说明

- 已去掉服务器用户数据、历史审核输出、运行时状态和真实管理员名单。
- 部署目录中仍保留 `us2` 的路径约定，便于复现当前服务器结构；如迁移到别的机器，可通过环境变量或脚本参数覆盖。
- 正式发布到 GitHub 前，最好补充一个明确的 `LICENSE` 文件。
