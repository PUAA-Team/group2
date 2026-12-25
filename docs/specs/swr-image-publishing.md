# 华为云 SWR 镜像发布

## 目标

通过现有 GitHub Actions 构建、验证控制端镜像，并在 main 构建成功后按提交 SHA 发布到华为云 SWR 北京四。ECS 运维人员可以按指定 SHA 拉取镜像并手动更新实例。

## 方案

现有 PostgreSQL 联调和 GHCR 发布保持原有流程。SWR 发布步骤使用华为云官方登录 Action，固定到 swr-login 的 v2.1.0 提交。上传镜像的组织名称和启用开关使用 GitHub Actions 仓库变量。AK/SK 只从 GitHub Actions secrets 读取。

SWR 发布步骤只在 push 到 main 且 SWR_PUBLISH_ENABLED=true 时运行。PR、工作分支和手动触发不获得或使用华为云凭据。镜像只推送不可变的完整提交 SHA 标签，不推送 latest。

本阶段不从 GitHub Actions 连接或更新 ECS，不创建 SSH 凭据，不迁移数据，不更改 DNS 或现有平台。ECS 更新由有权限的成员单独执行，并保留上一个镜像 SHA 供回滚。

## 配置项

启用前，在仓库 Settings → Secrets and variables → Actions 配置：

| 名称 | 类型 | 内容 |
| --- | --- | --- |
| SWR_PUBLISH_ENABLED | Variable | 完成 SWR 准备后设为 true |
| SWR_ORGANIZATION | Variable | 华北-北京四 SWR 组织名 |
| SWR_ACCESS_KEY_ID | Secret | 专用于向该 SWR 组织发布镜像的 IAM 访问密钥 ID |
| SWR_SECRET_ACCESS_KEY | Secret | 对应的 IAM 访问密钥 |

CI 将镜像发布到 swr.cn-north-4.myhuaweicloud.com/<organization>/group2-control:<full-commit-sha>。

## 验收

- PR 和非 main 推送不会登录 SWR 或上传镜像。
- main 上原有构建、数据库联调和 GHCR 发布继续工作。
- 开关未配置或不为 true 时，SWR 步骤跳过，不阻塞已有发布。
- 启用后，华为云登录和镜像推送只在完整 CI 成功后运行。
- ECS 部署与数据库、现有网站切换保持人工控制。
