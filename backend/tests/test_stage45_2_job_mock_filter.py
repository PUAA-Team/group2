"""Stage 45-2 作业列表 mock 筛选：GET /jobs 增加 mock 查询参数，按 result.mock
筛选演示/真实作业；mock=false 时无标记、空 result、NULL result 的作业都算
非演示；与 failure_type 组合过滤；mock 条件双口径可编译。"""
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

from model_platform.job_models import Job
from model_platform.services.job_failures import mock_condition
from test_stage24_5_job_failures import data, seed_failed
from test_jobs import prepare


def _seed(app, workspace, model_version_id, dataset_version_id):
    return seed_failed(app, workspace, model_version_id, dataset_version_id, [
        ("演示训练", "train", "succeeded", None, {"mock": True, "accuracy": 0.9}, 10),
        ("演示失败", "train", "failed", "CUDA out of memory", {"mock": True, "failure_code": "OUT_OF_MEMORY"}, 11),
        ("真实训练", "train", "succeeded", None, {"accuracy": 0.8}, 12),
        ("真实显存爆了", "train", "failed", "", {"failure_code": "OUT_OF_MEMORY"}, 13),
        ("无结果作业", "train", "succeeded", None, {}, 14),
        ("空结果作业", "train", "succeeded", None, None, 15),
    ])


def test_jobs_mock_filter(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    _seed(app, workspace, payload["model_version_id"], payload["dataset_version_id"])
    base = f"/api/v1/workspaces/{workspace}/jobs"
    # 不传 mock 不过滤
    result = admin.get(base)
    assert [row["name"] for row in data(result)] == [
        "空结果作业", "无结果作业", "真实显存爆了", "真实训练", "演示失败", "演示训练"]
    assert result.json()["pagination"]["total"] == 6
    # mock=true 只返回演示作业
    result = admin.get(base, params={"mock": "true"})
    assert [row["name"] for row in data(result)] == ["演示失败", "演示训练"]
    assert result.json()["pagination"]["total"] == 2
    # mock=false 只返回非演示作业：无标记、空 result、NULL result 都算非演示
    result = admin.get(base, params={"mock": "false"})
    assert [row["name"] for row in data(result)] == [
        "空结果作业", "无结果作业", "真实显存爆了", "真实训练"]
    assert result.json()["pagination"]["total"] == 4


def test_jobs_mock_filter_combines_with_failure_type(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    _seed(app, workspace, payload["model_version_id"], payload["dataset_version_id"])
    base = f"/api/v1/workspaces/{workspace}/jobs"
    rows = data(admin.get(base, params={"failure_type": "out_of_memory", "mock": "true"}))
    assert [row["name"] for row in rows] == ["演示失败"]
    rows = data(admin.get(base, params={"failure_type": "out_of_memory", "mock": "false"}))
    assert [row["name"] for row in rows] == ["真实显存爆了"]
    rows = data(admin.get(base, params={"failure_type": "out_of_memory"}))
    assert [row["name"] for row in rows] == ["真实显存爆了", "演示失败"]


def test_mock_condition_compiles_for_sqlite_and_postgresql():
    for mock in (True, False):
        query = select(Job).where(mock_condition(mock))
        for dialect in (sqlite.dialect(), postgresql.dialect()):
            # 仅断言可编译（JSON 路径以绑定参数形式出现，不进 SQL 文本）
            str(query.compile(dialect=dialect))
    sqlite_sql = str(select(Job).where(mock_condition(True)).compile(dialect=sqlite.dialect()))
    assert "JSON_EXTRACT" in sqlite_sql
    pg_sql = str(select(Job).where(mock_condition(True)).compile(dialect=postgresql.dialect()))
    assert "->>" in pg_sql
