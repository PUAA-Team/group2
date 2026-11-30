"""Stage 57-2：作业对比返回训练曲线（真实指标事件序列）。"""
from datetime import timedelta

from model_platform.database import new_id, utcnow
from model_platform.job_models import Execution, ExecutionEvent
from test_stage46_1_failed_mock_job_badge import seed_node
from test_stage57_1_job_compare import fixtures


def seed_events(app, job_id, node_id, device_id, rows):
    """直建一条执行记录与若干事件行；rows 为 (seq, type, payload)。"""
    with app.state.sessions() as db:
        execution = Execution(id=new_id("exe"), job_id=job_id, node_id=node_id, device_id=device_id,
                              lease_until=utcnow() + timedelta(seconds=600),
                              started_at=utcnow() - timedelta(seconds=60),
                              finished_at=utcnow())
        db.add(execution)
        db.flush()
        for seq, kind, payload in rows:
            db.add(ExecutionEvent(id=f"{execution.id}:{seq}", execution_id=execution.id,
                                  seq=seq, type=kind, payload=payload))
        db.commit()


def test_compare_returns_curves_from_metric_events(app, admin, workspace):
    base, jobs, _ = fixtures(app, admin, workspace)
    node_id, device_id = seed_node(app, workspace, "节点甲", ["NVIDIA GeForce RTX 4090"])
    seed_events(app, jobs[0], node_id, device_id, [
        (1, "metric", {"epoch": 3, "loss": 0.9, "val_loss": 1.0, "accuracy": 0.7, "val_accuracy": 0.68}),
        (2, "log", {"message": "epoch 3 done"}),
        (3, "metric", {"epoch": 1, "loss": 2.1, "val_loss": 2.2, "accuracy": 0.5, "val_accuracy": 0.48}),
        (4, "metric", {"epoch": 2, "loss": 1.4, "accuracy": 0.6}),
        (5, "metric", {"loss": 1.0}),
    ])
    result = admin.get(base + "/jobs/compare", params=[("job_ids", value) for value in jobs])
    assert result.status_code == 200, result.text
    curves = result.json()["data"]["curves"]
    assert len(curves) == 2
    # 按 epoch 升序（与写入顺序无关）、日志事件与无 epoch 的指标事件跳过。
    assert [point["epoch"] for point in curves[0]] == [1, 2, 3]
    assert curves[0][0] == {"epoch": 1, "loss": 2.1, "val_loss": 2.2, "accuracy": 0.5, "val_accuracy": 0.48}
    # 缺失的指标键记 null、不补零。
    assert curves[0][1] == {"epoch": 2, "loss": 1.4, "val_loss": None, "accuracy": 0.6, "val_accuracy": None}
    # 无执行记录的作业返回空数组（后端不编造曲线）。
    assert curves[1] == []


def test_compare_curves_empty_when_no_events(app, admin, workspace):
    base, jobs, _ = fixtures(app, admin, workspace)
    result = admin.get(base + "/jobs/compare", params=[("job_ids", value) for value in jobs])
    assert result.status_code == 200, result.text
    assert result.json()["data"]["curves"] == [[], []]
