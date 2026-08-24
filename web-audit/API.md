# API 契约

## 范围与约定

本文记录当前 v1 JSON、上传和下载契约。生产环境浏览器调用统一使用 `/api/v1`；开发环境由 Vite 将 `/api` 代理至 Flask，生产环境由 Nginx 完成同样代理。

- 请求与错误 JSON 使用 UTF-8，字段为 `snake_case`。
- 上传操作使用 `multipart/form-data`，文件字段见各端点说明。
- 每个响应携带 `X-Request-Id`；客户端可提供经校验的请求 ID，或由服务器创建。
- 成功工作簿操作返回带 `Content-Disposition: attachment; filename*=UTF-8''...` 的 XLSX 流。
- 上传/下载和错误响应必须设置 `Cache-Control: no-store`。
- API 路径为小写短横线形式，不得在 URL 暴露内部 Python 模块名。

## 健康检查

### `GET /api/v1/health`

当进程可服务请求时返回 `200`：

```json
{"status":"ok","time":"2026-07-17T15:00:45+08:00","request_id":"req_..."}
```

`GET /healthz` 可暂时作为部署兼容别名，但不是前端长期契约。

## 综测表格填写助手

助手入口为 `/student/fill`。填写项目和证明材料长期保存在用户选择的本地目录。除用户明确触发的扫描PDF OCR短期任务外，以下接口均为无会话请求；服务器不会提供草稿恢复或长期下载链接。

### 版本化资源

| 端点 | 返回 |
| --- | --- |
| `GET /api/v1/assistant/manifest` | 模板、schema、规则版本和SHA-256，以及本地保存/临时处理边界 |
| `GET /api/v1/assistant/schema` | `profile_fields` 个人信息控件类型/合法选项、七类填写区域、容量、分数规则；统计学期和年级分别从默认表1 `M2`/`C3` 下拉动态提取，班级/辅导员规则从版本化表2提取 |
| `GET /api/v1/assistant/events?limit=5000&q=...` | B类、C3和不加综测赛事目录；不接收学生信息 |
| `GET /api/v1/assistant/templates/{table1\|table2}` | 脱敏默认 `.xlsx` 模板 |
| `GET /api/v1/assistant/attachments/event-score-proof` | 下载版本化的“附件：赛事综测加分证明.docx”；不接收学生数据 |

### 证明材料姓名/学号定位

| 端点 | 用途 |
| --- | --- |
| `POST /api/v1/assistant/proofs/locate-image` | 对 JPG/PNG/WebP 图片执行中英文OCR，分别以完整姓名和完整学号返回归一化候选方框；学号不做相似匹配。 |
| `POST /api/v1/assistant/proofs/analyze-document` | 对文字型 PDF 直接搜索文字层；Word、Excel 临时转为 PDF 后使用相同流程。扫描PDF返回页数、OCR是否可用及单次页数上限，不自动OCR。 |
| `POST /api/v1/assistant/proofs/ocr-document` | 用户为扫描PDF选择起始页和页数后创建短期OCR任务，返回 `202`、任务ID、排队位置和状态地址。 |
| `GET /api/v1/assistant/proofs/ocr-jobs/{id}` | 返回 `queued`、`running`、`completed`、`failed` 或 `cancelled`，以及安全进度；完成时返回候选局部截图和方框。 |
| `DELETE /api/v1/assistant/proofs/ocr-jobs/{id}` | 取消等待或运行中的OCR任务；等待中的原PDF立即删除，运行中的任务在页间停止。 |

同步定位端点的表单字段均为 `proof_file`、`name` 和 `student_id`；姓名、学号至少一项有效。扫描PDF OCR另接收 `start_page` 和 `page_count`，页数不能超过部署配置。响应只包含 `target`、`box`、可选置信度/页码和局部截图，不返回全文OCR结果。同步文件在单请求随机临时目录中处理并在响应前删除；扫描PDF使用随机短期任务目录，原PDF在完成、失败或取消后立即删除，结果按TTL清理。图片方框由浏览器端经用户确认后烘焙并覆盖本地原图；Word、Excel、PDF原文件不修改，生成的带框 PNG 作为新材料保存。

扫描PDF任务由独立worker处理。`HEAVY_JOB_CONCURRENCY=auto` 时，worker从Linux cgroup/系统读取有效CPU、可用内存和一分钟负载，每启动一项后重新计算是否领取下一项；并发数量不写死。资源不足时任务保持排队，队列达到动态或人工配置上限时返回 `429 OCR_QUEUE_FULL`。

### `POST /api/v1/assistant/templates/validate`

表单字段为 `kind=table1|table2` 和 `template_file`。只接受 `.xlsx`。成功返回SHA-256及安全映射预览，包括工作表、分类容量、数据起始行、公式数、合并区域数、命名区域数和下拉规则数；不返回单元格内容。缺少标题、分类区域、公式、下拉、命名区域或表2第4行C项总分公式时，返回逐项的 `ASSISTANT_TEMPLATE_INVALID`。上传副本在响应前清理。

### `POST /api/v1/assistant/templates/inspect-set`

表单字段 `table1_template` 和 `table2_template` 必须同时提供 `.xlsx`。服务在同一随机临时目录中检查两表结构，从表1 `M2`/`C3` 下拉返回统计学期和年级，并从表2返回班级/辅导员联动规则、两份哈希和映射摘要。响应含 `retention=deleted`，不创建服务器会话或缓存模板。

### `POST /api/v1/assistant/generate`

表单字段：

| 字段 | 必填 | 规则 |
| --- | --- | --- |
| `project` | 是 | 不超过2 MB的结构化项目JSON，包含 `schema_version`、学生信息、七类项目及 `preview_scores` |
| `table1_template` | 否 | 本次请求使用的兼容 `.xlsx` 表1模板 |
| `table2_template` | 否 | 本次请求使用的兼容 `.xlsx` 表2模板 |

服务器重新校验所有下拉、年月、数字范围、容量和必填项，并独立复算 `b1_total`、`b2_total`、`b_total`、`c1_total` 至 `c_total`。与浏览器 `preview_scores` 相差超过0.01时返回 `409 ASSISTANT_SCORE_MISMATCH`，不生成文件。不加综测且保留为本地草稿的项目带 `excluded_from_scoring=true`，不会写入工作簿。表1保存后会在隔离的 LibreOffice 临时配置中重新计算公式并写入缓存；重算不可用时返回 `503 FORMULA_RECALC_UNAVAILABLE`，不会交付缓存为空的工作簿。

本地项目中的B2可使用 `linked_b1_id`、`b1_resolution` 和 `reuse_linked_b1_proofs` 记录B1对应关系、往年计入例外与材料复用偏好。服务器不持久化项目或学生状态；生成表1时会把赛事身份、B1/B2记录编号、关联组及往年计分处理写入受保护的中文结构化单元格批注，供班长审核精确还原。

本地项目中的C3记录也可保存 `catalog_event_id`、`catalog_event_name`、`event_match_status` 和本地 `catalog_review` 决定。C3目录只是辅助规范名单，未关联目录不构成生成错误；已关联的C3身份会写入名称单元格批注，审核接口返回对应名单名称、表1填写名称和名单版本。C3转为B1/B2后仍使用B类原有校验契约。

成功返回只含两份工作簿的ZIP，下载名为 `{姓名}+{学号}.zip`；响应含 `X-Table1-Name`、`X-Table2-Name` 和 `X-Temporary-Retention: deleted`。前端在支持目录写入时把两份工作簿保存到本地，再以流式方式加入平铺的“证明材料”生成最终ZIP；证明材料不会随本接口上传。

### `POST /api/v1/assistant/audit`

表单字段 `archives` 接收一份或多份学生ZIP。默认 `scope=student`，要求个人包同时包含表1和表2；标准整班包中的个人提交由辅导员工作区使用 `scope=counselor` 解析，此时个人表2可省略，并可同时提供整班 `class_table2`，按学号从班级表2回填辅导员。服务端在独立临时目录内检查ZIP路径安全、压缩展开大小、ZIP/工作簿命名、模板结构、表1/表2信息与分数一致性、证明材料平铺命名、重复/断号/孤儿/缺失和异常扩展名。成功JSON的每份结果包含：

- `status`、有边界的 `issues` 和文件数量；
- 本次主动上传ZIP内解析出的学生信息与分类汇总；
- `items`：按表1项目返回字段标签/值、证明前缀及对应材料名，供班长在本地并排预览；
- `proof_files`：ZIP内材料成员名。

浏览器在本地解包材料用于图片/PDF预览，服务器仅临时解析Excel；审核决定和备注会自动写入班长选择的 `.zc-audit` 工作区，不会发往服务器。反馈CSV和审核JSON只是交付/备份格式，不承担主要持久化。响应中的 `retention` 明确说明临时文件已清理。

当前审核响应同时返回 `source_kind=assistant_standard|ordinary`、`source_version`、提交/文件SHA-256及每条记录的 `record_id`、`source_confidence`、`fingerprint`。只有工作簿级助手标记有效且所有已填写记录都带合法稳定ID时才属于 `assistant_standard`；不满足完整标准的文件统一按普通表格保守解析，不设置助手旧版本分支。

审核响应顶层固定返回 `contract_version: 2`。前端发现版本缺失或不一致时必须停止写入本地快照并提示重启后端，不能把缺少记录ID或文件哈希的旧响应保存成审核索引。

`/leader/audit` 的长期审核工作区完全由浏览器写入班长选择的本地目录。服务器不接收审核决定或历史版本。浏览器按学生提交变化调用本端点，把结构化结果和本地文件哈希组合成版本快照；未变化且已通过的稳定记录继承审核状态，修改、新增、删除和表2单独变化进入复审。普通表格出现多个同等相似的上一版候选时由班长确认对应关系；无法自动对应的证明材料可只在审核元数据中手工关联。

## 学生：生成个人表 2

### `POST /api/v1/student/table2`

表单字段：

| 字段 | 必填 | 规则 |
| --- | --- | --- |
| `table1_file` | 是 | 恰好一份可读取的 `.xlsx`、`.xlsm` 或 `.xls` 表 1 工作簿 |
| `template_file` | 否 | 可读取的表 2 模板；省略时使用配置的默认模板 |
| `accept_warnings` | 否 | 默认 `false`；仅在用户确认完整性警告后传 `true` |

没有阻断性警告或已确认警告时，返回 `200` 和生成的 XLSX 流。附带安全元数据响应头 `X-Workbook-Warning-Count`、`X-Generated-Record-Count`；不得将警告正文或个人信息放入响应头。

个人表2下载名使用 `{姓名}{年级}表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx`。

若表 1 完整性问题需要确认且 `accept_warnings` 为 false，返回 `409`，`code` 为 `TABLE1_WARNINGS_REQUIRE_CONFIRMATION`，并含 `details.warnings` 和 `details.can_continue: true`。客户端展示清单，只有明确确认后才能带相同上传重新提交，不能静默继续。

### 表1在线修复会话

`.xlsx` 学生文件优先使用短期修复会话；旧 `POST /student/table2` 保留为 `.xlsm`/`.xls` 及兼容客户端入口。

| 端点 | 用途 |
| --- | --- |
| `POST /api/v1/student/repair-sessions` | 上传表1和可选表2模板，返回带单元格坐标、表1行预览和编辑约束的问题列表 |
| `GET /api/v1/student/repair-sessions/{id}` | 恢复未过期会话的处理进度 |
| `PATCH /api/v1/student/repair-sessions/{id}/issues/{issue_id}` | 使用 `set`、`skip` 或 `unskip` 处理单个问题 |
| `GET /api/v1/student/repair-sessions/{id}/events/search?q=...` | 搜索内置赛事名单，返回 B 类、C3 与“不加综测”候选项 |
| `GET /api/v1/student/repair-sessions/{id}/events/{event_item_id}/c3-conversion?selected_event_id=...` | 获取 C3 可用行、原表编辑约束和迁移预填值 |
| `GET /api/v1/student/repair-sessions/{id}/events/{event_item_id}/b1-participation?selected_event_id=...` | 获取 B2 孤儿赛事可补录的 B1 空行、预填值和编辑约束 |
| `PATCH /api/v1/student/repair-sessions/{id}/events/{event_item_id}` | 使用 `keep`、`normalize`、`move_to_c3` 或 `delete` 处理一项赛事 |
| `POST /api/v1/student/repair-sessions/{id}/events/skip` | 跳过剩余赛事名称与字段核对，不修改工作簿 |
| `PATCH /api/v1/student/repair-sessions/{id}/event-checks/{issue_id}` | 修改或保留 B1 竞赛类型/B2 赛事级别 |
| `POST /api/v1/student/repair-sessions/{id}/undo` | 撤销最近一次在线校对操作 |
| `POST /api/v1/student/repair-sessions/{id}/finalize` | 二次校验、重新计算表1公式并生成最终表2 |
| `GET /api/v1/student/repair-sessions/{id}/files/table1` | 下载修复后的表1 |
| `GET /api/v1/student/repair-sessions/{id}/files/table2` | 下载最终表2 |
| `GET /api/v1/student/repair-sessions/{id}/files/all` | 下载包含两份文件的 ZIP |

普通及 Excel `x14:dataValidations` 扩展格式的下拉单元格，其修改值都必须属于原表1选项；客户端只提交问题/赛事标识和值，单元格坐标、可清理列与校验规则始终由服务端决定。会话默认一小时过期。

会话依次处于 `repair_fields`、`normalize_event_names`、`review_event_fields`、`ready_to_finalize`、`ready`。精确命中的 B 类名称不再询问改名，但仍核对 B1 类型及具备单一明确规则的 B2 级别；用户保留自定义名称后，该项不参与后续核对。`normalize` 可在 `selected_event_id` 之外携带不超过 200 个字符的兼容字段 `custom_name`，也可使用 `location_names` 按当前赛事组中的 C 列坐标分别提交写入名称；坐标集合必须与服务端返回的赛事位置完全一致。表1写入的是逐行显示名称，但后续类型与级别仍按用户明确选择的名单赛事核查。名单中以分号明确列出的系列子赛事拆为独立标准名称，并继承公共前缀和原名单规则。名称略有差异但指向同一名单赛事的 B1/B2 会在同一规范化卡片中确认，用户也可选择分别规范名称。同一标准赛事允许包含不同级别或多个项目产生的多条独立 B1/B2 计分记录；逐行名称建议会保留可识别的级别，无法可靠拆分的项目、赛道或组别名称保留原文，不合并、删除或覆盖各行的其他字段与公式。仅出现在 B2 的赛事必须在同一卡片中选择补录 B1、关联已有 B1、声明往年已计分或保持现状；补录只写入 B1 的 C、E、G、I、L 输入字段并保留公式。C3 迁移仅写入 C、E、F、H、L 输入字段，保留 G、J、K、M、N 公式；同一赛事的 B1/B2 只确认一次并作为一个事务同时处理，失败时工作副本不变。

原始上传保存为会话内不可变副本，所有修改发生在工作副本。没有发生实际工作簿修改时，前端仍只展示表2下载；发生任何修改后才展示修复后表1、表2和 ZIP。

修复会话的表1、表2和 ZIP 下载名分别使用：

- `{姓名}{年级}表1：北京理工大学睿信书院综合测评表.xlsx`
- `{姓名}{年级}表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx`
- `{姓名}+{学号}.zip`

ZIP 内两份工作簿沿用上述表1、表2名称。在线校对预览中的年月字段统一显示为 `YYYY-MM`。

## 班长：合并班级表 2

### `POST /api/v1/leader/table2-merge`

表单字段：

| 字段 | 必填 | 规则 |
| --- | --- | --- |
| `table2_files` | 是 | 一份或多份可读取的表 2 工作簿 |
| `sort_by` | 否 | `keep`（默认）、`name_pinyin`、`student_id`、`class_name`、`major`、`b_total`、`c_total` |

返回 `200`、合并后的 XLSX 流及 `X-Merged-Record-Count`。下载名应表达“班级表 2 汇总”。

## 辅导员：合并班级汇总表 2

### `POST /api/v1/counselor/table2-merge`

字段和排序行为与班长端点相同。下载名和前端文案应表达“多班级/辅导员汇总”。本版本不承诺重复学生检测、班级身份校验或跨班统计检查。

## 辅导员：裁决后公示表 2

### `POST /api/v1/counselor/publication`

请求为 JSON，`schema_version=1`，可选 `sort_by` 与普通表2合并接口一致，支持 `keep`、`name_pinyin`、`student_id`、`class_name`、`major`、`b_total`、`c_total`；未提供时保持原有模板排序。`students` 中每项包含审核解析器返回的单学生 `result` 和该学生的结构化 `adjudications`。基本信息使用 `source_record_id=profile`：`accept` 保留原值，`amend` 携带字段补丁并直接形成最终结果，不要求 `appeal_policy`；旧工作区中的基本信息退回裁决仍兼容读取。待审核记录按学生原记录导出；待申诉的普通记录 `amend`、`exclude` 按当前辅导员裁决导出，`return_for_appeal` 在学生未重交时按放弃申诉、沿用原记录处理。重复学号按基本信息修正后的有效学号检查并返回 `409 DUPLICATE_STUDENT`。

服务按当前助手 schema 重新校验和计分，正式 XLSX 保留未改记录；修改/排除记录显示红色删除线、红色新值和红色原因，受影响分类及 B/C 总分使用红色字体。多个统计学期或年级按工作表分组，不额外生成说明页。响应头 `X-Generated-Record-Count` 给出学生数；生成只使用请求级临时目录，不保存学生、裁决或工作簿。

## 错误响应

所有非文件错误统一为：

```json
{
  "code": "INVALID_UPLOAD",
  "message": "上传文件不符合要求。",
  "details": {
    "field": "table1_file",
    "reason": "unsupported_extension"
  },
  "request_id": "req_01..."
}
```

`message` 默认对用户可读并使用中文。`details` 是有边界的安全对象，不能回显单元格、服务器路径、堆栈或敏感文件名。常用状态/代码如下：

| 状态 | 代码 | 含义 |
| --- | --- | --- |
| 400 | `INVALID_REQUEST` | 缺少字段或值非法，例如未知排序方式 |
| 413 | `UPLOAD_TOO_LARGE` | 请求或文件超过配置限制 |
| 415 | `UNSUPPORTED_FILE_TYPE` | 后缀或检测到的工作簿类型不受支持 |
| 422 | `INVALID_WORKBOOK` | Excel 不可读或缺少兼容的工作表结构 |
| 409 | `TABLE1_WARNINGS_REQUIRE_CONFIRMATION` | 用户可查看警告后明确继续 |
| 429 | `RATE_LIMITED` | 调用方应按给出的等待时间重试 |
| 500 | `INTERNAL_ERROR` | 意外但安全的失败；仅对外暴露请求 ID |

## 兼容性与实现说明

当前服务端渲染端点（`/generate`、`/merge-table2`）会返回 HTML 或文件，并使用 `table1_files` 等复数表单字段；它们是旧行为，不是 v1 契约。迁移期可存在兼容适配器，但 Vue 客户端只能调用 v1 端点。契约测试必须断言状态码、内容类型、请求 ID、安全错误、附件命名、警告确认、排序校验和二进制下载行为。
