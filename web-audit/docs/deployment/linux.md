# Linux 部署

生产环境由 Nginx 提供 `frontend/dist` 静态文件，并将 `/api` 转发给 Gunicorn。应用不保存上传表格；默认模板路径由环境变量配置。

```bash
python3 -m venv .venv
.venv/bin/pip install .
cd frontend && npm ci && npm run build
sudo cp deploy/web-audit.service /etc/systemd/system/
sudo cp deploy/nginx.conf /etc/nginx/sites-available/web-audit
sudo systemctl daemon-reload
sudo systemctl enable --now web-audit
sudo nginx -t && sudo systemctl reload nginx
```

从 `deploy/.env.example` 创建受保护的 `.env`，并设置绝对 `TABLE2_TEMPLATE_PATH`。Gunicorn 只监听本机回环地址；公网 HTTPS、限流和请求体限制由 Nginx 负责。

学生表1在线修复需要 LibreOffice headless 重新计算修改后的公式。安装 `libreoffice-calc`，将 `LIBREOFFICE_PATH` 设为 `soffice` 绝对路径，并为 `REPAIR_JOB_DIR` 创建仅服务用户可读写的目录。

赛事规范化需要部署只读的原始赛事 JSON 和人工维护别名 JSON，并分别配置 `B_EVENT_CATALOG_PATH`、`B_EVENT_ALIASES_PATH`。名单缺失或不可读时，普通表2生成和漏填修复仍可用，服务会跳过赛事步骤；更新名单采用替换 JSON 后重启服务的显式流程，不从腾讯文档自动刷新或学习用户选择。
