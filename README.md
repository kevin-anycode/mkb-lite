# MKB Lite — 本地优先的 AI 文件助手（开源版）

MKB 是一个**完全在本机运行**的文件检索与问答工具：导入自己的文档，按内容搜索原文，
或直接提问并从资料里给出带出处的回答。所有解析、索引、向量检索和（可选）本地大模型
推理都在本机完成，不上传任何文件。

本仓库是 MKB 的**免费功能开源版**，使用 [Apache-2.0](LICENSE) 许可。

> **状态：免费功能的开源版。** 商业化模块（邮件助手、会议纪要、每日简报、局域网
> 协作、桌面宠物、授权商店）不在本仓库；完整拆分记录见
> [`docs/OPEN-SOURCE-SPLIT.md`](docs/OPEN-SOURCE-SPLIT.md)。

## 开源版包含什么

| 模块 | 说明 |
| --- | --- |
| 文件库 | 导入文件夹或文件，自动解析 PDF / Word / PPT / Excel / 文本 / 图片（OCR） |
| 搜索 | 按内容检索原文片段，显示文件位置，支持拼音与文件名过滤 |
| AI 问答 | 基于已导入资料回答，逐条给出引用出处；支持本地模型与自带 API Key 的云端模型 |
| 文档对比 / 查表格 / 重复文件 | 文档差异、表格自然语言查询、重复文件扫描 |
| 文件工具箱 | 批量重命名、格式转换等本机文件操作 |
| 收藏 / 保险箱 / 待办 / 工作日志 | 个人知识管理与本地加密文件柜 |

不包含（商业版功能，源码不在本仓库）：邮件助手、会议纪要、每日简报、局域网协作、
桌面宠物。开源版不设 AI 问答次数、文件工具次数与文件库数量限制。

## 运行要求

- Windows 10/11（主要目标平台；服务端部分代码可在 macOS/Linux 跑通，但未做完整验证）
- Python 3.12、[uv](https://docs.astral.sh/uv/)
- Node.js 20+、npm
- 可选：本地大模型（默认 Qwen3-4B-Instruct-2507 GGUF，约 2.8 GB），不装也能搜索原文

## 快速开始（开发模式）

```powershell
# 1) 后端依赖
uv sync

# 2) 启动本机服务（数据目录按需修改）
uv run mkb-service serve --data-root "$env:APPDATA\com.mkb.desktop" --host 127.0.0.1 --port 7490

# 3) 另开一个终端启动前端
cd apps/desktop
npm ci
$env:MKB_SERVICE_ORIGIN="http://127.0.0.1:7490"
npm run dev
```

浏览器打开 `http://127.0.0.1:1420`。首次启动会引导导入资料；也可以在
「设置 → 本机 AI」里安装本地模型。

前端只用浏览器也能跑：文件导入会自动换成浏览器文件选择器，文件夹监控仍由本机服务完成。

## 质量门槛

```powershell
# 后端
uv run ruff check src/mkb_core tests
uv run pytest tests/unit tests/integration/api

# 前端
cd apps/desktop
npm ci
npx tsc -b
npm run lint
npx vitest run
```

CI 配置见 `.github/workflows/ci.yml`；发布到 GitHub / Gitee 的步骤见
[`docs/PUBLISHING.md`](docs/PUBLISHING.md)。

## 模型与第三方组件

- 生成模型：[Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507)（Apache-2.0）
- 向量模型：[BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5)（MIT）
- 推理：[llama.cpp](https://github.com/ggml-org/llama.cpp)（MIT）
- 其他依赖见 [`NOTICE`](NOTICE)

模型权重不随仓库分发，由安装向导从模型仓库下载（支持断点续传与校验和）。

## 许可

代码使用 Apache License 2.0。`MKB` 名称、Logo 与桌面宠物美术资源不随代码授权。
