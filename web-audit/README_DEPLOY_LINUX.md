# Linux服务器部署指南（Web上传版）

目标：在一台全新 Linux 服务器部署 Web 界面，用户上传表1后自动下载生成的表2。

## 1. 目录建议

- 项目根目录：`/opt/zongce-app`
- Python虚拟环境：`/opt/zongce-app/.venv`
- 模板文件：`/opt/zongce-app/raw/张三+2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx`

## 2. 安全组/防火墙

至少放行：

- `22/tcp`（SSH）
- `80/tcp`（HTTP）
- `443/tcp`（HTTPS，建议）

不要对公网开放 `8000`（Gunicorn 仅监听 `127.0.0.1:8000`）。

## 3. 系统安装（Ubuntu 22.04/24.04）

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip nginx git
```

## 4. 上传项目代码

方式1：服务器上 `git clone`  
方式2：本地打包上传到 `/opt/zongce-app`

```bash
sudo mkdir -p /opt/zongce-app
sudo chown -R $USER:$USER /opt/zongce-app
cd /opt/zongce-app
# 把项目文件放到这里
```

## 5. 创建Python环境并安装依赖

```bash
cd /opt/zongce-app
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

## 6. 配置环境变量

```bash
cd /opt/zongce-app
cp deploy/.env.example deploy/.env
```

编辑 `deploy/.env`，确认模板路径正确：

```bash
TABLE2_TEMPLATE_PATH=/opt/zongce-app/raw/张三+2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx
```

## 7. 先手工启动验证

```bash
cd /opt/zongce-app
source .venv/bin/activate
gunicorn -w 2 -k gthread --threads 4 -b 0.0.0.0:8000 zongce_web.app:app
```

浏览器访问：`http://服务器IP:8000`  
确认能上传表1并下载生成结果后，`Ctrl + C` 停止。

## 8. 配置systemd常驻服务

```bash
cd /opt/zongce-app
sudo cp deploy/zongce-web.service /etc/systemd/system/zongce-web.service
sudo systemctl daemon-reload
sudo systemctl enable zongce-web
sudo systemctl start zongce-web
sudo systemctl status zongce-web --no-pager
```

日志查看：

```bash
sudo journalctl -u zongce-web -f
```

## 9. 配置Nginx反向代理

```bash
sudo cp /opt/zongce-app/deploy/nginx-zongce.conf /etc/nginx/sites-available/zongce-web
sudo ln -sf /etc/nginx/sites-available/zongce-web /etc/nginx/sites-enabled/zongce-web
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl reload nginx
```

现在访问：`http://服务器IP`

## 10. HTTPS（推荐）

如果你有域名（且完成ICP备案）：

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d 你的域名
```

## 11. 更新发布流程

```bash
cd /opt/zongce-app
# 拉取或覆盖新代码
source .venv/bin/activate
pip install -r requirements.txt
sudo systemctl restart zongce-web
```
