# 本机 GPU 接入部署站与训练验收记录

2026-12-16 · 分工6（资源池、授权与调度） · 目标：将本机 RTX 4070 接入已部署平台调度池，完成一轮真实 GPU 训练并核对产物。

## 结论

本机 GPU 已成功接入部署站 `https://8.152.206.86:5488` 的默认空间，节点在线且允许接收任务；提交的一轮文本分类训练由本机 RTX 4070 以 `cuda` 设备执行并成功结束，模型版本已登记，产物可下载且 SHA-256 校验一致。

本次是功能链路验收：数据集只有 16 条样本、训练配置为 2 epoch，结果指标只用于证明真实执行与产物回传链路，不代表模型质量评价。

## 一、本机与目标环境

| 项目 | 实际值 |
| --- | --- |
| 本机系统 | Windows，PowerShell 7.6.4 |
| 本机 GPU | NVIDIA GeForce RTX 4070 Laptop GPU，8188 MiB，驱动 566.36 |
| GPU 计算能力 | 8.9 |
| GPU CUDA 检查 | `torch.cuda.is_available() == True`，CUDA Runtime 12.4 |
| 训练依赖目录 | `D:\model-training-demo\mt-runtime\mt-gpu-worker-venv-20261216`，Python 3.13 包；由同目录下的 `mt-python313-embed-20261217\python.exe` 加载 |
| PyTorch | `torch 2.6.0+cu124` |
| 其他训练依赖 | `numpy 2.2.6`、`safetensors 0.8.0`、`pillow 12.3.0` |
| Worker 运行目录 | `D:\model-training-demo\mt-runtime\mt-local-worker-20261216` |
| Worker 包 | `D:\model-training-demo\mt-runtime\mt-local-worker-20261216\worker.pyz`，25068 字节，SHA-256 `bbb1dc2249036fac8b939a4dc2218aff1eafb7dd6f865b7005f76f042266181c`，与部署站下发摘要一致 |
| 目标部署站 | `https://8.152.206.86:5488`，`/readyz` 返回 `ready`，schema `0017_workspace_governance` |

说明：部署站当前 Worker 包的节点清单没有显示本工作区新增的 `host_id`、`isolation`、`metrics_source` 字段，说明线上运行的是此前版本；这不影响本次 Worker 注册、GPU 识别和训练，但本机新增的宿主来源字段需要部署新版本后才在线上显示。

## 二、训练前只读检查

管理员登录后只读查看部署站：

- 有 3 个工作空间：`北航`、`默认空间`、`123`。
- 接入前共有 3 个节点：1 个服务器 CPU 节点在线，另外 2 个开发节点分别为已撤销、离线；没有在线 GPU 节点。
- 选择 `默认空间`（`wsp_1edb7d1363b141b89df7fcaf04bf96a0`）接入，原因是该空间已有可用样本和模型：
  - 文本线性分类器基础版本：`mvr_1969fe3c11db4370a14d0799f1d607db`，`text-classifier-v1`；
  - 反馈情感教学样本：`dvr_35915d86ef694d3bacbbe95d94ea1c39`，`feedback.csv`，16 条样本。

## 三、准备阶段记录

1. 当前机器原有 Python 环境均未安装 PyTorch，在 D 盘创建隔离虚拟环境；2026-12-17 已统一迁入 `D:\model-training-demo\mt-runtime`。
2. 首次从官方源下载 CUDA wheel 单连接约 230 KB/s，预计耗时过长，停止后测试镜像：
   - Aliyun 镜像单连接约 0.4–0.5 MB/s；
   - 南京大学 PyTorch 镜像单连接约 6.8 MB/s；
   - 最终使用本机 Internet Download Manager（IDM）下载 `torch-2.6.0+cu124-cp313-cp313-win_amd64.whl`，完成后文件大小 `2,532,308,219` 字节，与镜像 Content-Length 一致。
3. 安装后验证：`torch.__version__=2.6.0+cu124`、`torch.cuda.is_available()=True`、识别设备为 RTX 4070 Laptop GPU。
4. 下载完成后清理了安装包残留：2.53 GB 的 wheel 文件、439 MB 的分片目录和当天 pip 临时目录；保留已安装虚拟环境和 Worker 包。已删除临时管理员凭据、CSRF 文件及接入码文件，文档不记录密码、CSRF token 或一次性接入码。
5. 用户要求先不连接阶段，曾生成一个接入申请但未启动 Worker，该接入申请随后过期且未产生节点记录；未提交任何训练任务。

## 四、接入调度池

收到开始指令后执行：

1. 使用管理员权限在默认空间创建新的接入申请（`auto_approve=true`），一次性接入码只写入本机临时文件，并在注册成功后删除。接入申请 ID：`enr_031ec261c5394a268aabdd458916eeb0`。
2. 使用部署站下发的 Worker 包启动本机 Worker，参数为单槽位 `--slots 1`。迁移后训练 Python 指向 `D:\model-training-demo\mt-runtime\mt-python313-embed-20261217\python.exe`。
3. 首次注册的 Worker 进程 PID 为 4752，节点注册成功：
   - 节点 ID：`nod_70af28d5a4d844bcbcb98ef37edb72af`
   - 节点名称：`本机RTX4070-20261216`
   - 工作空间：`wsp_1edb7d1363b141b89df7fcaf04bf96a0`
   - 状态：`在线`，`online=true`、`approved=true`、`enabled=true`、`slots=1`
   - 运行时：`torch=2.6.0+cu124`、`cuda_version=12.4`、`cuda_available=true`
   - 支持训练器：`text-classifier-v1`、`image-classifier-v1`
4. 部署站识别到的设备：
   - CPU：`Intel64 Family 6 Model 183 Stepping 1, GenuineIntel`，32506 MiB；
   - GPU：`NVIDIA GeForce RTX 4070 Laptop GPU`，8188 MiB，状态空闲。

## 五、训练任务与执行过程

### 任务配置

| 字段 | 值 |
| --- | --- |
| 任务 ID | `job_702a7b7c4dc24734802c9c8aa2ca5cdc` |
| 任务名称 | `本机RTX4070-GPU验收-20261216` |
| 类型 | `train` |
| 指定节点 | `nod_70af28d5a4d844bcbcb98ef37edb72af` |
| 设备类型 | `cuda` |
| 模型版本 | `mvr_1969fe3c11db4370a14d0799f1d607db` |
| 数据版本 | `dvr_35915d86ef694d3bacbbe95d94ea1c39` |
| 参数 | epochs=2，batch_size=8，learning_rate=0.01，validation_ratio=0.2，seed=42，max_length=128，lora_rank=4 |

### 提交与时间线

1. 创建草稿成功：`status=draft`，`revision=1`。
2. 首次提交时 `If-Match` 使用了未加引号的 `1`，被平台按 HTTP ETag 规则拒绝（`The format of value '1' is invalid.`）；改为 `"1"` 后提交成功。这是调用格式问题，不是调度或 Worker 故障。
3. 提交成功：`status=queued`，`revision=2`，提示“等待可用资源或执行额度”。
4. 领取与执行：
   - 任务记录创建时间：2026-12-16 20:45:03（平台显示时间）；
   - 初次查询：`status=preparing`，执行状态 `assigned`，节点 `nod_70af28d5a4d844bcbcb98ef37edb72af`，设备 `dev_126ffdce8dcf44d28603cdaf671167c4`（RTX 4070）；
   - 执行开始：2026-12-16 20:45:12；
   - 执行结束：2026-12-16 20:45:18；
   - 最终任务状态：`succeeded`，执行状态 `succeeded`，`revision=6`。
5. 执行事件（共 4 条）：
   - seq=1：`started`；
   - seq=2：日志“训练 12 条，验证 4 条；设备 cuda”；
   - seq=3：epoch=1，step=2，loss=0.6990523735682169，accuracy=0.5，val_loss=0.7099125385284424，val_accuracy=0.5；
   - seq=4：epoch=2，step=4，loss=0.68467911084493，accuracy=0.5，val_loss=0.7157547473907471，val_accuracy=0.5。

### 结果与产物

- 结果字段：
  - `accuracy=0.5`
  - `macro_f1=0.3333333333333333`
  - `labels=["正向","负向"]`
  - `confusion_matrix=[[2,0],[2,0]]`
  - `samples=4`、`training_samples=12`、`validation_samples=4`
  - `device="cuda"`、`validation_loss=0.7157547473907471`
- 输出模型版本：`mvr_0e1c74e7d6c24f348481512386e302a4`
  - 状态：`available`
  - 版本名：`run-9c8aa2ca5cdc`
  - 来源：`artifact://job_702a7b7c4dc24734802c9c8aa2ca5cdc`
- 产物下载校验：
  - 下载接口：`GET /api/v1/workspaces/wsp_1edb7d1363b141b89df7fcaf04bf96a0/jobs/job_702a7b7c4dc24734802c9c8aa2ca5cdc/artifact`
  - 下载大小：1248 字节
  - SHA-256：`cbb68e05050b918d8c55675557ca53ea69e9bccb2e4c4cba9ec23b6521f627a2`
  - 与任务登记摘要比对：一致；校验后已删除临时下载文件。

## 六、训练后状态与收尾

1. 训练结束后节点仍在线，GPU 预留已释放，`reserved_execution_id` 为空。
2. `nvidia-smi` 复查：RTX 4070 Laptop GPU 显存占用约 15 MiB、GPU 利用率 0%，没有残留训练进程占用。
3. 由于首次启动 Worker 时用标准输入重定向读取接入码，临时接入码文件句柄在进程存活期间无法删除。确认训练已完成且 Worker 空闲后：
   - 写入 `stop-request.json` 让 PID 4752 平滑退出；
   - 删除接入码文件；
   - 不带一次性接入码参数重新启动常驻 Worker，使用已保存的节点凭据连接。
4. 当前本机 Worker：
   - PID：`41128`
   - 状态：运行中
   - 节点：`nod_70af28d5a4d844bcbcb98ef37edb72af`，节点仍为在线状态；
   - 日志：`D:\model-training-demo\mt-runtime\mt-local-worker-20261216\worker-out.log`、`worker-err.log`（错误日志为空）；
   - 需要停止时，在 `D:\model-training-demo\mt-runtime\mt-local-worker-20261216\stop-request.json` 写入 `{}`，等待 Worker 平滑退出；节点凭据保存在 `node-state.json`，不要提交到版本库或发给无关人员。

## 七、验收结论

| 验收项 | 结果 |
| --- | --- |
| 本机 GPU 可用 | 通过：RTX 4070 Laptop，`torch.cuda.is_available()=True` |
| Worker 注册与准入 | 通过：节点在线、已审核、启用，槽位 1 |
| 部署站 GPU 设备识别 | 通过：RTX 4070，8188 MiB |
| 任务调度到本机 GPU | 通过：任务绑定本机节点并在 RTX 4070 上执行 |
| 真实 GPU 训练 | 通过：`device=cuda`，2 epoch 正常结束，状态 `succeeded` |
| 事件与指标回传 | 通过：4 条事件，含 started、log、2 条 metric |
| 模型产物登记与下载 | 通过：模型版本 available，产物下载摘要一致 |
| 训练后资源释放 | 通过：GPU 预留释放，显存回落到约 15 MiB，利用率 0% |
| 凭据与临时文件清理 | 通过：临时管理员凭据、CSRF、接入码文件和安装包下载残留已清理；Worker 自身凭据仅保存在本机状态目录 |

## 八、后续仍需补充

- 本次只验证了一轮文本分类 GPU 训练；评估任务、在线推理服务、GPU 图像任务、长时间训练中断恢复和多物理机并发尚未在本次部署站上验收。
- 线上部署站仍运行此前版本 Worker 包，本工作区新增的宿主标识、运行方式、指标来源展示需要部署新版本后才会出现在线上节点详情。
- 用量账单口径、真实 Linux 容器 Worker 端到端、多物理机吞吐和后续调度增强仍按 [Stage 23 文档](../stage23/资源调度一致性修复.md) 的待办继续推进。
