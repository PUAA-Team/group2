"""Stage 60-3：作业对比训练曲线返回全部数值指标（不只 loss/accuracy）。"""
from test_stage46_1_failed_mock_job_badge import seed_node
from test_stage57_1_job_compare import fixtures
from test_stage57_2_training_curves import seed_events


def test_compare_curves_include_all_numeric_metrics(app, admin, workspace):
    base, jobs, _ = fixtures(app, admin, workspace)
    node_id, device_id = seed_node(app, workspace, "节点甲", ["NVIDIA GeForce RTX 4090"])
    seed_events(app, jobs[0], node_id, device_id, [
        (1, "metric", {"epoch": 1, "step": 10, "loss": 2.0, "val_loss": 2.1, "accuracy": 0.5,
                       "val_accuracy": 0.48, "f1": 0.4, "val_f1": 0.38, "note": "首轮"}),
        (2, "metric", {"epoch": 2, "step": 20, "loss": 1.2, "accuracy": 0.7, "f1": 0.65}),
        (3, "metric", {"epoch": 3, "step": 30, "loss": float("inf"), "accuracy": 0.8, "f1": 0.9}),
        (4, "log", {"message": "done"}),
    ])
    result = admin.get(base + "/jobs/compare", params=[("job_ids", value) for value in jobs])
    assert result.status_code == 200, result.text
    curves = result.json()["data"]["curves"]
    assert len(curves) == 2
    # 新数值指标随事件带出；step 不是指标不进曲线；字符串键不进曲线。
    assert curves[0][0] == {"epoch": 1, "loss": 2.0, "val_loss": 2.1, "accuracy": 0.5,
                            "val_accuracy": 0.48, "f1": 0.4, "val_f1": 0.38}
    # 本轮缺失的指标键记 null、不补零；各点键集合取全作业并集、形状统一。
    assert curves[0][1] == {"epoch": 2, "loss": 1.2, "val_loss": None, "accuracy": 0.7,
                            "val_accuracy": None, "f1": 0.65, "val_f1": None}
    # 非有限值同样记 null（后端不把 inf 写进曲线）。
    assert curves[0][2] == {"epoch": 3, "loss": None, "val_loss": None, "accuracy": 0.8,
                            "val_accuracy": None, "f1": 0.9, "val_f1": None}
    # 无执行记录的作业返回空数组（后端不编造曲线）。
    assert curves[1] == []
