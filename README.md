# MKB · 本地 AI 文件助手

<div align="center">

<img src="./assets/readme/hero.png" width="100%" alt="MKB 本地 AI 文件助手：数据不出本机的 AI 文件管家 —— 左侧是 Ctrl+Alt+K 秒搜 11 万个本机文件的搜索窗，右侧小海豹头顶弹出待办提醒卡">

**一只住在桌面右下角的宠物 + 一个断网也能用的本地 AI 文件管家**

![Windows 10/11](https://img.shields.io/badge/Windows-10%2F11-blue) ![本地运行](https://img.shields.io/badge/AI-本地运行-green) ![数据不出机](https://img.shields.io/badge/数据-不出本机-green) ![开源](https://img.shields.io/badge/开源免费版-Apache--2.0-blue) ![版本](https://img.shields.io/badge/版本-0.1.2-orange)

[下载安装](#安装) · [功能速览](#六大能力) · [隐私设计](#数据私有默认不出本机) · [宠物](#宠物头顶提醒与衣柜) · [关于本仓库](#关于本仓库)

</div>

---

## 这是什么

MKB 把你电脑里的文件变成**可搜索、可问答的知识库**：秒级搜到文件并直达位置，
导入文档就能向本地大模型提问——**搜索、问答、语义索引全部在本机完成，断网照常用**。

它还顺手把「办公桌面」配齐了：邮件/会议待办自动整理、宠物头顶提醒、
局域网聊天传文件、弹幕、划词搜索、工作日志……而这一切都由右下角那只
**会撒娇、会送每日一句的小海豹**陪你一起完成。

> **关于本仓库**：这里是 MKB **免费功能的开源实现**（Apache-2.0）。
> README 展示的是 MKB 完整产品形态；邮件助手、会议纪要、每日简报、局域网协作、
> 桌面宠物等商业模块的源码不在本仓库，完整安装包由官方渠道发布。
> 开源版不限制 AI 问答次数、文件工具次数与文件库数量。

## 六大能力

<img src="./assets/readme/capabilities.png" width="100%" alt="六大能力：秒级文件搜索、本地大模型问答、邮件/会议待办、宠物头顶提醒、局域网聊天传文件、办公工具箱">

### 🔍 秒级查询，一键直达文件位置

任意界面按 `Ctrl+Alt+K` 弹出快速搜索小窗，文件名**输入即出结果**；
支持拼音搜索与所在文件夹过滤，回车**直接打开文件所在位置**。
截图里本机索引 **111,245 个文件**，搜索无感等待：

<p align="center">
  <img src="./assets/readme/shots/search.png" width="88%" alt="搜索页：111,245 个本机文件即搜即开，支持拼音与所在文件夹过滤">
</p>

### 🤖 本地大模型，数据私有化管理

内置 **Qwen3-4B 问答模型 + BGE 向量检索模型**（随安装包附带，无需联网下载），
文档导入后即可 RAG 问答、跨库检索、查表格、生成会议纪要。
服务只监听 `127.0.0.1`，**不配置云端 API 时，数据没有任何离开这台电脑的通路**：

<img src="./assets/readme/privacy.png" width="100%" alt="数据私有闭环：云端 API 默认断开，模型与索引全部在本机；局域网聊天是独立开关">

### 💬 AI 问答：答案对得上原文出处

问「公司年假政策是什么」，MKB 检索导入的文档生成回答，并**附上引用段落编号和文件位置**——
每个答案都能对上原文出处，不凭空编造；可跨多个文件库勾选回答范围，一键收藏常用答案：

<p align="center">
  <img src="./assets/readme/shots/ask.png" width="88%" alt="AI 问答：回答附引用段落编号与文件位置，答案可对上原文出处">
</p>

### 🐾 宠物头顶提醒 —— 会撒娇的待办管家

待办到点时，宠物**先转身晃头，再从头顶弹出提醒卡**；平时自在待着，
隔一会儿跳一次、送上每日一句，鼠标碰到会撒娇求摸头。
托盘图标同步闪烁（QQ 式），悬停弹出浪花待办卡，点条目直达对应页面：

<p align="center">
  <img src="./assets/readme/pet-reminder.gif" width="46%" alt="循环动画：小海豹待机 → 转身晃头 → 头顶弹出待办提醒卡 → 收起">
</p>

<img src="./assets/readme/wardrobe.png" width="100%" alt="宠物衣柜：15 款桌面宠物真实立绘，海豚免费，其余为 Pro 宠物（14 天试用期内全部开放）">

<details>
<summary>📖 更多宠物日常（托盘待办卡 · 每日一句 · 换装即生效）</summary>

<p align="center">
  <img src="./assets/readme/shots/pet.png" width="30%" alt="桌面宠物小海豹">
  &nbsp;&nbsp;
  <img src="./assets/readme/shots/pet-switch.png" width="30%" alt="宠物每日一句气泡：今天，愿你有一次被理解的时刻">
  &nbsp;&nbsp;
  <img src="./assets/readme/shots/tray-card.png" width="30%" alt="托盘悬停浪花待办卡">
</p>

</details>

### 💬 局域网聊天 · 弹幕 · 传文件

参考 LocalSend 的发现协议，**同一局域网的同事自动出现**：
群聊/单聊、文件互传（高风险文件需手动确认）、消息**弹幕横穿屏幕**。
聊天在独立窗口，不打断手头工作：

<p align="center">
  <img src="./assets/readme/shots/chat.png" width="88%" alt="局域网聊天窗口：同事自动发现、文件互传已完成卡片、弹幕开关">
</p>

### 🗂 一站式办公桌面

今日总览聚合邮件待办、会议纪要、等你回复、定时提醒；
`Alt+Q` 划词搜索、重复文件清理、OCR 文字提取、工作日志、收藏与保险箱：

<p align="center">
  <img src="./assets/readme/shots/home.png" width="88%" alt="MKB 今日总览：待办、等你回复、AI 准备、收藏">
</p>

## 功能模块

| 模块 | 说明 | 本仓库 |
|---|---|:---:|
| 🔍 搜索 | 本机文件索引秒搜即开 + 文件库语义搜索，拼音/文件夹过滤，直达文件位置 | ✅ |
| 🤖 AI 问答 | 内置 Qwen3-4B 本地 RAG 问答；可选云端模型优先，失败自动回落本机 | ✅ |
| 📚 文件库 | 文档导入、跨库检索、原文定位 | ✅ |
| 🧰 工具箱 | 文档对比、查表格、重复文件、OCR 文字提取、工作日志 | ✅ |
| ⭐ 收藏 / 🔐 保险箱 | 重要内容星标收藏；敏感文档加密存放 | ✅ |
| 📧 邮件 | 邮件待办自动提取、等你回复追踪 | — |
| 📅 会议纪要 | 粘贴转写文本，一键生成纪要与待办 | — |
| 💬 局域网 | 设备自动发现、群聊单聊、文件互传、消息弹幕 | — |
| 🐾 桌面宠物 | 15 款造型、每日一句、头顶待办提醒、托盘联动换装 | — |

## 安装

> 系统要求：Windows 10 / 11（x64）

### 完整版（官方安装包）

1. 下载安装包（内置模型版，开箱即用）：
   - **`MKB-0.1.2-full-setup.exe`（约 2.9 GB）**：内置完整本地模型
     （问答模型 **Qwen3-4B-Instruct-2507** + 搜索向量模型 **BGE-small-zh-v1.5**，
     全部在本机运行，不联网），安装完成后开箱即用；
   - 免安装绿色版：解压 `MKB-0.1.2-full.zip` 后运行目录内启动脚本（同样内置模型）。
2. 双击安装，完成后桌面出现 **MKB** 快捷方式；
3. 双击快捷方式，启动器会拉起本地服务（端口 `7490`，仅本机监听）并打开应用窗口。

> 安装包由官方渠道发布，不在本仓库；本仓库提供的是免费功能的源码实现。

### 扫码加入 QQ 群，获取完整安装文件

<p align="center">
  <img src="./assets/readme/qq-group.png" width="260" alt="扫码加入 MKB QQ 群，获取完整安装包（内置本地模型）">
</p>

<p align="center">
  <strong>扫码加入 QQ 群，获取完整安装文件</strong><br>
  <small>群文件内含 <code>MKB-0.1.2-full-setup.exe</code>（内置模型）与免安装绿色版压缩包。</small>
</p>

桌面托盘区会出现 MKB 图标：**左键**打开主窗口（有待办时直达待办卡）、**右键**打开菜单
（快速搜索 / 设置 / 待办提醒 / 局域网聊天 / 显示桌面宠物 / 退出）。

卸载：安装目录内「卸载 MKB」，或「设置 → 应用 → 安装的应用」里卸载，会一并清理右键菜单与托盘。

### 从源码运行（本仓库）

```powershell
# 后端依赖
uv sync

# 启动本机服务（数据目录按需修改）
uv run mkb-service serve --data-root "$env:APPDATA\com.mkb.desktop" --host 127.0.0.1 --port 7490

# 另开终端：前端
cd apps/desktop
npm ci
$env:MKB_SERVICE_ORIGIN="http://127.0.0.1:7490"
npm run dev
```

浏览器打开 `http://127.0.0.1:1420`。首次启动会引导导入资料，
也可以在「设置 → 本机 AI」里安装本地模型。前端只用浏览器也能跑：
文件导入会自动换成浏览器文件选择器，文件夹监控仍由本机服务完成。

### 打包成单个 exe（本仓库源码）

```powershell
# 构建前端 + PyInstaller 单文件，输出 dist\lite\mkb-lite.exe（约 135 MB，不含模型）
powershell -ExecutionPolicy Bypass -File scripts\build_lite_exe.ps1

# 运行
dist\lite\mkb-lite.exe serve --data-root "$env:APPDATA\com.mkb.desktop" --host 127.0.0.1 --port 7490
```

模型不随 exe 打包，可在应用内「设置 → 本机 AI」安装，或用 `MKB_MODEL_BUNDLE`
指向已准备好的模型目录。音频转写需要额外安装 `faster-whisper`（默认不装，
未安装时该操作会给出明确错误）。

## 数据私有：默认不出本机

- 服务仅监听 `127.0.0.1`，由应用内部 token 授权访问，不暴露到局域网（聊天功能单独开关）；
- 模型与索引全部存放在本机数据目录；文档内容默认不出本机，**断网照常搜索问答**；
- 只有**主动**配置云端模型 API 后，「AI 问答」的问题与检索片段才会发送给你选择的服务商，且失败自动回落本机；
- 高风险文件（.exe/.bat/.ps1 等、单个 > 2GB）的局域网传输默认需要手动确认（完整版功能）。

## 授权

完整产品提供以下版本；**本仓库实现免费版能力，使用源码不需要授权**：

| 版本 | 价格 | 能力 |
|---|---|---|
| 免费版 | ¥0 | AI 问答 30 次/天 · 文件工具箱 5 次/天 · 1 个文件库 · 海豚宠物 · 长期可用 |
| 专业版 | ¥249/年 | 不限次问答与工具箱 · 5 个文件库跨库检索 · 会议纪要/邮件待办/每日简报 · 16 款宠物造型 |
| 专业版 · 终身 | ¥599（含 1 年更新） | 长期可用，无需续费 |
| 团队版 | ¥499/席位/年（5 席起） | 专业版全部功能，不绑机器 |

宠物衣柜中海豚免费，其余造型为专业版宠物；首次安装的 14 天试用期内 16 款全部开放，
试用结束后仅保留海豚。

## 开发

```powershell
# 后端（Python 3.12 + uv）
uv sync
uv run ruff check src/mkb_core tests
uv run pytest tests/unit tests/integration/api

# 前端
cd apps/desktop
npm ci
npx tsc -b
npm run lint
npx vitest run
```

CI 见 `.github/workflows/ci.yml`；发布到 GitHub / Gitee 的步骤见
[`docs/PUBLISHING.md`](docs/PUBLISHING.md)；开源拆分边界见
[`docs/OPEN-SOURCE-SPLIT.md`](docs/OPEN-SOURCE-SPLIT.md)。

目录速览：

```
apps/desktop        前端（React + Vite）
src/mkb_core        本地服务（FastAPI、解析/索引/检索、模型控制、保险箱）
scripts             导出接口快照、双平台发布等工具
tests               单元与集成测试
docs                开源拆分、发布流程、接口快照
```

## 关于本仓库

- 许可证：[Apache-2.0](LICENSE)，第三方组件与模型许可见 [NOTICE](NOTICE)；
- 包含：搜索、文件库、AI 问答、文档对比、查表格、重复文件、文件工具箱、文字提取、
  收藏、保险箱、任务与工作日志；
- 不包含（商业版功能，源码不在本仓库）：邮件助手、会议纪要、每日简报、局域网协作、
  桌面宠物、授权商店；
- `MKB` 名称、Logo 与桌面宠物美术资源不随代码授权。

---

<div align="center">

**海豹会照常送你每日一句。** 🦭

</div>
