# 任务清单

状态标记：`[x]` 已完成文档工作，`[ ]` 计划中，`[~]` 进行中。除非兼容性测试要求，否则重命名/删除必须与行为修改分开提交。

## 文档基线已完成

- [x] 创建项目入口、架构、API、数据与存储、路线图、任务、变更日志和 agent 指引。
- [x] 下载固定版本的 Ant Design `docs/spec` 本地快照，供 agents 参考；来源见 `docs/reference/ant-design-spec/SOURCE.md`。
- [x] 记录当前路由、部署配置、数据处理、目标边界与命名迁移计划。
- [x] 增加项目级前端设计规范，明确视觉、交互、无障碍和动效约束。

## 下一步：基线与盘点

- [x] 用脱敏、可提交的夹具和确定性断言替代依赖环境的冒烟测试。
- [x] 在移动或删除前，盘点 `main.py`、`main_fill_table2.py`、`main_web.py`、`README_DEPLOY_LINUX.md`、`README_FILL_TABLE2.md`、`服务器指南.docx`、`文件夹寻找表2.py` 的全部调用方。
- [x] 确认 `zongce_audit/` 与 `configs/` 是否仍有受支持的 CLI 使用者，并选择独立工具、迁移或废弃方案。
- [x] 增加运行数据、原始上传、生成输出和 `.env` 的忽略规则与 CI 检查。

## 后端工作

- [x] 创建 `backend/app` 工厂、v1 蓝图、服务、schema、核心配置和错误处理。
- [x] 校验后缀、大小、数量、空文件与 Excel 可读性。
- [x] 实现 [API.md](API.md) 契约、下载响应头、请求 ID 与隐私安全的结构化日志。
- [x] 增加服务层和 API 的成功、警告、校验失败及异常失败测试。
- [x] 验证新服务保持生成工作簿内容、合并行、排序和下载名称不变。

## 前端工作

- [x] 初始化 `frontend/`：Vue 3、Vite、TypeScript、Vue Router、lint 与测试。
- [x] 建立 `StudentView`、`LeaderView`、`CounselorView`，覆盖空态、选择、上传、处理中、警告、成功和失败状态。
- [x] 建立共享的 `AppShell`、上传/文件列表、问题清单、状态反馈和二进制下载工具。
- [x] 实现 GitHub Star CTA，并在所有引用覆盖后移除打赏界面。
- [x] 依据本地设计资料检查移动端、键盘、对比度、文案和减弱动画。

## 命名与文件系统迁移

本次文档任务不执行下列重命名。仅在引用关系明确、替换位置存在后实施。

| 当前路径/名称 | 目标路径/名称 | 动作与原因 |
| --- | --- | --- |
| `zongce_web/` | `backend/app/` | 用边界清晰的 API 应用替代单体服务端渲染层，并用测试保护行为。 |
| `zongce_fill_table2/` | `backend/zongce_fill_table2/` 或内部安装包 | 保持 Python `snake_case`；移动前先决定打包方式。 |
| `zongce_audit/`、`configs/` | 独立工具或 `backend/legacy_audit/` | 未决定 CLI 归属前不得删除。 |
| `main.py`、`main_fill_table2.py`、`main_web.py` | `pyproject.toml` 的包命令入口 | 仅在文档、服务单元和运维方均不再调用后删除。 |
| `README_DEPLOY_LINUX.md` | `docs/deployment/linux.md` | 去除全大写/下划线，将详细运维文档移出根目录。 |
| `README_FILL_TABLE2.md` | `docs/guides/fill-table2.md` | 使用有范围的全小写文档路径。 |
| `服务器指南.docx` | `docs/archive/server-guide.docx` 或替代 Markdown | 将历史二进制文档移出源码根目录；不得静默翻译或删除。 |
| `文件夹寻找表2.py` | `scripts/find-table2.py` 或删除 | 依赖盘点后使名称表达用途与脚本范围。 |
| `zongce_web/templates/`、`zongce_web/static/` | `frontend/src/`、`frontend/public/` | 仅迁移 Vue 客户端仍使用的资源；删除仅用于打赏的资源。 |
| `测试数据/`、`测试数据 - 全损数据/` | `tests/fixtures/valid/`、`tests/fixtures/invalid/` | 转为脱敏小写短横线夹具；原文件保持本地且忽略。 |
| `raw/`、`output/`、`runtime/` | 本地忽略运行目录或配置的外部路径 | 它们是运行数据，不是源码目录；不得原地改名用户上传。 |
| `deploy/nginx-zongce.conf`、`deploy/zongce-web.service` | `deploy/nginx.conf`、`deploy/web-audit.service` | 部署文件名匹配唯一服务，避免历史产品别名。 |

## 发布门槛

- [x] 全部表格核心和 API 测试使用脱敏夹具并通过。
- [x] 学生、班长、辅导员浏览器流程覆盖下载、警告确认和错误状态。
- [x] 不存在打赏路由、变量、图片、文案或文档引用。
- [x] 不跟踪真实表格、含个人信息日志、生成输出或真实环境文件。
- [x] README、部署指南、迁移说明和变更日志与发布结构一致。
