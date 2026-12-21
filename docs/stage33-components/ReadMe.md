# 构件设计与实践证据索引

快照基线：主分支 `2b69dbf`。其中涉及课程新功能的 [#26](https://github.com/PUAA-Team/group2/pull/26) 与 [#27](https://github.com/PUAA-Team/group2/pull/27) 单独标为候选；不是线上验收。

- [REST 接口设计说明书](./接口设计说明书.md)、[从代码导出的完整 OpenAPI](./openapi-main.json)：160 个路径、193 个 REST 操作，包含核心接口、状态码和幂等/重试。
- [WebSocket 监控协议](./WebSocket监控协议.md)：单独记录候选推送、认证、游标和回退。
- [数据库设计说明书](./数据库设计说明书.md)、[40 表可编辑 DBML](./数据库模型-main.dbml)：关系、键、逻辑索引与迁移说明。
- [调度、监控、日志与容器构件设计](./调度监控日志与容器.md)；[UI 说明与代码交叉评审记录](./UI构件说明书与评审.md)。
- [Agentic Coding、规范映射和待取证](./Agentic-Coding与SPEC追踪.md)；[项目 AGENTS.md](../../AGENTS.md)。
- 使用该基线 checkout 的测试虚拟环境，在仓库根目录通过 `PYTHONPATH=backend/src python docs/stage33-components/生成接口与数据库模型.py` 再生成两个机器可读快照。脚本不访问线上服务；切换版本须先另存快照，不覆盖 main 的基线。
