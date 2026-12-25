# HTTPS 网关健康检查

## 目标

让 Nginx 网关在 HTTP 和 HTTPS 部署模式下都能报告健康状态。

## 方案

网关使用 Nginx 官方 Alpine 镜像自带的 curl，先探测本机 TLS 监听，再探测 HTTP 监听。内部探测跳过证书主机名和信任链检查，因为目标是 127.0.0.1；公网客户端仍由标准 TLS 证书验证。HTTP 部署时 TLS 探测失败后回退到 HTTP。后端就绪仍由 API 自身健康检查确认。

## 验收

- HTTPS 网关能从容器内部探测 TLS /readyz 并保持 healthy。
- HTTP 网关在 TLS 探测失败后能以 HTTP /readyz 保持 healthy。
- 外部访问仍通过浏览器和 curl 标准校验证书。
