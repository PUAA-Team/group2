# 自动化测试与覆盖率

## 验收约定

对推送和指向 main 的拉取请求运行前后端检查。后端测试在 `python:3.12-slim-bookworm` 容器内使用临时 SQLite 库，前端测试、类型检查与构建在 `node:22-alpine` 容器内执行。这两种基础镜像与发布 Dockerfile 一致。

后端按认证与权限、数据集导入、训练作业与调度三个业务模块分别统计可执行行的覆盖率，目标均为 80%。缺失文件不能默认为已覆盖。前端记录 Node 实际加载的 live 和 js 业务脚本覆盖率，Vue 单文件组件由构建验证。测试结果和覆盖率报告保存在 test-results，失败时也尽可能保留诊断材料。

## 在 Windows 本地复现

从仓库根目录打开 PowerShell。使用 Python 3.12 或 3.13、Node.js 24 和 Git for Windows 自带的 Bash。首次安装或依赖清单变化时执行以下命令。已有符合版本的虚拟环境可直接复用。

```powershell
python -m venv runtime/.venv
.\runtime\.venv\Scripts\python.exe -m pip install -r backend/requirements-test.txt
.\runtime\.venv\Scripts\python.exe -m pip check
npm.cmd ci --prefix frontend/web --cache ./runtime/npm-cache --no-audit --no-fund
```

如果 Windows 的默认临时路径很长，创建预置数据时出现 HTTP 500 且日志包含 `FileNotFoundError`，可在当前 PowerShell 窗口先指定较短的临时目录，再运行下方测试。关闭窗口后设置失效。

```powershell
New-Item -ItemType Directory -Force -Path runtime/temp | Out-Null
$env:TEMP = (Resolve-Path runtime/temp).Path
$env:TMP = $env:TEMP
```

日常回归只需执行以下三条命令。每条命令都应返回 0。

```powershell
.\runtime\.venv\Scripts\python.exe scripts/ci_tests.py backend
.\runtime\.venv\Scripts\python.exe scripts/ci_tests.py frontend
npm.cmd run build --prefix frontend/web
```

后端测试子进程移除继承的 `MT_*` 配置。应用夹具在 pytest 分配的临时目录中为各用例创建 SQLite 库。测试不要求 D 盘、Docker 或 GPU。Windows 会跳过依赖 Linux `/proc` 的退出进程检查。新检出时 Git 按 [.gitattributes](../../.gitattributes) 保留部署脚本的 LF 换行，已有工作区可用 `git ls-files --eol deploy/server/*.sh` 检查工作副本是否为 `w/lf`。

前端依赖从 `frontend/web` 安装，Node 从 `frontend` 自动发现 `tests` 和 `design-review` 的用例。构建会生成被 Git 忽略的 `frontend/web/dist`，后端首页会优先使用该目录中的 Vue 页面。

## 统计范围与报告

[测试入口](../../scripts/ci_tests.py)中的 MODULES 定义后端文件清单。以下路径相对 `backend/src/model_platform`。按每组已执行行数之和除以可执行行数之和，使用未取整结果比较门槛。模块拆分或改名时应同步审查清单。

| 模块 | 计入的文件 |
| --- | --- |
| 认证与权限 | `api/auth.py`、`services/identity.py`、`permissions.py` |
| 数据集导入 | `api/datasets.py`、`services/datasets.py`、`services/dataset_files.py`、`services/dataset_mapping.py` |
| 训练作业与调度 | `api/jobs.py`、`services/jobs.py`、`services/scheduler.py` |

在 GitHub 的 Actions 中选择 [Test and release control image](../../.github/workflows/ci.yml)，按提交 SHA 查找运行。推送分支、向 main 发起或更新 PR 均会触发测试。只有 main 的推送会在前后端测试都成功后构建并推送镜像。手动触发只运行测试。检查摘要列出统计结果，Artifacts 保留 14 天。

| 下载包 | 本地对应目录 | 查看内容 |
| --- | --- | --- |
| backend-reports | `test-results/backend/` | `junit.xml` 用例结果、`summary.md` 模块统计、`html/index.html` 逐行报告、`coverage.xml` 与 `coverage.json` |
| frontend-reports | `test-results/frontend/` | `junit.xml` 用例结果、`summary.md` 前端统计、`lcov.info` 逐行记录 |

## 合入与发布边界

先查看失败步骤的日志和对应提交的报告。测试失败时修复用例或业务后重跑，覆盖率不足时根据逐行报告补充业务场景。由仓库维护者决定是否在 main 规则中要求 `Backend tests and coverage` 和 `Frontend tests and Vue build` 两项检查通过。

`Build and validate control image` 使用 `needs: [backend, frontend]`，任何一个测试 job 失败或跳过时均不会构建或推送镜像。该 job 在 PR 和 main 推送时运行。它先构建本地镜像，使用临时 PostgreSQL 17 执行迁移并启动同一个镜像，检查 `/readyz` 和编译后的 Vue 首页。仅 main 推送检查通过后，将完整提交 SHA、`main` 和 `latest` 标签推送到 GHCR。旧版独立发布工作流已删除，以免绕过测试。推送镜像不等于服务器部署，服务器更新仍由现有部署流程控制。带数据升级、备份恢复和真实训练仍需独立验收。

容器测试与 Dockerfile 共用基础镜像和依赖锁文件。后端测试额外安装覆盖率工具，前端测试容器额外安装 Python 以汇总报告。单元与接口用例继续使用临时 SQLite，故 PostgreSQL 的迁移、并发和上线验收尚未被本工作流覆盖。
