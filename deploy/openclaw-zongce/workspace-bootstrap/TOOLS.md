# TOOLS.md - Local Notes

Skills define _how_ tools work. This file is for _your_ specifics — the stuff that's unique to your setup.

## What Goes Here

Things like:

- Camera names and locations
- SSH hosts and aliases
- Preferred voices for TTS
- Speaker/room names
- Device nicknames
- Anything environment-specific

## Examples

```markdown
### Cameras

- living-room → Main area, 180° wide angle
- front-door → Entrance, motion-triggered

### SSH

- home-server → 192.168.1.100, user: admin

### TTS

- Preferred voice: "Nova" (warm, slightly British)
- Default speaker: Kitchen HomePod
```

## Why Separate?

Skills are shared. Your setup is yours. Keeping them apart means you can update skills without losing your notes, and share skills without leaking your infrastructure.

---

Add whatever helps you do your job. This is your cheat sheet.

## Zongce Runtime Notes

- 正式综测审核时，唯一允许主动执行的命令是 `zongce-audit`。
- 不要手动执行 `python3`、`bash`、`sh`、`ls`、`find`、`pwd`、`cat` 等命令去探测环境。
- 用户本次上传的附件会进入工作区 `media/inbound/`；固定审核入口会自动把它们同步到 `downloads/`。
- 审核输出固定写到 `output/latest/`，重点文件：
  - `output/latest/report.md`
  - `output/latest/report.txt`
  - `output/latest/delivery_result.txt`
  - `output/latest/issues.csv`
  - `output/latest/visual_review_queue.md`
  - `output/latest/visual_review_queue.json`
- 给 QQ 用户发最终结果时，优先使用 message 工具发送 `output/latest/delivery_result.txt`，不要把 `report.md` 直接当交付件。
- 如果用户只是问单个奖状/证书是否与综测有关，优先直接查看上传图片/文档，不要启动 `zongce-audit`。
