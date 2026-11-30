"""Stage 26-4 失败原因分类 SQL 预筛：列表 failure_type 与聚合 error_type 先按
result.failure_code 在 SQL 层排除已明确映射到其他类型的作业，再按固定口径在
Python 侧精筛；预筛与精筛结果一致，未知类型仍 422。

31-1：生产路径（列表、聚合、单条摘要）已全部改走完整 SQL 分类
（classify_failure_sql），failure_code_prefilter 已无生产调用，随本轮删除；
直接覆盖预筛的用例改为直接覆盖完整 SQL 分类口径（与 Python 侧分类逐一对照），
接口级行为断言保留。"""
from sqlalchemy import select

from model_platform.job_models import Job
from model_platform.services.job_failures import classify_failure, classify_failure_sql
from test_jobs import prepare
from test_stage24_5_job_failures import data, seed_failed

# (name, kind, status, error, result, day)：覆盖 code 优先于文本、未知 code 落到
# 文本、stage、空错误兜底、未分类五路口径。
SEED = [
    ("码胜文本-显存", "train", "failed", "CUDA out of memory", {"failure_code": "OUT_OF_MEMORY"}, 10),
    ("码胜文本-运行", "train", "failed", "CUDA out of memory", {"failure_code": "RUNTIME_ERROR"}, 11),
    ("纯文本-显存", "train", "failed", "CUDA out of memory", {}, 12),
    ("未知码-显存", "train", "failed", "CUDA out of memory", {"failure_code": "SOME_NEW_CODE"}, 13),
    ("空错误-无码", "train", "failed", "", {}, 14),
    ("阶段-产物上传", "train", "failed", "x", {"failure_stage": "artifact_upload"}, 15),
    ("码-存储", "train", "failed", "", {"failure_code": "STORAGE_LIMIT"}, 16),
    ("未分类", "train", "failed", "某种没见过的报错", {}, 17),
]


def test_jobs_failure_type_prefilter_matches_fine_filter(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], SEED)
    # 预筛后精筛：只返回该类型；code 已映射到其他类型的作业即使错误文本命中
    # 也不能混入（failure_code 优先级最高）。
    result = admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                       params={"failure_type": "out_of_memory"})
    rows = data(result)
    assert [row["name"] for row in rows] == ["未知码-显存", "纯文本-显存", "码胜文本-显存"]
    assert result.json()["pagination"]["total"] == 3
    rows = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                          params={"failure_type": "runtime_error"}))
    assert [row["name"] for row in rows] == ["码胜文本-运行"]
    rows = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                          params={"failure_type": "empty_error"}))
    assert [row["name"] for row in rows] == ["空错误-无码"]
    rows = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                          params={"failure_type": "artifact_upload"}))
    assert [row["name"] for row in rows] == ["阶段-产物上传"]
    rows = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                          params={"failure_type": "storage_limit"}))
    assert [row["name"] for row in rows] == ["码-存储"]
    rows = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                          params={"failure_type": "unclassified"}))
    assert [row["name"] for row in rows] == ["未分类"]
    # 未知类型仍 422
    assert admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                     params={"failure_type": "no_such_type"}).status_code == 422


def test_classify_failure_sql_matches_python_classifier(app, admin, workspace):
    """直接对完整 SQL 分类断言：classify_failure_sql() 给每条种子作业算出的错误
    类型与 Python 侧 classify_failure 逐一一致（26-4 的预筛语义已由完整 SQL
    分类取代，failure_code_prefilter 随 31-1 删除）。种子覆盖 code 优先于文本、
    未知 code 落到文本、stage、空错误兜底、未分类五路口径。"""
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], SEED)
    with app.state.sessions() as db:
        jobs = {job.name: job for job in db.scalars(select(Job).where(
            Job.workspace_id == workspace, Job.status == "failed"))}
        rows = db.execute(select(
            Job.name, classify_failure_sql().label("error_type")).where(
            Job.workspace_id == workspace, Job.status == "failed")).all()
        assert len(rows) == len(SEED)
        for name, error_type in rows:
            assert error_type == classify_failure(jobs[name])[0]


def test_failure_summary_error_type_prefilter_matches(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], SEED)
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                             params={"error_type": "out_of_memory"}))
    assert summary["total_failed"] == 3
    assert [group["error_type"] for group in summary["groups"]] == ["out_of_memory"]
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                             params={"error_type": "runtime_error"}))
    assert summary["total_failed"] == 1
    # 未知类型仍 422
    assert admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                     params={"error_type": "no_such_type"}).status_code == 422
