from contextlib import ExitStack

from test_device_purposes import attach, claim, data
from test_jobs import fake_artifact, prepare, submit


def config(admin, **changes):
    value = data(admin.get("/api/v1/admin/settings"))
    revision = value.pop("revision")
    value.update(changes)
    return data(admin.patch("/api/v1/admin/settings", headers={"If-Match": str(revision)}, json=value))


def test_inference_reserved_capacity_bypasses_training_quota_and_is_capped(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    assert data(admin.get("/api/v1/admin/settings"))["inference_reserved_jobs"] == 2
    with ExitStack() as stack:
        train_worker, _, _ = attach(app, admin, workspace, stack, "模型产出节点")
        training = submit(admin, base, {**payload, "name": "产出推理模型"})
        lease = claim(train_worker)
        assert lease is not None and lease["job_id"] == training["id"]
        execution = f"/api/worker/v1/executions/{lease['execution_id']}"
        data(train_worker.post(execution + "/events", json={"seq": 1, "type": "started", "payload": {}}))
        data(train_worker.post(execution + "/artifact", files={"file": ("artifact.zip", fake_artifact())}))
        data(train_worker.post(execution + "/finish", json={"status": "succeeded"}))
        model_version = data(admin.get(base + f"/jobs/{training['id']}"))["output_model_version_id"]

        owner = data(admin.get("/api/v1/auth/session"))["user"]
        data(admin.patch(f"/api/v1/admin/users/{owner['id']}",
                         headers={"If-Match": str(owner["revision"])},
                         json={"quota": {"gpu_count": 0, "concurrent_jobs": 0}}))
        config(admin, inference_reserved_jobs=1)
        blocked_training = submit(admin, base, {**payload, "name": "额度已满训练"})
        assert claim(train_worker) is None

        inference_a, _, policy_a = attach(app, admin, workspace, stack, "推理预留节点甲")
        inference_b, _, policy_b = attach(app, admin, workspace, stack, "推理预留节点乙")
        data(admin.post(policy_a, json={"revision": 0, "purpose": "inference"}))
        data(admin.post(policy_b, json={"revision": 0, "purpose": "inference"}))
        service_payload = {**payload, "kind": "service", "model_version_id": model_version,
                           "dataset_version_id": None, "device_kind": "cpu"}
        first_service = submit(admin, base, {**service_payload, "name": "推理服务一"})
        second_service = submit(admin, base, {**service_payload, "name": "推理服务二"})
        first_lease = claim(inference_a)
        assert first_lease is not None and first_lease["job_id"] == first_service["id"]
        assert claim(inference_b) is None
        config(admin, inference_reserved_jobs=2)
        second_lease = claim(inference_b)
        assert second_lease is not None and second_lease["job_id"] == second_service["id"]
        assert data(admin.get(base + f"/jobs/{blocked_training['id']}"))["status"] == "queued"
