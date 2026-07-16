# openclaw-zongce 部署文件

这个目录保存的是 `us2` 服务器上分发版综测审核 QQ 机器人的专用部署资产，适合和仓库根目录的通用审核 skills 一起维护。

## 目录说明

- `workspace-bootstrap/`：用户隔离工作区根目录的提示文件副本，已去掉具体用户 hash 等私有信息。
- `skills/zongce-policy-guard/`：分发版私聊范围守卫。它不属于通用审核 skill，因此单独放在部署目录。
- `scripts/`：工作区准备、用户目录映射、清理和备份清理脚本。
- `systemd/`：`openclaw-zongce.service` 及相关定时任务。
- `policy/admins.example.json`：管理员白名单示例结构。

## 同步关系

- 通用审核 skill 以仓库根目录 `.agents/skills` 为主。
- 分发版工作区里的 `skills/` 通常由根目录 skill 同步过去，再额外补一个 `zongce-policy-guard`。
- `workspace-bootstrap` 对应服务器上的只读提示文件目录，供 `openclaw-zongce-sandboxctl` 挂载到每个用户工作区。

## 开源注意事项

- 不要把真实 `admins.json`、用户目录、审计输出或 `.openclaw` 状态文件提交到仓库。
- 如果不是部署在 `us2` 的同一路径，可以优先修改环境变量覆盖项，再考虑改脚本里的默认路径。
