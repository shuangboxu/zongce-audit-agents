# web-audit Agent 工作约定

本文件是 agents 修改本仓库前必须阅读的工作约定。

## 产品边界

`web-audit` 是面向综合测评表格的校园自助工具。目标产品提供三个公开任务入口：

- 学生：将一份表 1 生成个人表 2；
- 班长：合并本班学生的表 2；
- 辅导员：合并多个班级的表 2。

页面角色只是产品导航，不是权限控制。不得暗示通过页面地址即可实现访问控制；认证必须作为独立任务决策。

## 必读顺序

1. [README.md](README.md)：产品入口与现状。
2. [ARCHITECTURE.md](ARCHITECTURE.md)、[API.md](API.md)、[DATABASE.md](DATABASE.md)：边界与契约。
3. [TASKS.md](TASKS.md)、[ROADMAP.md](ROADMAP.md)：任务选择与实施顺序。
4. 涉及界面时，先读[项目级前端设计规范](docs/frontend-design-spec.md)，再读[Ant Design 本地参考说明](docs/reference/ant-design-spec/SOURCE.md)及对应的 `*.zh-CN.md` 页面。该参考资料仅供 agents 离线查阅，不是运行依赖，也不要求复制 Ant Design 默认视觉。

## 不可违反的实现规则

- 重构不得改变已验证的 Excel 输出。修改解析、完整性检查、模板写入、合并、排序或下载命名之前，必须补充或更新回归测试。
- HTTP 路由只负责校验与协议转换；服务层负责业务编排；表格核心包负责工作簿逻辑。
- 新 API 的非文件结果统一返回 JSON，成功下载才返回文件流；不得在 API 中恢复服务端渲染的错误 HTML。
- 上传文件和工作簿均为敏感数据。每个请求使用独立临时目录并自动清理；默认日志不得记录表格内容、姓名、学号或原始完整文件名。
- 不得提交 `raw/`、`output/`、`runtime/`、虚拟环境、真实 `.env` 或含个人信息的表格。测试仅使用 `tests/fixtures/` 下的脱敏样本。
- 不得因为已有替代物就删除旧入口、模板、资源或 CLI。必须先更新引用、部署文件和测试，再以单独可审查的任务删除。
- 未经批准，不得实现登录、持久化学生数据库或跨班审核规则。

## 命名与位置规范

名称要同时表达职责与技术边界。

| 范围 | 规则 | 示例 |
| --- | --- | --- |
| Python 包/模块 | 全小写 `snake_case` | `table2_merge_service.py`、`upload_validation.py` |
| Python 类 | `PascalCase`；函数/变量为 `snake_case` | `Table2MergeService`、`create_app` |
| Vue 组件/视图 | `PascalCase.vue` | `FileUpload.vue`、`StudentView.vue` |
| TypeScript 工具/API 文件 | 小写 `kebab-case.ts` | `table2-api.ts`、`download-file.ts` |
| URL 与 JSON 字段 | 路径小写短横线；字段 `snake_case` | `/api/v1/student/table2`、`table1_file` |
| CSS 类/token | 小写 `kebab-case` | `.task-workspace`、`--color-action-primary` |
| 文档与部署文件 | 小写短横线路径/文件名；约定根文件除外 | `docs/deployment/linux.md`、`deploy/nginx.conf` |
| 测试与夹具 | 描述性小写短横线，且不含个人信息 | `valid-table1.xlsx`、`missing-student-id.xlsx` |

根目录约定文件 `README.md`、`AGENTS.md`、`ROADMAP.md`、`TASKS.md`、`ARCHITECTURE.md`、`DATABASE.md`、`API.md`、`CHANGELOG.md` 是有意保留的大写例外。用户上传表格可以在本地忽略目录中保留原文件名，但不得成为源码标识符或提交的测试夹具。

## 界面约束

视觉目标是克制、可靠的校园事务工具：浅暖白背景、蓝灰文字、一种蓝绿色主操作色，以清晰任务流程取代后台卡片堆砌。优先使用层级、对齐、邻近、可读文案和无障碍反馈。遵循 `prefers-reduced-motion`，动画必须短促且表达状态。

可选择性使用 Element Plus 提供的无障碍基础能力，但布局、间距、排版、颜色 token 和任务语言必须由产品自行设计，不能直接套用组件库默认页面。

## 完成定义

代码任务只有在契约、测试、文档与部署影响同时更新后才算完成。交付时说明执行命令、测试结果、兼容性决定及延期迁移项。保持改动聚焦；除非回归测试确有需要，不得把纯重命名和未审查的行为修改混在同一变更中。
