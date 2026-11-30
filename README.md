# 大模型集成训练平台（模训平台）

面向企业与开发团队内部使用的大模型集成训练平台：数据准备、模型选择、训练配置、任务执行、结果判断、内部推理服务，以及管理侧的资产、用户组与个人权限、资源与审计。支持文本分类、图像分类、小型 Qwen LoRA 微调，并接入真实大模型 API 完成智能标注、智能参数推荐与智能日志解释。

详细项目资料与阶段进度见 [docs/ReadMe.md](docs/ReadMe.md)，各阶段实施与验收见 `docs/stage*/`。

## 目录结构

| 目录 | 说明 |
| --- | --- |
| `backend/` | 后端：FastAPI + SQLAlchemy + Alembic，入口 `backend/src/model_platform/` |
| `frontend/web/` | 前端工程化入口：Vue 3 + TypeScript + Vite（当前主入口，产物 `frontend/web/dist/` 不提交） |
| `frontend/live/` | 既有原生 ES Module 页面渲染器（20+ 页面，逐页迁移为 Vue SFC；单测仍在此） |
| `frontend/`（其余） | 原型与设计样例（`8765` 原型、`design-review` 视觉样例，仅作对照） |
| `worker/` | 训练 Worker：数据准备、训练执行、推理、硬件探测与节点心跳 |
| `deploy/server/` | 线上部署：Docker Compose、网关模板、备份/恢复脚本与 systemd 定时器 |
| `scripts/` | 核心运维与验证脚本（部署、QA、公开实验、模型拉取等；见下文“脚本治理”） |
| `docs/` | 项目资料、阶段文档与 OpenAPI 导出 |

## 快速启动（本地开发）

前置：Python 3.12、Node.js 22。

```bash
# 1. 后端：创建虚拟环境并安装依赖
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt

# 2. 初始化运行目录并执行迁移（首次）
export MT_RUNTIME_DIR=/tmp/mt-runtime
PYTHONPATH=backend/src .venv/bin/python -m model_platform.cli migrate

# 3. 启动后端（http://127.0.0.1:8000）
PYTHONPATH=backend/src .venv/bin/python -m uvicorn model_platform.main:create_app \
  --factory --host 127.0.0.1 --port 8000

# 4. 前端开发服务器（另开终端，后端须先启动；访问 http://127.0.0.1:5173/）
cd frontend/web
npm install
npm run dev
```

首次访问需在页面完成初始化设置并创建管理员账号（`MT_ALLOW_BROWSER_SETUP=1` 时允许浏览器端初始化）；也可以用 CLI 创建管理员：

```bash
PYTHONPATH=backend/src .venv/bin/python -m model_platform.cli bootstrap-admin
```

生产构建（`frontend/web/dist/`，后端检测到即提供 Vue 应用，否则回退 `frontend/live/`）：

```bash
cd frontend/web && npm run build
```

## 环境变量

后端配置见 `backend/src/model_platform/config.py`，关键变量：

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `MT_RUNTIME_DIR` | 运行数据目录（数据库、存储、日志），**必须为绝对路径** | `D:/model-training-demo/backend-runtime`（Windows 历史默认值，Linux 请显式设置） |
| `MT_DATABASE_URL` | 数据库连接串（未设置时用 `MT_RUNTIME_DIR` 下的 SQLite） | SQLite |
| `MT_ALLOWED_ORIGINS` | 允许的跨域来源，逗号分隔 | `http://127.0.0.1:8000,http://localhost:8000,http://127.0.0.1:8765,http://localhost:8765` |
| `MT_SECURE_COOKIE` | 设为 `1` 时 Cookie 仅 HTTPS | `0` |
| `MT_CSRF_SECRET` | CSRF 与密码重置码 HMAC 密钥（生产必须设置） | 空 |
| `MT_ALLOW_BROWSER_SETUP` | 设为 `1` 时允许浏览器端初始化 | `0` |
| `MT_PASSWORD_RESET_CODE_MINUTES` | 管理员签发的一次性密码重置码有效期（分钟） | `15` |
| `MT_WORKER_CREDENTIAL_DAYS` | Worker 凭据有效期（天） | `90` |
| `MT_ENABLE_LOCAL_WORKER` | 设为 `1` 时启用本机 Worker | `0` |
| `MT_LOCAL_CONTROLLER_URL` | 本机 Worker 连接的控制端地址 | `http://127.0.0.1:8000` |
| `MT_TORCH_PYTHON` / `MT_LLM_PYTHON` | 训练 / 大模型推理所用的 Python 解释器 | Windows 历史默认值，Linux 请显式设置 |
| `MT_MODEL_CACHE` | 模型权重缓存目录（Hugging Face） | Windows 历史默认值，Linux 请显式设置 |

部署侧（`deploy/server/`）另需：`RELEASE_ID`、`PUBLIC_HOST`、`PUBLIC_PORT`（默认 `5488`）、`TLS_IP`、`RUNTIME_DIR`、`MT_PUBLIC_ORIGIN`、`MT_SECURE_COOKIE`、`MT_DATABASE_PASSWORD` 等，见 `deploy/server/compose.yaml`。

## 测试

```bash
# 后端全量测试（SQLite）
cd backend && ../.venv/bin/python -m pytest -q

# 前端 live/ 单测
cd frontend && node --test --test-isolation=none

# 前端 web/ 构建 + 类型检查（改动 frontend/web/ 时必跑）
cd frontend/web && npm run build
```

三边都通过才算一个阶段完成。涉及表结构变更时，在 `backend/migrations/versions/` 新增可顺序升级的 Alembic 迁移脚本，并验证升降级往返。

## 线上部署架构

部署在 `8.152.206.86`，入口 `https://<PUBLIC_HOST>:5488`（网关反代）。`deploy/server/compose.yaml` 定义：

```text
                    ┌─────────────┐
                    │   gateway   │  nginx:1.30.8-alpine，:5488 → :8080
                    │  (HSTS/CSP) │  健康检查 wget 探 /readyz
                    └──────┬──────┘
                           │
              ┌────────────┼────────────┐
              ▼            ▼            ▼
           ┌─────┐   ┌──────────┐  ┌──────────┐
           │ api │   │operations│  │    db    │
           │:8000│   │  任务编排 │  │postgres:17│
           └─────┘   └──────────┘  └──────────┘
              ▲                          ▲
              │ migrate（启动前执行迁移） │
              └──────────────────────────┘
```

- `api`（`127.0.0.1:18000` 映射容器内 `8000`）、`operations`、`migrate` 共用控制端镜像（`deploy/server/Dockerfile` 多阶段构建：`node:22-alpine` 编译前端 + Python 运行）；`db` 为 PostgreSQL 17，应用库 `model_platform`。
- `db` / `gateway` 均 `cap_drop: [ALL]` + `no-new-privileges`（按需保留最小能力），网关配置为 `.template` 经 envsubst 渲染。
- 备份：`deploy/server/backup.sh`（每日 03:00 systemd 定时器，见 `model-platform-backup.service/.timer`），恢复用 `deploy/server/restore.sh`（摘要校验、逐表行数与存储文件数校验，通过后才重启）。证书续期见 `model-platform-certificate.service/.timer`。
- **部署规则**：生产端口 `5488` 不动；新版本先在本地跑通测试，合并 main 与上线均须逐次确认；Demo 版可用独立端口 `5489`、独立 compose 项目名、独立 runtime 目录与数据库卷，与生产隔离，在服务器上用仓库源码本地 `docker build`（不走 GitHub 镜像）。

## 文档

- 项目资料索引与当前进度：[docs/ReadMe.md](docs/ReadMe.md)
- 后续功能待办：[docs/后续功能待办.md](docs/后续功能待办.md)
- 真实版本开发路线图：[docs/真实版本开发路线图.md](docs/真实版本开发路线图.md)
- 各阶段实施与验收：`docs/stage*/实施与验收.md`，OpenAPI 导出：`docs/stage*/openapi.json`
- 前端工程说明：[frontend/web/README.md](frontend/web/README.md)

## 脚本治理

根目录 `scripts/` **仅保留核心运维与验证脚本**：部署（`deploy_stage13_*`、`package_server_release.py`、`seed_application_presets.py`、`prepare_application_upgrade.py`）、验证与 QA（`verify_*`、`qa_*`、`rollout_qwen_contract.py`）、公开实验（`prepare/run/check/build_public_experiment*`）、模型拉取（`fetch_qwen_model.py`）、演示与证书（`prepare_local_demo.py`、`cloud_gpu_demo.py`、`certificate_connect_proxy.py`、`capture_training_delivery.mjs`）与文档生成（`pdf_to_markdown.py`）。

历史答辩 PPT / Word / SRS / 用例活动图 / 设计评审对照图等一次性脚本已从主仓移除，完整内容归档在本地分支 **`archive/scripts-defense-docs-2026-11-26`**（以 Stage 22A 基线 `e16a7cf` 建分支，含 `scripts/presentations/`、`scripts/research_revision/`、`scripts/srs_revision/` 及 20 个顶层文档类脚本，共 64 个文件）。需要时从该分支取回；`AGENTS.MD` 与旧阶段文档中对这些脚本的历史引用是当时的工作记录，未改写。

## 开发约定

- 每个小阶段一个独立分支 `lx/stageXX-*-<slug>`，从 GitHub 最新远程分支切出；**不合并 main，不推 main，不部署到线上**；默认只做本地提交，推送到 GitHub 须明确指示。
- 中文响应与中文注释（必要处）；前端不引入重型框架，保持原生 ESM；不将密钥或真实业务样本写入仓库。
- 每次阶段交付同步导出 OpenAPI 到 `docs/stageXX/openapi.json`，并更新 `docs/ReadMe.md` 与 `docs/后续功能待办.md`。
