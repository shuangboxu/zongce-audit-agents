# Linux 部署

生产环境由 Nginx 提供 `frontend/dist` 静态文件，并将 `/api` 转发给 Gunicorn。应用不保存上传表格；默认模板路径由环境变量配置。

```bash
python3 -m venv .venv
.venv/bin/pip install .
cd frontend && npm ci && npm run build
sudo cp deploy/web-audit.service /etc/systemd/system/
sudo cp deploy/web-audit-ocr-worker.service /etc/systemd/system/
sudo cp deploy/nginx.conf /etc/nginx/sites-available/web-audit
sudo install -d -m 700 -o www-data -g www-data /var/lib/web-audit/ocr-jobs
sudo systemctl daemon-reload
sudo systemctl enable --now web-audit web-audit-ocr-worker
sudo nginx -t && sudo systemctl reload nginx
```

从 `deploy/.env.example` 创建受保护的 `.env`，并设置绝对 `TABLE2_TEMPLATE_PATH`。Gunicorn 只监听本机回环地址；公网 HTTPS、限流和请求体限制由 Nginx 负责。

填写助手生成表1和学生表1在线修复都需要 LibreOffice headless 重新计算公式并写入缓存，Word证明材料截图也使用 LibreOffice Writer 临时转为PDF。安装 `libreoffice-calc` 和 `libreoffice-writer`，将 `LIBREOFFICE_PATH` 设为 `soffice` 绝对路径，并为 `REPAIR_JOB_DIR` 创建仅服务用户可读写的目录。图片姓名/学号定位及扫描PDF按页OCR需安装 `tesseract-ocr` 和简体中文语言包（Debian/Ubuntu为 `tesseract-ocr-chi-sim`），并将 `TESSERACT_PATH` 设为可执行文件绝对路径。

扫描PDF OCR由独立的 `web-audit-ocr-worker` 处理。为 `OCR_JOB_DIR` 创建仅 `www-data` 可读写的目录（建议权限 `0700`）；原PDF在完成、失败或取消后立即删除，候选截图和任务状态在 `OCR_JOB_TTL_SECONDS` 后清理。`HEAVY_JOB_CONCURRENCY=auto` 会读取Linux cgroup CPU配额、可用内存和实时负载来决定是否领取新任务，不把并发数写死在代码中；需要人工限制时可将其改为正整数。`HEAVY_JOB_QUEUE_LIMIT=auto` 同样按当前资源容量计算等待上限。

建议保留 `PDF_OCR_MAX_PAGES_PER_JOB`、`PDF_OCR_MAX_FILE_BYTES`、`PDF_OCR_DPI` 和单页像素上限。OCR worker使用较低CPU优先级运行；不要在Gunicorn请求线程中直接执行扫描PDF OCR。修改容量或OCR配置后重启API与worker：

```bash
sudo systemctl restart web-audit web-audit-ocr-worker
```

赛事规范化需要部署只读的原始赛事 JSON 和人工维护别名 JSON，并分别配置 `B_EVENT_CATALOG_PATH`、`B_EVENT_ALIASES_PATH`。名单缺失或不可读时，普通表2生成和漏填修复仍可用，服务会跳过赛事步骤；更新名单采用替换 JSON 后重启服务的显式流程，不从腾讯文档自动刷新或学习用户选择。
