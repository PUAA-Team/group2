from contextlib import ExitStack

from fastapi.testclient import TestClient

from conftest import create_group, create_user, login
from test_device_purposes import attach, data


def test_space_admin_can_read_own_resources_and_edit_device_policy_only(app, admin, workspace):
    group = create_group(
        admin,
        name="无资源权限空间管理员组",
        allow_actions=["models.read", "datasets.read", "training.read"],
        quota={"gpu_count": 2, "concurrent_jobs": 4, "storage_gib": 50},
    )
    leader = create_user(admin, account="scopeleader", group_id=group["id"])
    data(admin.post(f"/api/v1/workspaces/{workspace}/members", json={
        "user_id": leader["id"], "role": "admin",
    }))
    with TestClient(app) as client:
        login(client, "scopeleader")
        access = data(client.get(f"/api/v1/workspaces/{workspace}/access"))
        assert "resources.read" in access["actions"]
        assert "members.manage" in access["actions"]
        assert "resources.manage" not in access["actions"]

        with ExitStack() as stack:
            _, node_id, policy_path = attach(app, admin, workspace, stack, "空间自治范围节点")
            device_id = policy_path.split("/")[5]
            listing = client.get(f"/api/v1/workspaces/{workspace}/resources")
            assert listing.status_code == 200, listing.text
            assert [node["id"] for node in data(listing)] == [node_id]

            policy = data(client.get(f"/api/v1/workspaces/{workspace}/devices/{device_id}/policy"))
            updated = data(client.post(f"/api/v1/workspaces/{workspace}/devices/{device_id}/policy", json={
                "revision": policy["revision"], "enabled": True,
                "purpose": "train_eval", "allow_users": [leader["id"]],
            }))
            assert updated["purpose"] == "train_eval"
            assert updated["allow_users"] == [leader["id"]]

            node = data(admin.get(f"/api/v1/resources/nodes/{node_id}"))
            denied = client.patch(
                f"/api/v1/resources/nodes/{node_id}",
                headers={"If-Match": f'"{node["revision"]}"'},
                json={"enabled": False},
            )
            assert denied.status_code == 403
            enrollment = client.post(f"/api/v1/workspaces/{workspace}/enrollments", json={
                "workspace_id": workspace, "name": "越权接入", "platform": "linux",
                "controller_url": "http://127.0.0.1:8000", "state_dir": "/tmp/worker-test",
                "training_python": "python", "auto_approve": False,
            })
            assert enrollment.status_code == 403
