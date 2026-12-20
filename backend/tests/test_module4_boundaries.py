"""分工四的本地权限、分页和导入回归用例。"""
from datetime import timedelta
import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import create_user, login
from model_platform.database import new_id, utcnow
from model_platform.job_models import Job, ServiceKey
from model_platform.models import DatasetVersion, ModelVersion
from model_platform.services.artifact_files import validate_tensor_layout
from test_controlled_model_upload import make_weights_zip
from test_result_views import fixtures


def test_external_results_belong_to_the_submitting_key(app, admin, workspace):
    base, _, service = fixtures(app, admin, workspace)
    url = "/api/inference/v1/services/" + service
    keys = base + "/service-keys"
    first, second = [admin.post(keys, json={"job_id": service, "name": name}).json()["data"] for name in ("甲", "乙")]
    auth = {"Authorization": "Bearer " + first["key"]}
    other_auth = {"Authorization": "Bearer " + second["key"]}
    call = admin.post(url + "/predict", json={"text": "本机样例"}, headers=auth).json()["data"]
    web = admin.post(base + "/jobs/" + service + "/calls", json={"text": "浏览器样例"}).json()["data"]
    result = url + "/calls/" + call["id"]
    assert admin.get(result, headers=auth).status_code == 200
    assert admin.get(result, headers=other_auth).status_code == 404
    assert admin.get(url + "/calls/" + web["id"], headers=auth).status_code == 404
    new = admin.post(keys + "/" + first["id"] + "/rotate").json()["data"]
    assert admin.get(result, headers=auth).status_code == 401
    assert admin.get(result, headers={"Authorization": "Bearer " + new["key"]}).status_code == 404
    assert admin.get(base + "/calls/" + call["id"]).status_code == 200


def test_keys_page_beyond_100_and_filtered_totals(app, admin, workspace):
    base, _, service = fixtures(app, admin, workspace)
    now = utcnow()
    other = create_user(admin)
    with app.state.sessions() as db:
        owner = db.get(Job, service).created_by
        for i in range(103):
            db.add(ServiceKey(id=new_id("key"), created_by=other["id"] if i == 102 else owner, workspace_id=workspace,
                job_id=service, name=f"样例 {i:03}", token_digest=new_id("digest"),
                created_at=now - timedelta(seconds=i), expires_at=now + timedelta(days=2),
                revoked_at=now if i == 101 else None))
        db.commit()
    url = base + "/service-keys"
    first = admin.get(url).json()
    assert len(first["data"]) == 100 and first["pagination"]["total"] == 102
    page = admin.get(url, params={"page": 6, "page_size": 20, "job_id": service, "status": "active"}).json()
    assert page["pagination"] == {"total": 101, "page_size": 20, "page": 6}
    assert [row["name"] for row in page["data"]] == ["样例 100"]
    assert "token_digest" not in page["data"][0]
    assert admin.get(url, params={"q": "样例 10", "status": "revoked"}).json()["pagination"]["total"] == 1
    assert admin.get(url, params={"q": "%"}).json()["pagination"]["total"] == 0


def test_deployment_options_without_dataset_access(app, admin, workspace):
    base, jobs, _ = fixtures(app, admin, workspace)
    with app.state.sessions() as db:
        version = db.get(ModelVersion, db.get(Job, jobs[0]).model_version_id)
        upload = base + "/models/" + version.model_id + "/versions/upload"
    v = admin.post(upload, data={"version": "可部署"}, files={"file": ("a.zip", make_weights_zip())}).json()["data"]
    user = create_user(admin, allow_actions=["models.read", "services.read", "services.write"], deny_actions=["datasets.read"])
    assert admin.post(base + "/members", json={"role": "editor", "user_id": user["id"]}).is_success
    with TestClient(app) as member:
        login(member, "member")
        assert member.get(base + "/job-options").status_code == 403
        response = member.get(base + "/job-options?models_only=true")
        assert response.status_code == 200
        options = response.json()["data"]
        assert not options["datasets"] and [m["id"] for m in options["models"]] == [v["id"]]
        assert "inference_suggestion" not in response.text
        assert member.post(base + "/jobs", json={"kind": "service", "name": "部署", "model_version_id": v["id"]}).status_code == 201


def test_import_rejects_truncated_tensor_and_duplicate_version(app, admin, workspace):
    base, jobs, _ = fixtures(app, admin, workspace)
    with app.state.sessions() as db:
        version = db.get(ModelVersion, db.get(Job, jobs[0]).model_version_id)
        url = base + "/models/" + version.model_id + "/versions/upload"
    original = make_weights_zip()
    broken = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(original)) as source, zipfile.ZipFile(broken, "w") as target:
        target.writestr("manifest.json", source.read("manifest.json"))
        target.writestr("weights.safetensors", source.read("weights.safetensors")[:-1])

    def upload(content):
        return admin.post(url, data={"version": "新权重"}, files={"file": ("sample.zip", content)})

    assert upload(broken.getvalue()).status_code == 422
    assert upload(original).status_code == 201
    duplicate = upload(original)
    assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "VERSION_EXISTS"


def test_stopped_service_cannot_issue_unusable_keys_but_keeps_history(app, admin, workspace):
    base, _, service = fixtures(app, admin, workspace)
    payload = {"job_id": service, "name": "联调"}
    key = admin.post(base + "/service-keys", json=payload).json()["data"]
    path = base + "/service-keys/" + key["id"]
    with app.state.sessions() as db:
        db.get(Job, service).status = "stopped"
        db.commit()
    assert admin.post(base + "/service-keys", json=payload).status_code == 409
    assert admin.post(path + "/rotate").status_code == 409
    assert admin.get(base + "/service-keys").json()["data"][0]["revoked_at"] is None
    assert admin.post(path + "/revoke").status_code == 200


def test_tensor_layout_checks_shape_size_and_overlaps():
    tensor = {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}
    validate_tensor_layout({"bias": tensor, "weight": {**tensor, "data_offsets": [4, 8]}}, 8)
    with pytest.raises(ValueError):
        validate_tensor_layout({"bias": {**tensor, "shape": [2]}}, 4)
    with pytest.raises(ValueError):
        validate_tensor_layout({"bias": tensor, "weight": tensor}, 8)
    with pytest.raises(ValueError):
        validate_tensor_layout({"__metadata__": {"format": "pt"}}, 0)


def test_job_options_keep_explicit_versions_beyond_latest_500(app, admin, workspace):
    base, jobs, _ = fixtures(app, admin, workspace)
    with app.state.sessions() as db:
        job = db.get(Job, jobs[0])
        model = db.get(ModelVersion, job.model_version_id)
        dataset = db.get(DatasetVersion, job.dataset_version_id)
        target = {"model_version_id": model.id, "dataset_version_id": dataset.id}
        for i in range(500):
            db.add(ModelVersion(id=new_id("mv"), model_id=model.model_id, created_by=model.created_by,
                version=f"后续权重-{i}", source_ref="test", status="available"))
            db.add(DatasetVersion(id=new_id("dv"), dataset_id=dataset.dataset_id, number=dataset.number + i + 1,
                format=dataset.format, storage_key=f"sample-{i}", filename="test.csv", sha256=dataset.sha256,
                size_bytes=10, sample_count=1, status="available"))
        db.commit()

    path = base + "/job-options"
    plain = admin.get(path).json()["data"]
    scoped = admin.get(path, params=target).json()["data"]
    for field, slot in (("models", "model_version_id"), ("datasets", "dataset_version_id")):
        assert len(scoped[field]) == len(plain[field]) == 500
        assert target[slot] not in {v["id"] for v in plain[field]}
        assert scoped[field][0]["id"] == target[slot]
        result = admin.get(base + "/job-versions", params={"kind": field, "purpose": "train", "q": target[slot]}).json()
        assert result["pagination"]["total"] == 1 and result["data"][0]["id"] == target[slot]
    limited = admin.get(path, params={**target, "models_only": True}).json()["data"]
    assert not limited["datasets"] and all(m["status"] == "available" for m in limited["models"])
