# 架构说明

## 当前状态

浏览器由 Vue 静态应用提供，Flask v1 API 只处理协议转换；服务层在唯一请求临时目录中调用已验证的 `zongce_fill_table2` 核心。`zongce_audit` 保持为独立 CLI 审核工具。除原有“上传表1生成表2”外，当前已提供独立的 `/student/fill` 本地填写助手和 `/leader/audit` 班长本地/临时审核入口。

```text
本地项目目录 <-> frontend（Vue / File System Access API）
                         -> /api/v1 Flask Blueprint
                              -> services -> zongce_fill_table2
                              -> 每请求 TemporaryDirectory -> 响应前删除
```

公开 API 包含健康检查、学生生成、在线修复、填写助手资源/模板校验/生成/审核、班长合并和辅导员合并；Nginx 提供前端静态文件，仅将 `/api` 代理到本机 Gunicorn。

## 填写助手边界

```text
综测填写进度.zc.json + .bak + 恢复点
证明材料/（平铺、两阶段重命名）
        ↕ 浏览器本地读写
结构化项目JSON + 可选模板 ──临时上传──> 生成服务
表1 + 表2 ZIP             <──响应──────┘
        ↓ 浏览器本地流式组装
姓名+学号.zip
```

证明材料标记仍以本地文件为主：图片可显式临时上传获取OCR候选坐标，用户确认后由浏览器 Canvas 把可选颜色方框写入并覆盖原图。文字型 PDF 在临时目录中搜索文字层，Word 先经 LibreOffice 转为 PDF，再返回带坐标的局部页面图；浏览器将带框截图作为新材料保存。扫描PDF只有在用户明确选择页码范围后才进入短期文件队列；独立worker按cgroup CPU、内存和负载动态调度，原PDF在结束或取消后立即删除，原文件始终不修改。

```text
扫描PDF临时上传 -> OCR_JOB_DIR/{随机ID}/source.pdf + job.json
                            ↓ 独立资源感知worker
                    按页渲染 -> Tesseract -> 命中即停止
                            ↓
              删除source.pdf；短期保留坐标/局部截图 -> TTL清理
```

目录句柄仅保存在IndexedDB，真实项目以用户目录内的JSON和材料为准。项目JSON使用 `schema_version`、SHA-256校验、主文件/备份和迁移函数；不记录电脑绝对路径。Firefox等降级为项目JSON导入/导出和普通ZIP下载。

新建项目前先从表1下拉动态读取年级和统计学期并要求用户确认。自定义表1、表2作为一套经过无会话验证接口，前端展示适用范围、映射和容量；确认后的副本保存在用户本地项目的“填写助手模板”目录并由项目JSON记录哈希。生成时再从本地读取、校验并临时上传；服务器不缓存模板。

班长审核由浏览器本地解包材料以供预览，Excel上传到单次临时请求做确定性解析。返回结构化项目字段和材料对应关系后，审核状态、备注、反馈CSV和审核JSON只保存在班长电脑；不存在在线审核项目或可共享URL。

## 分层与依赖

在保留工作簿核心的前提下，浏览器体验、HTTP传输、业务编排与基础设施保持分离。

```text
浏览器
  -> Nginx：Vue 静态资源
  -> /api -> Flask API v1
              -> schema/校验 -> 服务层 -> 表格核心
              -> 临时工作区 / 仅含请求ID、数量、耗时和结果的运维日志
```

```text
web-audit/
  frontend/                  # Vue 3 + Vite + TypeScript 应用
    src/
      api/                   # 有类型的 HTTP、下载客户端
      components/            # 共享展示/任务组件
      router/
      styles/                # token 与全局样式
      types/
      services/              # 本地项目、材料、计分、ZIP与班长目录整理
      views/                 # 原有任务页、FillAssistantView、LeaderAuditView
  backend/
    app/
      api/v1/                # 仅放 Blueprint 路由
      core/                  # 配置、异常、日志
      schemas/               # 请求解析与响应契约
      services/              # 生成、合并、上传和填写助手临时编排
      resources/templates/   # 版本化脱敏表1、表2、schema和manifest
    zongce_fill_table2/      # 已测试的表格领域核心
  tests/
    api/
    services/
    spreadsheet/
    fixtures/
  deploy/                    # nginx、systemd/容器、环境示例
  docs/
  README.md
```

## 依赖方向

`frontend` 只依赖 API 契约。API 路由依赖 schema 和服务；服务依赖表格核心和基础设施抽象。表格核心不得导入 Flask、请求对象、HTML 或 Vue 概念。`core` 可被所有后端层使用，但不得反向导入业务服务。

班长和辅导员共享合并实现；角色专用的文案、下载名称和未来策略检查放在核心之上。视图角色不是权限边界。

## 请求生命周期

1. 浏览器完成基础选择校验，并向版本化 API 提交 multipart 数据。
2. API 创建请求 ID，校验元数据与工作簿可读性，并为请求建立临时工作区；扫描PDF OCR创建最小权限的短期随机任务目录并立即返回任务ID。
3. 服务调用既有解析、完整性检查、填充或合并逻辑，不向核心暴露 Flask 对象。
4. 普通API先把结果读入有边界的内存响应，再退出 `TemporaryDirectory`；扫描PDF由worker完成后立即删除原上传，仅将安全结果保留到配置TTL。
5. 日志仅保存运维元数据和请求 ID，不保存工作簿行、学生身份或原始文件名。

## 迁移规则

- 先引入应用工厂和蓝图，再移动路由；`/healthz` 仅作为部署兼容别名保留到部署配置切换为 `/api/v1/health`。
- 以小型、可兼容测试的提交移动文件。移动时同步更新 `pyproject.toml`、导入、systemd、Nginx、测试和文档。
- 根目录旧入口不是永久别名。经过记录的弃用窗口后，仅保留包命令入口。
- 上传表格中的名称是数据，不是源码文件名。按 [AGENTS.md](AGENTS.md) 规范统一提交的源码/部署/测试名称，不改写用户上传文件名。

具体迁移清单和验收工作见 [TASKS.md](TASKS.md)。本文件描述终态，不要求在一次变更中进行大规模移动。
