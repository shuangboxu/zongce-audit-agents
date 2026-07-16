# 综测审核项目

北京理工大学睿信书院综合测评的两套工具：一套由大模型辅助审核材料，另一套可直接部署为网页应用。

## 项目结构

- `ai-audit/`：大模型审核 Agents、赛事名单与部署配置。
- `web-audit/`：表 1 / 表 2 核验、表 2 自动生成和 Flask 网页应用。

## 快速开始

进入需要使用的目录，安装依赖后按该目录 README 运行：

```powershell
cd ai-audit   # 或 cd web-audit
pip install -r requirements.txt
```

详细用法和部署说明见各模块内的 README。
