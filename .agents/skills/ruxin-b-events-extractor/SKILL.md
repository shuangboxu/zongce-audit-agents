---
name: ruxin-b-events-extractor
description: Extract and refresh the cached Tencent Docs workbook "睿信书院B类综测赛事名单" from https://docs.qq.com/sheet/DTU1ZVXpsTXZZSW9v. Use only when the user explicitly asks to fetch, refresh, update, or re-extract this event list; do not use implicitly during normal 综合测评审核 tasks because this source usually changes only once per semester and cached local files should be reused.
---

# 睿信书院B类赛事提取

## 使用原则

只有在用户明确要求“重新提取”“刷新”“从链接获取”“更新赛事名单”等操作时才使用本技能。常规综测审核任务应优先读取已经缓存到本地的赛事名单文件，不要自动访问腾讯文档。

## 快速执行

在项目根目录运行：

```powershell
python .agents\skills\ruxin-b-events-extractor\scripts\extract_ruxin_b_events.py --output "D:\MyProject\综测审核agents\睿信书院B类综测赛事名单"
```

默认会提取以下工作表：

- `000001`：固定赛事
- `000002`：动态赛事—竞赛
- `000003`：动态赛事—科创
- `000004`：计入C3文体加分
- `000005`：目前不加综测

## 输出文件

脚本会覆盖同名输出文件，并清理旧版脚本生成的分表 CSV。最终只保留以下核心输出：

- `睿信书院B类综测赛事名单.xlsx`：包含全部工作表。
- `睿信书院B类综测赛事名单.json`：结构化数据，适合程序读取。
- `manifest.json`：来源链接、提取时间、行列数等元数据。

## 实现要点

腾讯文档公开页面可匿名查看，但复制和导出权限可能关闭。脚本读取页面公开渲染所需的 `/dop-api/get/sheet` 数据接口，并还原其中的 `related_sheet` 字段：

1. base64 解码。
2. zlib 解压。
3. 按 protobuf wire format 解析单元格记录。
4. 还原行列文本、数字和空单元格。

如果腾讯文档前端协议变化，优先修改 `scripts/extract_ruxin_b_events.py`，不要把解析逻辑散落到综测审核主流程里。
