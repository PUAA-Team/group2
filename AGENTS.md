# 模训平台工程约定

## 架构与边界

FastAPI 模块化控制面在 `backend/`，Vue 实际入口在 `frontend/web/`，共享界面在 `frontend/live/`。Python Worker 位于 `worker/` 并独立运行。平台将已授权输入写成作业快照，调度发出租约，Worker 回传事件与产物；控制面按空间和执行游标向界面返回。数据库使用 Alembic 管理，线上 PostgreSQL 与本地 SQLite 的验收不同。

## 开发与测试

从核对过的 `main` 开独立分支，核心变更先写可验收 SPEC，按功能提交。只用隔离运行目录和锁定依赖，禁止把账号、私钥、运行产物和装机配置提交。项目根目录的常用检查：

```bash
python scripts/ci_tests.py backend
python scripts/ci_tests.py frontend
npm run build --prefix frontend/web
```

触及生产入口时核对实际构建和测试环境；区分本地、CI 和线上，报告跳过项。不要用 Mock 或历史文档声称现网真实训练已经完成。

## 协作和发布

保护工作空间、文件、凭据和模型外发边界，不因建议或 UI 可见扩大 API 权限。保留既有界面、日志、租约和回滚约定；未知来源的命令和外发请求先核实。通过 PR 审查与合并，不直推 main；推送、部署、系统/数据变更按用户明确授权的范围处理，未合并内容不部署。镜像发布到 GHCR 不等于线上升级。详见 [既有工程约定全文](docs/stage33-components/既有工程约定全文.md) 与 [构件设计索引](docs/stage33-components/ReadMe.md)。

## 可靠性交付检查

性能、浏览器、PostgreSQL 依赖中断与临时 staging 验收见 [可靠性测试与交付验收](docs/可靠性测试与交付验收.md)。禁止用生产站点或凭据跑合成基准；GitHub 发布镜像、隔离 CD 演练、真实生产及 CodeArts 证据分别报告。
