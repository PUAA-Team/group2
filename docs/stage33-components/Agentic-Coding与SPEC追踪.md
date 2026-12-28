# Agentic Coding 实践与 SPEC 追踪

只引用架构和后续阶段已有的技术记录。下表区分已有记录、这次可核查的 Codex 工作和待团队提供的正式课程证据，不根据 Git 作者名推断工具来源或人工修改。

正式交付版说明与证据见 [Agentic Coding 交付物索引](./Agentic-Coding交付物/交付物索引.md)。

## SPEC 目录与履约

| 核心构件 | 本仓库规范/设计 | 代码与验证 |
|---|---|---|
| 身份与空间访问 | [API 契约](../stage5/API契约.md)、[空间治理实施与验收](../stage21/实施与验收.md) | `permissions.py`、workspace access、角色与账号回归；覆盖率证据见 main CI。 |
| 数据导入、标注与版本 | [数据与标注设计](../stage13/B3数据与标注设计.md)、[数据模型](../stage5/数据模型与状态.md) | `api/datasets.py`、导入与内容测试；数据拦截和版本原子性分开验。 |
| 调度、抢占、模拟 | [调度增强](../stage25/调度增强第一阶段设计与验收.md)、[公平性与推理预留](../stage26/调度公平与推理容量预留.md)、[抢占与 Mock](../stage27/抢占训练与Mock八卡调度.md) | `services/scheduler.py`、租约与小组 GPU 释放；缺口候选见 [#26](https://github.com/PUAA-Team/group2/pull/26)。 |
| 监控与日志 | [训练运行与验收](../stage23-training/运行与验收.md)、[监控与容器](./调度监控日志与容器.md) | 事件 API、Vue 监控、CPU TensorBoard 历史记录；WebSocket 独列候选见 [#26](https://github.com/PUAA-Team/group2/pull/26)。 |
| 智能辅助与训练助手 | [智能辅助设计](../stage13/B4智能辅助设计.md)、[既有训练助手设计](../stage22/训练助手.md) | 外发预览/确认、Agent schema、任务与设备查询。新增完整页先提交 [SPEC 67c18ef](https://github.com/PUAA-Team/group2/commit/67c18ef2c27c867c815597690d0ac810d0bc91eb)，再交 [实现 51a213f](https://github.com/PUAA-Team/group2/commit/51a213ffca5f2efb3d352090c7b0f0ccd32072e4)；同属 [#27](https://github.com/PUAA-Team/group2/pull/27)。 |

历史设计记录用于说明约束和实现。不凭文件名追认历史每个模块都有独立、在编码前合入以及经人工评审的 SPEC；需要在队伍实际提交或 CodeArts 记录中补查。新增完整页上述两个 commit 可直接证明此一个功能的 SPEC 先于实现。本次构件自查见 [评审记录](./UI构件说明书与评审.md)。教师与同组人工评审意见和修订回执待存档。

## 项目上下文文件

[根 AGENTS.md](../../AGENTS.md)列出本地与 CI 构建命令、FastAPI→数据库/Worker→Vue 的主要数据流、工作空间权限和数据外发边界、PR 与部署规约。既有细则归档为 [详细工程约定](./既有工程约定全文.md)；它不是运行日志，也不证明其他工具已读取。

## 五类助理实践记录

| 类别 | 可核查的现有工作 | 工具证据 |
|---|---|---|
| 项目级代码生成 | [#27](https://github.com/PUAA-Team/group2/pull/27) 的实验操作路径与完整页 | 本次 Codex，可见代码和测试提交，不记作 CodeArts。 |
| 代码续写 | [#25](https://github.com/PUAA-Team/group2/pull/25) 保留认证入口并重排登录/注册 UI | 本次 Codex，本地测试和 GitHub CI 有记录。 |
| 代码解释 | [本阶段调度与监控说明](./调度监控日志与容器.md) 明确 Mock、指标、发布和部署边界 | 本次 Codex，来源链接可核对。 |
| 单元与回归测试 | [#27](https://github.com/PUAA-Team/group2/pull/27) 权限、摘要、草稿及登录回跳测试 | 本次 Codex，列出正反用例。 |
| 调试与自愈 | [#20](https://github.com/PUAA-Team/group2/pull/20) Hugging Face 路由修复；本次修正模型版本测试夹具的同名组冲突 | 前者有 PR/测试，后者为本次 Codex 定向用例首次失败后修正，不等同人工修正。 |

## 人工修正与审核取证

课程要求至少三条具名的“AI 输出 → 人工修正”。**本次没有核实三条符合该定义的记录。** 上表是可追溯的实践素材，不代替人工修改。收集真实记录时，逐条保留：工具任务或截图、原输出/初版 diff、人工审查意见、修改者与后续 commit、复测结果。对只有最终 diff 的案例先标“来源未核实”，不要将模型自查或需求确认写成人工修正。

核验 CodeArts 时请保存真实项目页面和运行记录：代码检查、构建、测试、流水线部署；另附五类码道操作与失败/修正截图。GitHub Actions 和 GHCR 有公开证据，但不能用于宣称已在 CodeArts 部署。

## 能力边界与失效模式

代码智能体能整理接口、局部改动、写回归和解释日志；它可能误读历史文档、漏掉真实环境差异、依据合成数据错误泛化、把测试通过误当成功上线。给它可验证的 SPEC 和受限入口，先安排测试和审阅再发布。模型与工具的输出都不得绕过工作空间授权、人工填表确认、密钥边界和正式部署门禁。
