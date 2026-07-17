# 架构说明

## 当前状态

浏览器由 Vue 静态应用提供，Flask v1 API 只处理协议转换；服务层在唯一请求临时目录中调用已验证的 `zongce_fill_table2` 核心。`zongce_audit` 保持为独立 CLI 审核工具。

```text
浏览器 -> frontend（Vue） -> /api/v1 Flask Blueprint
                              -> services -> zongce_fill_table2
                              -> 每请求临时目录
```

公开 API 包含健康检查、学生生成、班长合并和辅导员合并；Nginx 提供前端静态文件，仅将 `/api` 代理到本机 Gunicorn。

## 目标状态

目标是在保留工作簿核心的前提下，分离浏览器体验、HTTP 传输、业务编排与基础设施。

```text
浏览器
  -> Nginx：Vue 静态资源
  -> /api -> Flask API v1
              -> schema/校验 -> 服务层 -> 表格核心
              -> 临时工作区 / 结构化运维日志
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
      views/                 # StudentView、LeaderView、CounselorView
  backend/
    app/
      api/v1/                # 仅放 Blueprint 路由
      core/                  # 配置、异常、日志
      schemas/               # 请求解析与响应契约
      services/              # 生成、合并、上传、使用统计服务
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
2. API 创建请求 ID，校验元数据与工作簿可读性，并为请求建立临时工作区。
3. 服务调用既有解析、完整性检查、填充或合并逻辑，不向核心暴露 Flask 对象。
4. API 返回约定的 JSON 或 XLSX 文件流，并始终清理临时文件。
5. 日志仅保存运维元数据和请求 ID，不保存工作簿行、学生身份或原始文件名。

## 迁移规则

- 先引入应用工厂和蓝图，再移动路由；`/healthz` 仅作为部署兼容别名保留到部署配置切换为 `/api/v1/health`。
- 以小型、可兼容测试的提交移动文件。移动时同步更新 `pyproject.toml`、导入、systemd、Nginx、测试和文档。
- 根目录旧入口不是永久别名。经过记录的弃用窗口后，仅保留包命令入口。
- 上传表格中的名称是数据，不是源码文件名。按 [AGENTS.md](AGENTS.md) 规范统一提交的源码/部署/测试名称，不改写用户上传文件名。

具体迁移清单和验收工作见 [TASKS.md](TASKS.md)。本文件描述终态，不要求在一次变更中进行大规模移动。
