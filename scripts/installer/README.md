# 单文件安装程序（full）

客户只需要双击一个 `MKB-0.1.2-full-setup.exe`，不用解压、不用手动运行 PowerShell。
安装程序会：

- 解压程序文件到 `%LOCALAPPDATA%\MKB`；
- full 版把本地 AI 模型直接解压到 `%APPDATA%\com.mkb.desktop\model-bundle`；
- 在桌面 / 开始菜单创建 MKB 快捷方式；
- 在安装目录创建「卸载 MKB」快捷方式（桌面只放 MKB 本体图标），并登记 Windows「应用和功能」卸载项；
- 注册资源管理器右键菜单；
- 启动 MKB，并可通过「应用和功能」正常卸载（数据默认保留）。

## 构建

先构建完整目录：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build_full_installer.ps1
```

再生成安装包：

```powershell
.\.venv\Scripts\python.exe scripts\installer\build_installer.py
```

注意：`deploy_local.ps1` 每次部署末尾会自动重打这个 setup exe（它打包的是绿色目录 `dist\MKB-0.1.2-full` 本身，不依赖 dist 里的 zip）；上面的手动命令只在脱离部署流程、单独发版时才需要。

输出：

- `dist\MKB-0.1.2-full-setup.exe`：约 2.9GB，模型随包安装，离线可用。

## 实现方式

- `mkb_setup_stub.cs` 是一个很小的 WinForms 安装器（`csc.exe` 编译，带 MKB 图标）；
- 安装包 = stub + zip + 16 字节页脚（`MKBZIP01` + zip 长度），所以支持 >2GB 的完整模型包，不依赖 7-Zip/NSIS/Inno；
- 解压时把 `model-bundle/` 直接写到 `%APPDATA%\com.mkb.desktop`，程序文件写到临时目录；
- 临时目录里的 `install.ps1` 会补上 `-NoPause -SkipModels` 参数，避免重复复制模型；
- 安装前会先停掉旧的 `mkb-service` / `llama-server`，升级安装不会因为模型文件被占用而失败；
- 启动 MKB 使用 detached `Start-Process`，安装器不会卡在浏览器/服务进程上。

## 注意

- 当前安装包没有代码签名，Windows SmartScreen 可能提示「已保护你的电脑」，需要点「更多信息 → 仍要运行」。
- full 安装包约 2.9GB，部分网盘/聊天工具限制 2GB 单文件，发送前确认渠道支持大文件。
- `install.ps1` 会被构建脚本补上 `-NoPause` / `-SkipModels` 和错误暂停逻辑；单独使用 zip 包时仍然保留原来的手动安装行为。