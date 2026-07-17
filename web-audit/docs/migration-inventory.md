# 旧入口与调用方盘点

盘点日期：2026-07-17。搜索范围包括源码、部署文件、README 和测试；未发现仓库外调用方证据，因此迁移后保留包命令而不保留根目录包装脚本。

| 项目 | 仓库内调用方 | 决定 |
| --- | --- | --- |
| `main.py` | 无；与 `zongce-audit` 包命令重复 | 删除包装，保留独立审核 CLI。 |
| `main_fill_table2.py` | 仅旧填表说明 | 删除包装，文档改用 `zongce-fill-table2`。 |
| `main_web.py` | 旧 README 和 systemd | 删除；部署改用 `backend.app:create_app()`。 |
| `README_DEPLOY_LINUX.md` | 旧 README | 迁移至 `docs/deployment/linux.md`。 |
| `README_FILL_TABLE2.md` | 无其他调用方 | 迁移至 `docs/guides/fill-table2.md`。 |
| `服务器指南.docx` | 无程序调用；内容仅为旧服务重启备忘 | 迁入 `docs/archive/server-guide.docx`，不改写历史内容。 |
| `文件夹寻找表2.py` | 无调用方 | 迁移为参数化 `scripts/find-table2.py`。 |

`zongce_audit` 仍有 `zongce-audit` 公开命令、配置加载和回归测试，定位为独立审核 CLI；`configs/default_config.json` 仍可作为该 CLI 的可选配置样例。因此两者不迁入 Web API，也不删除。
