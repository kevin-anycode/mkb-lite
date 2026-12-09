# 开源拆分说明（进行中）

本仓库是从私有完整版拆出的**免费功能开源分支**，基线是完整版提交 `e65b0a1`。
目标是只公开免费链路，商业模块（邮件、会议纪要、每日简报、局域网、桌面宠物、
授权与商店）保持闭源。

> **状态：阶段一完成，阶段二未开始。**
> 后端已经是"只有免费功能"的状态；前端界面还没拆，因此**当前仓库不适合公开**。

## 已完成的剥离（后端 / 工程侧）

删除的目录与文件：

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
| `scripts/license_*`、`scripts/run_store.ps1`、`scripts/build_pet_*`、`scripts/pet_frame_probe.py` | 授权工具、宠物素材工具 |
| `scripts/{deploy_local,build_full_installer,build_windows_service,build_mac_*,shell-*,mkb-launcher,mkb-open-window,mkb-shell,uninstall,check_shell_menu,run-validation}.ps1` | 商业版的构建与安装链路 |
| `docs/{licensing,store-operations,release-checklist}.md` | 定价、收款、发版运营文档 |

代码层面的改动：

- `src/mkb_core/api/app.py`：删除授权/邮件/会议/简报/局域网/宠物的路由与请求模型；
  去掉 `licensing_gate` 中间件、免费版每日配额与多文件库上限检查。
- `src/mkb_core/runtime/service_host.py`：只构建免费服务；删除邮件后台同步/分析线程、
  局域网启动、简报调度、宠物状态、授权与商店服务；退出信号保留。
- `src/mkb_core/storage/credentials.py`（新增）：把原来放在 `mail.credentials` 的
  系统凭据库封装迁到中立位置，云端模型 API Key 继续走 Windows 凭据管理器。
- `src/mkb_core/service/reminders.py`：移除"邮件待办"聚合（原依赖 `mail.todos`），
  只保留工作日志与自定义提醒。

验证结果：`ruff check src/mkb_core` 通过，`pytest tests/unit` 344 条全过
（本机环境跑 `mypy` 会因缺少 cryptography/watchdog 类型存根报错，完整版仓库同样如此，
换正常环境或补依赖后应通过）。

前端未改动，`pnpm typecheck` 通过；`pnpm test` 187 条中 1 条失败
（`App.test.tsx` 的 `createKnowledgeBase("我的资料","spruce")` 断言，完整版仓库 HEAD 上同样失败，
属既有问题）；`eslint` 有 9 处既有报错（未使用变量、`react-hooks` 规则未定义）。

另有两处遗留需在阶段二一并处理：

- `docs/api/openapi-v1.json` 仍包含付费接口定义，前端拆分完成后用脚本重新生成；
- `apps/desktop/src/features/settings/PurchaseCard.tsx`、`purchaseInfo.ts` 等购买/授权 UI
  仍在（字段为空），随前端拆分一起删除。

## 待完成：前端剥离（阶段二）

需要改的文件（按影响面排序）：

1. **`apps/desktop/src/app/App.tsx`**
   - 删除 `features/{mail,lan,briefing,meetings}` 的导入与路由分支；
   - 删除主导航里「邮件 / 局域网 / 会议纪要 / 每日简报」四项与对应角标轮询；
   - 删除授权相关：`LicenseStatus` 状态、`loadLicense`、`hasFeature`、试用期胶囊、
     `LicenseGate` 包裹、`MailApi` / `LanApi` / `MeetingsApi` / `BriefingApi` 类型约束；
   - 删除 `LanChatWindow` 独立聊天窗渲染与 `?view=chat` 深链；
   - `SettingsPage` 去掉 `petApi` / `licenseApi` / `onLicenseChange` 入参。
2. **`apps/desktop/src/features/today/TodayPage.tsx`**：去掉邮件待办、会议待办卡片与
   统计，改为「工作日志 + 收藏 + 最近文档 + 快捷入口」。这是唯一需要重新设计信息
   架构的页面，建议先定稿版式再动手。
3. **`apps/desktop/src/features/settings/SettingsPage.tsx`**：删除「授权与版本」区块、
   试用/购买卡片、宠物设置面板。
4. **`apps/desktop/src/features/worklog/WorkLogPage.tsx`**、`favorites/WebClipsPanel.tsx`、
   `extract/TextExtractPage.tsx`：移除跳转邮件/会议、`license` 相关分支。
5. **`apps/desktop/src/features/help/helpContent.ts`**：删除付费模块的帮助条目，
   改写与本仓库功能一致的说明。
6. **`apps/desktop/src/onboarding/OnboardingPage.tsx`**：去掉授权相关文案与状态。
7. **`apps/desktop/src/api/client.ts` 与 `api/types.ts`**：删除以下 API 方法及其类型
   （类型检查会给出全部引用点）：
   `getLicense/activateLicense/clearLicense/startLicensePurchase/pollLicensePurchase`、
   `lan*`、`listMail*`/`createMail*`/`syncMail*`/`getMail*`/`analyzeMail*`/`draftMail*`、
   `mail*Todos*`、`briefing*`、`listMeetings/createMeeting/*MeetingAction*`、
   `getPet*/updatePet*/petFeed/petIconUrl/upload*`。
8. **测试**：删除 `features/{mail,lan,briefing,meetings}` 的测试、`LicenseGate.test.tsx`、
   `PetPanel.test.tsx`；修正 `App.test.tsx`、`TodayPage.test.tsx`、`SettingsPage.test.tsx`、
   `WorkLogPage.test.tsx` 里对应的断言。

完成标准：`pnpm typecheck`、`pnpm lint`、`pnpm test` 全绿，且 `src` 中不再出现
`License`、`lan`、`mail`、`meeting`、`briefing`、`pet` 相关的付费实现。

## 发布前检查清单

- [ ] 全历史密钥扫描（gitleaks）与个人联系方式扫描；
- [ ] 确认 `%LOCALAPPDATA%\MKB\license-keys` 之类路径从未进入任何提交；
- [ ] 模型权重不进仓库，下载脚本指向公开模型仓库并带校验和；
- [ ] `README` 截图与文案与开源版功能一致（当前截图来自商业版）；
- [ ] `LICENSE`、`NOTICE`、`CONTRIBUTING`、`SECURITY.md` 就位；
- [ ] 在全新机器上按 README 从零跑通「导入资料 → 搜索 → 问答」；
- [ ] GitHub 与 Gitee 仓库同时初始化，Gitee 作为镜像，两边 Issue 模板一致。

## 双平台发布

- GitHub 为主仓：Release 挂安装包与模型下载脚本，Actions 跑 lint/typecheck/pytest。
- Gitee：从 GitHub 导入后开启镜像同步；注意实名与内容审核，仓库不要带大文件。
- 两个仓库都要写清「免费版 / 商业版」边界，避免用户以为缺少的模块是缺陷。
