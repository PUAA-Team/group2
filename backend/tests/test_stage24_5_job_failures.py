"""Stage 24-5 训练作业失败原因聚合：错误类型分组计数、空错误兜底、详情页错误摘要。"""
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import create_user, login
from model_platform.database import new_id
from model_platform.job_models import Job
from model_platform.models import User
from model_platform.services.job_failures import classify_failure, latest_error_line
from test_jobs import prepare


def data(result, expected=200):
    assert result.status_code == expected, result.text
    return result.json()["data"]


def seed_failed(app, workspace, model_version_id, dataset_version_id, rows):
    """rows: (name, kind, status, error, result, day)；时间取 UTC 当天，便于断言先后。"""
    with app.state.sessions() as db:
        actor = db.scalar(select(User).where(User.account == "owner"))
        ids = []
        for name, kind, status, error, result, day in rows:
            moment = datetime(2026, 11, day, 10, tzinfo=timezone.utc)
            job = Job(id=new_id("job"), workspace_id=workspace, created_by=actor.id, name=name,
                      kind=kind, status=status, model_version_id=model_version_id,
                      dataset_version_id=dataset_version_id, error=error, result=result,
                      created_at=moment)
            db.add(job); ids.append(job.id)
        db.commit()
    return ids


def test_classify_failure_codes_stages_text_and_empty():
    assert classify_failure(SimpleNamespace(result={"failure_code": "OUT_OF_MEMORY"}, error="")) == ("out_of_memory", "显存不足")
    assert classify_failure(SimpleNamespace(result={"failure_stage": "artifact_upload"}, error="x")) == ("artifact_upload", "产物上传失败")
    assert classify_failure(SimpleNamespace(result={}, error="CUDA out of memory")) == ("out_of_memory", "显存不足")
    assert classify_failure(SimpleNamespace(result={}, error="训练子进程异常退出，请查看 Worker 执行日志")) == ("worker_error", "节点异常")
    assert classify_failure(SimpleNamespace(result={}, error="")) == ("empty_error", "未记录原因")
    assert classify_failure(SimpleNamespace(result={}, error=None)) == ("empty_error", "未记录原因")
    assert classify_failure(SimpleNamespace(result={}, error="某种没见过的报错")) == ("unclassified", "未分类")
    assert latest_error_line("第一行错误\n第二行详情") == "第一行错误"
    assert latest_error_line("") is None
    assert latest_error_line("   \n  ") is None
    assert len(latest_error_line("x" * 300)) == 200


def test_failure_summary_groups_by_error_type(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    ids = seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], [
        ("显存爆了1", "train", "failed", "CUDA out of memory", {}, 10),
        ("显存爆了2", "train", "failed", "", {"failure_code": "OUT_OF_MEMORY"}, 11),
        ("超时任务", "train", "failed", "执行超时：等待节点回包超过 600 秒", {}, 12),
        ("没写原因", "train", "failed", "", {}, 13),
        ("已完成", "train", "succeeded", None, {}, 14),
    ])
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary"))
    assert summary["total_failed"] == 4
    by_type = {group["error_type"]: group for group in summary["groups"]}
    assert by_type["out_of_memory"]["count"] == 2
    assert by_type["out_of_memory"]["first_seen_at"].startswith("2026-11-10T10:00:00")
    assert by_type["out_of_memory"]["last_seen_at"].startswith("2026-11-11T10:00:00")
    assert by_type["out_of_memory"]["latest_job_id"] == ids[1]
    assert by_type["out_of_memory"]["latest_job_name"] == "显存爆了2"
    assert by_type["out_of_memory"]["latest_error"] is None  # 该条 error 为空，只剩 failure_code
    assert by_type["timeout"]["count"] == 1
    assert by_type["timeout"]["latest_error"] == "执行超时：等待节点回包超过 600 秒"
    assert by_type["empty_error"]["count"] == 1
    assert by_type["empty_error"]["latest_error"] is None
    # 数量多的组排在前面
    assert summary["groups"][0]["error_type"] == "out_of_memory"


def test_failure_summary_kind_filter(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], [
        ("训练失败", "train", "failed", "CUDA out of memory", {}, 10),
        ("评估失败", "evaluate", "failed", "数据标签缺失", {}, 11),
    ])
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary", params={"kind": "train"}))
    assert summary["total_failed"] == 1
    assert summary["groups"][0]["error_type"] == "out_of_memory"
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary", params={"kind": "evaluate"}))
    assert summary["total_failed"] == 1
    assert summary["groups"][0]["error_type"] == "input_error"


def test_failure_summary_empty_workspace(app, admin, workspace):
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary"))
    assert summary == {"total_failed": 0, "real_failed": 0, "groups": [], "mock_group": None}


def test_failure_detail_on_job_view(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    ids = seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], [
        ("显存爆了1", "train", "failed", "CUDA out of memory\n第二行", {}, 10),
        ("显存爆了2", "train", "failed", "CUDA out of memory", {}, 12),
    ])
    detail = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/{ids[1]}"))
    failure = detail["failure"]
    assert failure["error_type"] == "out_of_memory"
    assert failure["error_label"] == "显存不足"
    assert failure["failed_at"].startswith("2026-11-12T10:00:00")
    # 同类型首次出现是 11 月 10 日那条，不是本条
    assert failure["first_seen_at"].startswith("2026-11-10T10:00:00")
    assert failure["latest_error"] == "CUDA out of memory"
    # 非失败作业不带 failure 摘要
    with app.state.sessions() as db:
        actor = db.scalar(select(User).where(User.account == "owner"))
        ok = Job(id=new_id("job"), workspace_id=workspace, created_by=actor.id, name="已完成",
                 kind="train", status="succeeded", model_version_id=payload["model_version_id"],
                 dataset_version_id=payload["dataset_version_id"])
        db.add(ok); db.commit(); ok_id = ok.id
    assert "failure" not in data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/{ok_id}"))


def test_failure_summary_requires_workspace_access(app, admin, workspace):
    create_user(admin)
    with TestClient(app) as member:
        login(member, "member")
        # 非成员按既有口径返回 404（不泄露空间存在），与 /jobs 列表一致
        assert member.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary").status_code == 404
