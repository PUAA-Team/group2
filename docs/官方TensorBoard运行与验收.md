# 官方 TensorBoard（独立程序）

从训练详情 → **指标监控** → **打开 TensorBoard ↗**，浏览器新标签进入 Google/TensorFlow 的原生 TensorBoard 2.22.0 界面（不是 ECharts 仿制页面）。训练指标页不再重复绘制参数观测面板，权重与梯度请直接在官方 TensorBoard 查看；原平台标量曲线、结果分析、实验对比和事件文件下载全部保留。

## 数据与刷新

- 点击即为该训练启动单独官方程序，服务按当前任务真实执行事件创建标准 TFRecord event file。一开始同步历史已记录的指标；随后每次官方数据请求拉取新事件，依据持久化 seq 增量写入、不会重复追加。TensorBoard 服务每 5 秒扫描；可点原生刷新按钮，或在右上角全局 Settings 启用 Reload data（设置自动刷新周期）。因此无需等训练完成，也无需手动下载/import 数据。
- Time Series / Scalars：实际已记录的损失、准确率、学习率、吞吐/耗时、内存/CPU/GPU、分割 IoU/Dice、LoRA 困惑度等；无有效点的指标不显示。文本和图片分类增加真实每轮宏 Precision / Recall / F1、样本数；各训练器增加实际 RAM / VRAM 用量、轮次耗时、平均优化步速率（轮次耗时含验证）。原生 Histogram / Distributions：实际采样的权重和梯度，不是所有参数原始值。HParams：已提交任务快照的真实训练配置（轮数、批大小、学习率、验证划分、随机种子，语言模型另含长度和 LoRA rank）；不读取用户名、样本或模型文件。
- 成功训练记录最终真实验证指标及样本统计；分类和分割保存的有效聚合混淆矩阵通过原生 Images 显示（行真实、列预测，C0… 类别索引对应结果分析页；无原始样本图、标签文本外发或参数原值）。无原始指标的历史任务只显示确实已有的最终结果，不伪造轮次。
- 老训练任务的历史事件直接回放，不需要重训。老 Worker 未上报直方图的任务自然没有权重图。未采集的图结构、Projector/Embedding、Profiler、原始样本图像/音频不会伪造。图结构需按训练器真实计算图采集，Embedding 可能泄露私密样本表示，Profiler 大而有训练开销，应另行按需授权、限额和产物传输设计。空训练会显示官方空状态。模拟训练不开放原生查看器。
- 官方查看器按**单训练任务**、当前空间读权隔离，不以一个全局日志目录混合不同任务；若要对照多个任务，可继续用平台已有的实验对比或下载已获准的事件文件，放入本机的多个 run 子目录后执行官方 `tensorboard --logdir ./runs`。下载快照由下载者保管、不能再通过空间撤权收回。

## 架构与部署

```text
Worker -- 已有鉴权事件批次 --> 控制面数据库 (ExecutionEvent, seq)
                                                  |
                              按训练读权授权，增量标准 Event 文件
                                                  |
       浏览器新标签 <-- 同源 API 鉴权代理 <-- 独立 TensorBoard Python 子进程
                                                  (127.0.0.1:随机端口, 私有 logdir)
```

使用主线控制镜像构建时自动安装锁定的官方依赖（不用安装完整 TensorFlow，也不用给 Worker 额外安装 TensorBoard）。更新 API/operations 和项目自带 Compose，API 的 `/tensorboard-cache` 有单独 80 MiB tmpfs；不用开放公网 6006，也不需要额外数据库迁移。网关原有同源安全策略保持不变。控制镜像的 CI 发布不代表生产升级；真实环境部署由部署者按既有正式发布/回滚流程处理。

Worker 使用 HTTPS Bearer 和现有绑定执行 ID；本地 JSONL journal 按最多 24 条/约 60 KiB 每批发送。控制面原子提交和 ACK 后才保存文件偏移与 seq；断线补传时每任务周期最多连续 3 批，首批之后只在约一秒继续预算内再发（当前 HTTP 请求仍用原超时）。旧控制面单行协议仍可用。没有 Worker 原始 event file 全量上传、独立 TensorBoard 外网监听、样本或参数原值传输。

每个单独程序只监视自己的生成事件目录，不继承应用数据库、登录 Cookie、外发 API 密钥/代理环境、不启用第三方插件。每个页面资源和数据请求复查登录/成员/训练读权。具有同空间同任务读权限的成员按平台原权限共享该任务查看器；不同空间且无权限的用户不能打开，撤权/注销后下一请求立即拒绝。本实现是应用层 ACL + 单任务目录/子进程隔离，并非每个用户独立 Docker 容器。POST 仅支持原生 Time Series / Scalars / HParams 的具体只读查询（同源、有界），不开放任意代理。禁用公开端口、外部跳转和用户指定日志路径。生产环境只运行一个 API 实例，浏览器只能通过鉴权代理访问；不要在多租户共享宿主用户命名空间中直接公开回环端口。

安全上限：每 API 实例同时最多 4 个训练查看器、8 个并发查询；每任务最多 2000 条指标事件、16 MiB 私有日志缓存，超限明确提示；请求/响应有界。离开后 120 秒无请求自动释放（原生自动刷新活跃时仍使用查看器）。API 关闭清理，父进程退出触发子进程 EOF 结束；生产缓存 tmpfs 在容器重建后销毁。查看器关闭、重启与训练本身无关。

本地直接运行平台时用既有环境启动命令安装新的 `backend/requirements.lock.txt`；缓存默认位于运行目录下 `temp/tensorboard`，本地正常退出自动清理；强制杀掉全部进程后的旧临时缓存可在确认没有平台进程运行时删除。无官方程序依赖或启动异常返回明确 503，原有基本训练功能仍可用。

## 验收命令

```bash
python -m pip install -r backend/requirements-browser.txt
python -m pytest -q backend/tests/test_tensorboard_viewer.py backend/tests/test_tensorboard_detail.py backend/tests/test_training_observability.py
npm ci --prefix frontend/web
npm run build --prefix frontend/web
python -m playwright install chromium
PYTHONPATH=backend/src python scripts/browser_tensorboard.py
```

上述 Chromium 验收运行临时 HTTP 实例和合成 Worker 事件，不连接真实用户 workspace；校验平台真实登录与新标签、官方原生曲线和直方图、打开后新增指标刷新，以及注销后拒绝数据查询。浏览器回归使用与网关等同的 CSP。独立 CPU 真训练和官方数据文件读取另有 Worker CI，不能将本查看器的合成验收结果说成某真实数据集准确率或线上部署。
