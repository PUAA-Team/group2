"""Stage 57-4：节点利用率历史时间线补温度曲线。

温度每 30 秒随心跳采样、已存进 NodeSample.metrics，但此前 history()
不返回该字段、前端 historyHtml 也不画温度线；本轮把温度接进历史接口
与时间线（第三条线，单位 °C，右侧另给 °C 刻度）。
"""
from datetime import timedelta

from model_platform.database import utcnow
from model_platform.governance_models import NodeSample
from test_governance import data
from test_jobs import node_client
from test_stage46_1_failed_mock_job_badge import seed_node


def _seed_samples(app, node_id, device_id, rows):
    """直建若干采样行；rows 为 (seq, 分钟前, metrics)。"""
    with app.state.sessions() as db:
        for seq, minutes_ago, metrics in rows:
            db.add(NodeSample(id=f"sample-57-4-{seq}", node_id=node_id, seq=seq,
                              created_at=utcnow() - timedelta(minutes=minutes_ago),
                              metrics={device_id: metrics}))
        db.commit()


def test_history_returns_temperature_c(app, admin, workspace):
    node_id, device_id = seed_node(app, workspace, "节点甲", ["NVIDIA GeForce RTX 4090"])
    _seed_samples(app, node_id, device_id, [
        (1, 2, {"utilization": 10, "used_memory_mb": 1024, "memory_mb": 24576, "temperature_c": 42}),
        (2, 1, {"utilization": 25, "used_memory_mb": 2048, "memory_mb": 24576, "temperature_c": 45}),
    ])
    path = f"/api/v1/resources/nodes/{node_id}/history?device_id={device_id}"
    points = data(admin.get(path))["points"]
    assert len(points) == 2
    assert points[0]["temperature_c"] == 42 and points[1]["temperature_c"] == 45
    # 利用率与显存口径不变。
    assert points[0]["utilization"] == 10 and points[0]["used_memory_mb"] == 1024


def test_history_temperature_missing_is_null(app, admin, workspace):
    node_id, device_id = seed_node(app, workspace, "节点甲", ["NVIDIA GeForce RTX 4090"])
    _seed_samples(app, node_id, device_id, [
        (1, 2, {"utilization": 10, "used_memory_mb": 1024, "memory_mb": 24576}),
        (2, 1, {"utilization": None}),
    ])
    path = f"/api/v1/resources/nodes/{node_id}/history?device_id={device_id}"
    points = data(admin.get(path))["points"]
    assert len(points) == 2
    # 未上报温度记 null、不编造；整行 metrics 缺失时同样不编造。
    assert points[0]["temperature_c"] is None and points[1]["temperature_c"] is None


def test_heartbeat_sample_stores_temperature(app, admin, workspace):
    with node_client(app, admin, workspace) as worker:
        node = data(admin.get("/api/v1/admin/nodes"))[0]
        device = node["devices"][1]
        assert device["kind"] == "cuda"
        beat = {"protocol_version": 1, "seq": 1, "active_executions": [],
                "metrics": [{"uuid": "cpu-test", "kind": "cpu", "name": "CPU", "memory_mb": 16000},
                            {"uuid": "GPU-test", "kind": "cuda", "name": "RTX test", "memory_mb": 8000,
                             "utilization": 20, "used_memory_mb": 400, "driver": "test",
                             "temperature_c": 42}]}
        assert worker.post("/api/worker/v1/heartbeat", json=beat).status_code == 200
        path = f"/api/v1/resources/nodes/{node['id']}/history?device_id={device['id']}"
        points = data(admin.get(path))["points"]
        assert len(points) == 1 and points[0]["temperature_c"] == 42
