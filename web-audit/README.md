# web-audit

`web-audit` 是综合测评表格工具。当前实现能够解析表 1、检查完整性、生成个人表 2、合并表 2 文件；目标产品是面向学生、班长和辅导员的任务导向校园自助平台。

Vue 前端和 Flask v1 API 已实现。工作簿核心保留为独立 Python 包，浏览器只调用版本化 API。

## 当前本地运行

需要 Python 3.10+。

```powershell
pip install ".[test]"
cd frontend
npm install
npm run dev
```

另开终端启动 API：`web-audit`。Vite 会把 `/api` 请求代理到 `http://127.0.0.1:8000`。生产部署见 [docs/deployment/linux.md](docs/deployment/linux.md)。

## 目标用户流程

- **学生**：上传一份表 1，查看完整性警告后下载个人表 2。
- **班长**：上传本班同学的表 2，选择排序后下载班级汇总。
- **辅导员**：上传各班汇总表 2，下载多班级汇总。

三种页面是任务导航，不代表登录或授权。

## 工程文档

| 文档 | 用途 |
| --- | --- |
| [AGENTS.md](AGENTS.md) | agents 的规则、命名规范、界面约束与必读顺序 |
| [ROADMAP.md](ROADMAP.md) | 分阶段目标与明确排除的范围 |
| [TASKS.md](TASKS.md) | 实施待办与命名迁移清单 |
| [ARCHITECTURE.md](ARCHITECTURE.md) | 当前/目标边界与依赖方向 |
| [DATABASE.md](DATABASE.md) | 无状态存储、日志、隐私与留存策略 |
| [API.md](API.md) | 建议的 v1 JSON/上传/下载契约 |
| [CHANGELOG.md](CHANGELOG.md) | 已记录的项目变更 |
| [docs/frontend-design-spec.md](docs/frontend-design-spec.md) | 计划界面的视觉、交互、无障碍与动效规则 |
| [docs/migration-inventory.md](docs/migration-inventory.md) | 旧入口盘点和迁移决策 |

## 前端设计参考

涉及界面的 agents 必须遵循[项目级前端设计规范](docs/frontend-design-spec.md)，并使用本地 [Ant Design 设计规范快照](docs/reference/ant-design-spec/SOURCE.md)作为补充原则。快照来自上游 `ant-design/ant-design`，仅用于离线查阅与溯源，不会打包进应用，也不是组件依赖。产品视觉方向是克制、清晰的校园任务工作区，而不是通用卡片仪表盘。

## 数据安全

工作簿通常含有学生信息。不得将源表、生成文件、运行日志或真实环境变量提交到 Git；测试使用脱敏夹具。目标服务只在请求临时存储中处理上传，默认不得记录工作簿内容或学生身份。

## 验证

后端运行 `pytest -q`；前端运行 `npm run build && npm test`。两者都使用脱敏测试夹具。
