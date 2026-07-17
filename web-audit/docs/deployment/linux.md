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
