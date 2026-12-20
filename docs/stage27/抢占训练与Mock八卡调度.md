# Stage 27：可抢占训练与 Mock 八卡调度（课程级实现）

2026-12-16 · 分工6 · 按课程项目范围实现，不追求生产级抢占恢复或真实多机训练。

## 一、可抢占训练

### 规则

- 训练任务配置新增 `preemptible` 布尔项，默认 `false`；前端训练向导“计算资源”步骤提供“允许被高优先级任务抢占（结束后从头重跑）”开关，核对步骤显示是否可被抢占。
- 抢占者是同节点、同工作空间、同设备类型、队列中的更高优先级训练任务；被抢占者必须是状态为 `preparing` 或 `running`、配置 `preemptible=true` 且尚未被抢占的训练任务。
- 检查被抢占者是否可抢占时仍核验抢占者的用户状态、工作空间权限、个人/组/空间额度与设备授权；评估任务、推理服务和非可抢占训练不会被抢占。
- 调度器将被抢占任务置为 `stopping`、记录 `preempted_by` 与错误提示，写入 `jobs.preempt` 审计；不立即伪造资源释放。
- Worker 按原有 `/control` 收到 `stop=true` 后终止训练子进程，并调用 `/finish` 回报；执行结案后才释放设备。结案时因任务带 `preempted_by`，系统：
  - 原任务最终状态为 `stopped`，保留抢占错误提示；
  - 自动创建一个同配置、同优先级、状态为 `queued` 的新训练任务（名称带“· 抢占重排”），从头开始执行，不承诺检查点续训；
  - 原任务 `result` 记录 `preempted_by` 与 `requeued_job_id`；
  - 写入 `jobs.preempt.requeue` 审计。

### 数据与迁移

- `Job` 新增 `preempted_by`、`gpu_count`（默认 1）、`mock`（默认 false）列。
- 迁移 `0020_job_preemption_and_mock` 使用批量表变更添加三列，并完成 SQLite 升级/降级/再升级往返验证。
- `TrainConfig` 新增 `preemptible`；随任务 `config` JSON 存储，无单独迁移。
- 任务详情已有错误提示区会展示“被高优先级任务抢占，已停止并重新排队”；训练向导核对步骤和任务详情展示可抢占/GPU 数量/任务模式。

### 测试

`backend/tests/test_training_preemption.py` 覆盖完整链路：

1. 低优先级可抢占训练被节点领取；
2. 高优先级训练提交后，Worker 上报旧执行仍活跃，节点触发抢占；
3. 原任务变为 `stopping` 并产生 `jobs.preempt` 审计；
4. Worker `/control` 返回停止，回报结束后原任务 `stopped`；
5. 自动生成队列中的“抢占重排”新任务并写 `jobs.preempt.requeue` 审计；
6. 下一次领取优先执行高优先级任务。

## 二、Mock 八卡成组调度

### 规则

- 节点清单新增可选 `is_mock`（旧节点默认 false，前端资源页标注“模拟节点”）。
- 任务新增 `mock` 与 `gpu_count`（1–8）。真实节点只领取 `mock=false` 且 `gpu_count=1` 的任务；Mock 节点只领取 `mock=true` 的任务，真实 Worker 无法领取模拟任务，模拟节点也不会领取真实任务。
- 提交校验：
  - `mock=true` 仅允许训练任务，且要求 `device_kind="cuda"`；
  - `mock=false` 且 `gpu_count>1` 返回 `422 MULTI_GPU_UNSUPPORTED`，明确真实多卡尚未实现。
- Mock 节点上报 8 张 Mock GPU。Mock 八卡训练领取时，调度器在节点内选择 8 张空闲且符合显存/用途/授权的 GPU，作为一个执行整体预留；任一设备预留失败则回滚。
- 设备预留沿用原字段并保持唯一约束：主卡写入执行 ID，其他卡写入“执行 ID + `m1`…`m7`”后缀；执行结束、失联回收或人工核查按执行 ID 前缀统一释放全部预留卡。
- 执行分配响应增加 `devices` 列表（主 `device` 字段保持兼容）。
- Mock 任务不占用真实个人/用户组/空间配额与全局并发统计，Mock 节点不计入真实资源汇总，模拟执行不计入管理统计 GPU 时长；Mock 任务不会生成真实模型产物，仅用于走查八卡匹配、成组预留、释放和通道隔离。
- 资源页节点列表/详情标注“模拟节点”，任务列表/详情标注“模拟”。

### 测试

`backend/tests/test_mock_eight_gpu.py` 覆盖：

- Mock 节点只领取 Mock 八卡任务，真实节点只领取真实任务；
- 一个执行原子预留 8 张 Mock GPU；
- Mock 节点不进入真实资源汇总（真实汇总中 CUDA 数量为 0）；
- 模拟执行结束后释放全部 8 张预留；
- 真实节点在仅剩 Mock 任务时无法领取；
- 真实 `gpu_count>1` 请求返回 `422 MULTI_GPU_UNSUPPORTED`。

## 三、课程级边界

- 抢占只针对 `preemptible=true` 的训练任务，不支持服务/评估抢占，不做检查点、续训、抢占队列历史统计或复杂公平权重。
- Mock 八卡仅验证控制面匹配/成组预留/释放和页面标识，不执行真实八卡训练，不代替实机多卡验收；真实多卡/跨机仍不实现。
- Mock 执行使用现有 Worker 回执协议（测试中由模拟 Worker 客户端回报结束），不新增独立 Mock 执行进程或页面操作入口。
- 本轮未部署到线上站点，线上 8.152.206.86:5488 不包含这些新功能。

## 四、验证结果

- 可抢占训练专项：`backend/tests/test_training_preemption.py` 通过。
- Mock 八卡专项：`backend/tests/test_mock_eight_gpu.py` 2 项通过。
- 上述专项与公平调度、推理预留联合运行：`5 passed`。
- 前端可抢占向导测试及既有向导/设置测试：`23 passed`。
- 迁移 `0020_job_preemption_and_mock` 在隔离 SQLite 上完成 `upgrade → downgrade → upgrade` 往返。
- 最终后端全量（隔离 SQLite）：`257 passed, 1 skipped, 0 failed`。
- 最终前端全量：`161 passed, 0 failed`；Vue 构建 `vue-tsc --noEmit && vite build` 通过。
