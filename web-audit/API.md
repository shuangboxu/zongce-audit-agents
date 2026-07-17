# API 契约

## 范围与约定

本文是**目标 v1 契约**，不是当前 HTML 端点说明。生产环境浏览器调用统一使用 `/api/v1`；开发环境由 Vite 将 `/api` 代理至 Flask，生产环境由 Nginx 完成同样代理。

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

## 学生：生成个人表 2

### `POST /api/v1/student/table2`

表单字段：

| 字段 | 必填 | 规则 |
| --- | --- | --- |
| `table1_file` | 是 | 恰好一份可读取的 `.xlsx`、`.xlsm` 或 `.xls` 表 1 工作簿 |
| `template_file` | 否 | 可读取的表 2 模板；省略时使用配置的默认模板 |
| `accept_warnings` | 否 | 默认 `false`；仅在用户确认完整性警告后传 `true` |

没有阻断性警告或已确认警告时，返回 `200` 和生成的 XLSX 流。附带安全元数据响应头 `X-Workbook-Warning-Count`、`X-Generated-Record-Count`；不得将警告正文或个人信息放入响应头。

若表 1 完整性问题需要确认且 `accept_warnings` 为 false，返回 `409`，`code` 为 `TABLE1_WARNINGS_REQUIRE_CONFIRMATION`，并含 `details.warnings` 和 `details.can_continue: true`。客户端展示清单，只有明确确认后才能带相同上传重新提交，不能静默继续。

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
