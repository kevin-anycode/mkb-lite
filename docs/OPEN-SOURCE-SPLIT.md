# 开源拆分说明

本仓库是从私有完整版拆出的**免费功能开源分支**，基线是完整版提交 `e65b0a1`。
只公开免费链路，商业模块（邮件、会议纪要、每日简报、局域网、桌面宠物、授权与商店）
保持闭源。

> **状态：拆分完成。** 前后端都只包含免费功能，`pnpm typecheck` / `eslint` /
> `vitest` 与 `ruff` / `pytest` 均通过（详见文末验证结果）。

## 删除的目录与文件

| 路径 | 原用途 |
| --- | --- |
| `src/mkb_core/mail/` | 邮件同步、IMAP、AI 分析、摘要 |
| `src/mkb_core/lan/` | 局域网发现、聊天、文件传输、防火墙 |
| `src/mkb_core/briefing/` | 每日简报采集与生成 |
| `src/mkb_core/assets/pet/` | 桌面宠物美术资源 |
| `src/mkb_core/service/{licensing,purchase,activation,meetings,briefing,mail_sync_settings}.py` | 授权、收款、激活台账、会议、简报、邮件配置 |
| `src/mkb_core/runtime/{pet_catalog,pet_state}.py` | 宠物目录与偏好 |
| `apps/store/` | 授权商店（FastAPI + 前端 + 数据库） |
| `apps/desktop-win/` | WinUI 3 原生壳（托盘、宠物、提醒卡、聊天窗） |
| `apps/desktop/src-tauri/` | Tauri 打包壳与内置服务/模型打包 |
| `apps/desktop/src/features/{mail,lan,briefing,meetings}/` | 付费模块前端页面 |
| `apps/desktop/src/features/settings/{LicenseGate,LicensePanel,PurchaseCard,purchaseInfo,PetPanel}.*` | 授权、购买、宠物设置 |
| `scripts/license_*`、`scripts/run_store.ps1`、`scripts/build_pet_*`、`scripts/pet_frame_probe.py` | 授权工具、宠物素材工具 |
| `scripts/{deploy_local,build_full_installer,build_windows_service,build_mac_*,shell-*,mkb-launcher,mkb-open-window,mkb-shell,uninstall,check_shell_menu,run-validation}.*` | 商业版的构建与安装链路 |
| `docs/{licensing,store-operations,release-checklist}.md`、付费模块设计与验收文档 | 定价、收款、发版运营资料 |
| `assets/readme/`、`docs/design/brand/`、宠物造型原型 | 带宠物的营销素材与品牌美术 |

## 代码改动

后端：

- `src/mkb_core/api/app.py`：删除授权/邮件/会议/简报/局域网/宠物的路由与请求模型；
  去掉 `licensing_gate` 中间件、免费版每日配额与多文件库上限检查；
  删除 `/v1/pet` favicon 分支，favicon 直接用前端自带图标。
- `src/mkb_core/runtime/service_host.py`：只构建免费服务；删除邮件后台同步/分析线程、
  局域网启动、简报调度、宠物状态、授权与商店服务；退出信号保留。
- `src/mkb_core/storage/credentials.py`（新增）：把原来放在 `mail.credentials` 的
  系统凭据库封装迁到中立位置，云端模型 API Key 继续走 Windows 凭据管理器。
- `src/mkb_core/service/reminders.py`：移除"邮件待办"聚合（原依赖 `mail.todos`），
  只保留工作日志与自定义提醒。

前端：

- `App.tsx`：主导航只保留免费入口；删除邮件/局域网/会议/简报路由、授权胶囊、
  `LicenseGate`、邮件与局域网角标轮询、独立聊天窗与 `?view=chat` 深链；
  品牌标改为静态图标。
- `TodayPage.tsx`：版式重做为「待办提醒 + 最近文件 + 收藏 + AI 已准备」，
  去掉邮件/会议卡片与统计。
- `SettingsPage.tsx`：删除授权与宠物区块。
- `api/client.ts` / `api/types.ts`：删除 `mail/lan/meeting/briefing/pet/license`
  相关的 59 个 API 方法与 45 个类型（含 `petIconUrl`、LAN 头像等辅助方法）。
- `helpContent.ts`：删除付费模块帮助条目（邮件、局域网、会议纪要、每日简报、
  宠物、授权），并改写今日总览/提醒/隐私等文案。
- `ReminderPanel.tsx`、`CloudModelPanel.tsx` 等：去掉"邮件待办/桌面宠物/邮件分析"
  等已不存在的说明。
- `eslint.config.js`：补充 `argsIgnorePattern`，用于测试桩里有意的下划线参数。

接口快照：`docs/api/openapi-v1.json` 用 `scripts/export_openapi.py` 从 lite 应用
重新生成（114 个路径，无付费接口），`apps/desktop/src/api/openapi.ts` 同步刷新。

## 验证结果

后端：

- `ruff check src/mkb_core` 通过；
- `pytest tests/unit` **344 条全过**；
- 本机 `mypy` 会因缺少 cryptography/watchdog 类型存根报错——完整版仓库同样如此，
  属环境问题；正常环境或补齐类型存根后应通过。

前端：

- `tsc -b` 通过；
- `eslint .` 无报错；
- `vitest run` **138 条全过**。

运行时冒烟（lite 服务 + vite dev，全新数据目录）：主导航 14 个入口全部可打开，
今日总览无报错，设置页只剩「本地 AI / 云端模型 / 文档存储 / 划词搜索 / 右键菜单 /
界面外观 / 本地隐私」，帮助中心搜索“邮件”返回空，AI 问答输入框固定在底部不随内容滚动。

## 后续可选事项

- [x] GitHub Actions（lint + typecheck + pytest + vitest）与 Issue/PR 模板（`.github/`）；
- [x] 发布脚本 `scripts/publish.ps1` 与流程说明 `docs/PUBLISHING.md`；
- [ ] 更新 README 截图（当前没有截图，避免沿用商业版素材）；
- [ ] 如需要开箱即用的 exe，可在 lite 仓库补一套轻量 PyInstaller 打包脚本（不含模型）。
