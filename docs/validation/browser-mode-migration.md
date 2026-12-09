# B/S 模式（浏览器应用）迁移验收记录

日期：2026-09-24
状态：真机验证通过
决策：产品所有者批准从 Tauri 桌面壳转向本机 B/S（服务托管网页 + 浏览器 App 模式）。

## 架构

- `mkb-service.exe`（PyInstaller 单文件）内嵌 React 前端（`--add-data apps/desktop/dist;frontend`），
  FastAPI 在 `/` 与 `/assets/` 提供网页；API 仍在 `/v1/*`，回环 + Bearer 令牌不变。
- 桌面快捷方式 → PowerShell 启动器（`scripts/mkb-launcher.ps1`）：
  确保服务在固定端口 7490 运行 → 读 `private/install-token` →
  以 `--app=` 参数打开 Edge（无 Edge 时 Chrome，再退默认浏览器），
  令牌经 `?token=` 一次性传入后由前端存入 localStorage 并从地址栏清除。
- 开机自启：`HKCU\...\Run` 以 `-ServiceOnly` 静默拉起服务。
- 前端双模式：检测 `__TAURI_INTERNALS__`，桌面壳内走原 Tauri 通道（保留可用），
  浏览器内走 `FetchTransport`（同源 + Bearer）。
- 浏览器拿不到真实路径的补位：`POST /v1/system/pick-folder` 由服务弹原生
  目录选择框（tkinter → PowerShell WinForms 兜底），目录监视继续用真实路径；
  `POST /v1/uploads`（multipart，512 MB 上限）承接浏览器文件导入并返回托管路径。

## 分发（`scripts/build_full_installer.ps1`，无 NSIS）

zip 内容：`mkb-service.exe` + `model-bundle/` + `install.ps1` + `uninstall.ps1` +
`mkb-launcher.ps1` + `mkb.ico` + 安装说明。安装：复制程序到 `%LOCALAPPDATA%\MKB`、
复制模型到 `%APPDATA%\com.mkb.desktop\model-bundle`、建桌面/开始菜单快捷方式、
写自启注册表、启动应用。

## 真机验证（2026-09-24，开发机实测）

| 步骤 | 结果 |
| --- | --- |
| 解压 zip → 运行 install.ps1 | 四步全部成功 |
| 服务 7490 端口 | `/` 返回网页，`/assets/*.js/css` 200 |
| 模型 | `READY / ai_available=true`（沿用已导入状态秒级激活） |
| 桌面快捷方式 / 自启注册表 | 均已创建 |
| 浏览器实测（自动化巡检） | 引导页、主界面、文件库、设置、邮件页全部正常渲染；API 数据经 FetchTransport 正常往返 |
| Python 全量 | 184 通过 / 1 跳过；mypy strict、ruff 零错误 |
| 前端 | 48 测试通过；tsc/eslint/build 零错误 |

## 迁移中修复的问题

- PyInstaller 使用了残留的旧路径 venv（缺新依赖）：构建脚本改为显式使用
  项目内 `.venv\Scripts\python.exe -m PyInstaller`。
- 懒加载依赖 `python_multipart` 未被打包：`--hidden-import` 补齐。
- 注册表 `New-Item -Force` 在已存在键上抛 IOException：改为直接 `Set-ItemProperty`。

## 待办

- 浏览器模式下的 IMAP 连接、`.eml` 导入、文件上传导入的人工点验。
- Tauri 壳保留但不再发版；下一里程碑决定是否移除。
