# WebSocket 监控协议：课程候选

此协议来自 **[PR #26](https://github.com/PUAA-Team/group2/pull/26)，head `a40fc638b6208dad29f21647312d79dcabfc2d4a`**，未合入主分支。主分支 `2b69dbf` 仍使用带游标的 HTTP 事件查询。候选 Swagger 通过 `/events` 上的 `x-websocket` 扩展指向方案；WebSocket 不注册为普通 HTTP operation。

- 地址：`/api/v1/workspaces/{workspace_id}/jobs/{job_id}/monitor?after=<最后序号>`；生产使用同源 WSS。现有 `mt_session` HttpOnly Cookie、Origin 白名单和当前空间 `training.read`；会话/权限持续检查。
- 下行训练帧包含 `type: "training"`、`status`、`revision`、`execution_id`、`events` 和 `cursor`；每帧最大片段 200 条。空闲约 15 秒保活，正常终态在补完事件后用 1000 关闭。
- 按执行 ID 和序号去重。切换执行重置游标；断线自动连接时带最后已消费的序号。浏览器遇到不可用转回 HTTP GET `/events?after=`。连接层与 API 错误一样服从空间和用户权限，不在 URL 暴露 token。
- 连接只读，不承担训练提交、文件上传或下发执行。反代需要 Upgrade 支持。合并后仍需在正式域名上核对 WSS 反代、重连和日志去重，不能把候选测试记为已上线。

[候选验收说明](https://github.com/PUAA-Team/group2/blob/a40fc638b6208dad29f21647312d79dcabfc2d4a/docs/课程验收补齐.md)
