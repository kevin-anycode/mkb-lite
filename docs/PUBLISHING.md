# 发布到 GitHub / Gitee

仓库已经拆好（`main` 分支、干净工作区），只差建仓与推送。

## 1. 建仓

**GitHub（主仓）**

1. 新建空仓库 `mkb-lite`，不要勾选 README / .gitignore / LICENSE（本地已有）。
2. 建议设置：Issues、Discussions 打开；Actions 默认开启（CI 工作流会自动跑）。
3. 记录地址：`https://github.com/<你的账号>/mkb-lite.git`。

**Gitee（镜像）**

1. 同上新建空仓库 `mkb-lite`（Gitee 需要实名认证后才能公开）。
2. 更省事的做法：用 Gitee 的「从 GitHub 导入仓库」，导入后开启 **强制同步**，
   以后只推 GitHub，Gitee 定时拉取。
3. 若手动推双仓，记录地址：`https://gitee.com/<你的账号>/mkb-lite.git`。

## 2. 推送

```powershell
# 先看一眼要推什么（可选）
powershell -ExecutionPolicy Bypass -File scripts\publish.ps1 -DryRun `
  -GitHubUrl https://github.com/<you>/mkb-lite.git `
  -GiteeUrl  https://gitee.com/<you>/mkb-lite.git

# 正式推送 main + tags
powershell -ExecutionPolicy Bypass -File scripts\publish.ps1 `
  -GitHubUrl https://github.com/<you>/mkb-lite.git `
  -GiteeUrl  https://gitee.com/<you>/mkb-lite.git
```

脚本会拦截：非 `main` 分支、未提交改动、缺 `LICENSE/README/NOTICE`、
疑似密钥文件；超过 5MB 的跟踪文件只告警不阻断。默认不会 force push。

## 2.1 GitHub 直连不通时

国内网络直连 GitHub 常见 `port 443 timed out` / `OpenSSL SSL_read` 失败。三条路：

1. 打开本机代理后重试：`git -c http.proxy=http://127.0.0.1:7897 push github main`（端口按你的代理改）；
2. 用 GitHub 网页的 **Import a repository**，源填 Gitee 地址，由 GitHub 服务端拉取；
3. 只维护 Gitee，定期用 `git push` 同步到 GitHub（需要能连上的网络环境）。

## 3. 发布版本

```powershell
git tag -a v0.1.0 -m "MKB Lite 0.1.0"
git push github main --tags
git push gitee  main --tags
```

Release 说明建议包含：本版包含哪些免费功能、如何获取本地模型、已知限制。
模型权重不要上传仓库，用 Release 附件 / ModelScope / 网盘并提供校验和。

## 4. 持续集成

`.github/workflows/ci.yml` 已配置：

- `backend`：Windows runner，`uv sync --frozen` → `ruff` → `pytest tests/unit tests/integration/api`；
- `frontend`：Ubuntu runner，`npm ci` → `tsc -b` → `eslint` → `vitest run`。

Gitee 默认不跑 GitHub Actions。需要的话在 Gitee「流水线（GoGoGo）」里建一条
等价流水线，或只把 CI 留在 GitHub、Gitee 作为纯镜像。

## 5. 公开前最后检查

- [ ] `git log` 里没有你不想公开的提交（本仓库是从完整版重建的两条初始提交）；
- [ ] 仓库内没有环境变量、密钥、个人联系方式（脚本会扫常见文件名）；
- [ ] README 的安装步骤在全新机器上跑得通；
- [ ] 商业版功能说明清楚「不在本仓库」，避免用户当成缺陷。
