# 参与贡献

## 开发环境

```powershell
uv sync
cd apps/desktop; pnpm install
```

后端：`uv run ruff check src/mkb_core`、`uv run mypy src/mkb_core`、`uv run pytest tests/unit`
前端：`pnpm lint`、`pnpm typecheck`、`pnpm test`

## 提交前自检

1. 新增/修改的行为有测试；修复缺陷时先写能复现的用例。
2. 不引入与现有依赖重复的库；新增依赖要在 PR 里说明理由与许可证。
3. 不提交模型权重、构建产物、`.db`、`.venv`、`node_modules`、本地配置。
4. 不提交任何密钥、Token、个人联系方式；凭据一律走系统凭据库。

## 代码风格

- Python：ruff（行宽、导入顺序见 `pyproject.toml`），类型标注齐全，mypy 必须通过。
- TypeScript：函数式组件 + hooks，避免 `any`；提交前 `pnpm typecheck` 必须通过。
- 文本文件 UTF-8 无 BOM、LF；`*.bat` / `*.ps1` 用 CRLF（见 `.gitattributes`）。
- 面向 Windows 路径的代码要考虑空格、中文、UNC 路径。

## PR 说明

写清「为什么改」「改了什么」「怎么验证」。涉及文件读写、路径、权限、进程的改动，
请附上真实环境（非仅单测）的验证结果。

## 许可证

提交即表示同意以 [Apache-2.0](LICENSE) 授权你的贡献。请在提交信息中避免包含
第三方受限代码；引用外部实现时请注明来源与许可证。
