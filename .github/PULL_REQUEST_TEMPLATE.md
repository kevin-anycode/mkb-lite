## 改了什么

<!-- 简述变更与动机 -->

## 怎么验证

<!-- 命令、截图或手工步骤 -->

- [ ] `uv run ruff check src/mkb_core tests`
- [ ] `uv run pytest tests/unit tests/integration/api -q`
- [ ] `cd apps/desktop && npx tsc -b && npm run lint && npx vitest run`

## 注意事项

- [ ] 没有把模型权重、构建产物、数据库、密钥或个人联系方式带进提交
- [ ] 新增依赖已说明用途与许可证，并更新 `NOTICE`
- [ ] 涉及文件/路径/权限/进程的改动，已在真实环境（非仅单测）验证
