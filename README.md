# 大模型集成训练平台

面向团队的模型实验平台，将数据集管理、模型训练、评估和推理放在同一个工作空间。平台把任务控制面与实际执行的 Worker 分开：没有 GPU 也可以启动控制端、管理资产，并用模拟节点演示调度；需要真实训练或推理时，另行注册具备对应运行环境的 Worker。

## 功能

| 模块 | 可完成的工作 |
| --- | --- |
| 数据 | 本地文件或 Hugging Face 导入、数据集与版本管理、清洗、划分、标注 |
| 实验 | 文本与图像分类、可用 CUDA 环境下的 Qwen LoRA 微调；配置任务、排队、查看日志和训练指标 |
| 结果 | 选择实际模型产物版本，评估并对比实验；查看混淆矩阵，导出评估对比；创建内部推理服务 |
| 治理 | 工作空间和成员角色、资源与配额、策略和审计；独立模拟节点演示资源分配 |
| 助手 | 在训练页面查看平台上下文、获取配置建议与失败诊断；可选模型连接受独立的数据外发审批约束 |

模拟训练会产生演示用状态和日志，不训练模型、不生成权重，也不能替代真实评估。

## 架构

```text
浏览器（Vue） ── REST ──> FastAPI 控制端 ──> PostgreSQL / 本地开发 SQLite
                            │
                            └───────────> 运行时文件（数据、日志、模型产物）
独立 Worker ── 领取 / 心跳 / 结果回传 ──────┘
```

控制端负责认证、业务权限、任务校验、配额和调度；Worker 主动连接控制端，按任务类型在对应环境中执行。部署可使用 Nginx 作为入口。详见[系统架构说明书](docs/架构调研和设计/系统架构设计说明书.md)。

## 本地启动

需要 Python 3.12+、Node.js 22+、npm。以下命令从仓库根目录执行，适用于 Bash；启动命令在子 Shell 中隔离数据库配置，使用新的 SQLite 运行目录，不会改动当前 Shell 中其他项目的配置。

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r backend/requirements.lock.txt
npm ci --prefix frontend/web
npm run build --prefix frontend/web

(
  unset MT_DATABASE_URL
  export MT_RUNTIME_DIR="$(mktemp -d)"
  export PYTHONPATH="$PWD/backend/src"
  python -m model_platform.cli migrate
  MT_ALLOW_BROWSER_SETUP=1 python -m uvicorn model_platform.main:create_app --factory --host 127.0.0.1 --port 8000
)
```

打开 [本地平台](http://127.0.0.1:8000/) 创建首个管理员；首次设置完成后，重启时移除 `MT_ALLOW_BROWSER_SETUP=1`，不要在公网开启初始化。可检查 [/healthz](http://127.0.0.1:8000/healthz) 和 [/readyz](http://127.0.0.1:8000/readyz)；本地接口浏览入口为 [/docs](http://127.0.0.1:8000/docs)。开发前端时可用 `npm run dev --prefix frontend/web` 启动 Vite；Windows 命令见 [开发指引](AGENTS.MD)。

第一次体验可在工作空间创建模拟节点，导入或选择示例数据，创建显式标记为「模拟训练」的任务，观察排队、资源分配和日志。要获得真实模型产物，改用符合任务需求的 CPU/CUDA Worker，注册并审核后以真实任务提交。参见 [训练运行与验收](docs/stage23-training/运行与验收.md)。

## 测试与发布

```bash
python -m pip install -r backend/requirements-test.txt
npm ci --prefix frontend/web
python scripts/ci_tests.py backend
python scripts/ci_tests.py frontend
npm run build --prefix frontend/web
```

[CI 工作流](.github/workflows/ci.yml) 检查后端、前端及 PostgreSQL 迁移等；对符合条件的提交验证控制端镜像，并在主分支验证通过后发布至 GHCR。**发布镜像不代表服务器已部署。** 服务端运维参见 [Compose 配置](deploy/server/compose.yaml)、[部署参数样例](deploy/server/.env.example)和[备份恢复手册](docs/PostgreSQL备份恢复演练.md)。生产环境应独立配置 HTTPS、可信来源、凭据和备份；不要将运行数据、密钥或 `.env` 提交到仓库。

## 代码与文档

| 路径 | 内容 |
| --- | --- |
| [`backend/`](backend/) | FastAPI 控制端、Alembic 迁移、API 与业务测试 |
| [`frontend/web/`](frontend/web/) | Vue 3 / TypeScript / Vite 正式前端 |
| [`frontend/live/`](frontend/live/) | Vue 复用的业务页面及旧入口 |
| [`worker/`](worker/) | Worker 注册、领取任务、训练评估器与结果回传 |
| [`deploy/server/`](deploy/server/) | 容器镜像、Compose、网关和运维脚本 |
| [`docs/`](docs/ReadMe.md) | 设计、接口、运行与验收记录 |

提交前请阅读 [开发指引](AGENTS.MD)：先提规范，再提交小范围变更，附相应测试结果，从独立分支创建 PR。不要把示例、候选功能或历史部署记录当作当前环境的运行证明。
