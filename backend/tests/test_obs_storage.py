from hashlib import sha256
from http.client import HTTPSConnection
from io import BytesIO
from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from conftest import create_group, create_user, login
from model_platform.services.obs_storage import ObsStorage
from test_datasets import dataset_url


def test_sdk_uses_verified_https_and_only_object_requests(monkeypatch):
    requests = []
    payload = b"hello,obs\n"

    class Socket:
        def __init__(self):
            self.sent = bytearray()

        def sendall(self, data):
            self.sent.extend(data)

        def makefile(self, *args, **kwargs):
            requests.append(self.sent.split(b"\r\n")[0])
            body = payload if self.sent.startswith(b"GET ") else b""
            return BytesIO(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body)

        def close(self):
            pass

    def connect(connection):
        assert connection.host == "test-private.obs.cn-north-4.myhuaweicloud.com"
        assert connection._context.check_hostname
        assert connection._context.cert_store_stats()["x509_ca"] > 0
        connection.sock = Socket()

    monkeypatch.setattr(HTTPSConnection, "connect", connect)
    storage = ObsStorage("test-private", "cn-north-4", "fake-id", "fake-secret")
    assert "fake-secret" not in repr(storage)
    result = storage.verified_copy("test/example.txt", len(payload), sha256(payload).hexdigest(), upload=payload)
    assert result == payload
    assert requests == [b"PUT /test/example.txt HTTP/1.1", b"GET /test/example.txt HTTP/1.1"]


class MemoryClient:
    def __init__(self):
        self.objects = {}
        self.status = 200

    def putContent(self, bucket, key, data):
        if self.status == 200:
            self.objects[bucket, key] = data
        return SimpleNamespace(status=self.status)

    def getObject(self, bucket, key):
        content = self.objects.get((bucket, key))
        if content is None:
            return SimpleNamespace(status=404)
        return SimpleNamespace(status=200, body=SimpleNamespace(response=BytesIO(content)))

    def close(self):
        pass


@pytest.fixture
def cloud(monkeypatch):
    client = MemoryClient()
    monkeypatch.setenv("MT_OBS_BUCKET", "test-private")
    monkeypatch.setenv("MT_OBS_REGION", "cn-north-4")
    monkeypatch.setenv("MT_OBS_AK", "fake-id")
    monkeypatch.setenv("MT_OBS_SK", "fake-secret")
    monkeypatch.setattr(ObsStorage, "_client", lambda self: client)
    return client


@pytest.fixture
def uploaded(admin, workspace):
    path = dataset_url(admin, workspace) + "/versions"
    content = b"text,label\nhello,good\n"
    version = admin.post(path, files={"file": ("sample.csv", content)}).json()["data"]
    return path, version, content


def test_backup_and_verified_download(admin, workspace, uploaded, cloud, monkeypatch):
    path, version, content = uploaded
    url = f"{path}/{version['id']}/obs-backup"
    assert admin.get(path).json()["data"][0]["obs_verified_at"] is None
    assert admin.get(url).json()["error"]["code"] == "OBS_MISSING"
    for _ in range(2):
        result = admin.post(url)
        assert result.status_code == 200, result.text
        assert result.json()["data"]["sha256"] == sha256(content).hexdigest()
    key = f"workspaces/{workspace}/datasets/{version['dataset_id']}/{version['id']}.csv"
    assert cloud.objects == {("test-private", key): content}
    listed = admin.get(path).json()["data"][0]
    assert listed["obs_enabled"] and listed["obs_verified_at"]
    assert admin.get(url).content == content
    cloud.objects["test-private", key] = b"x" * len(content)
    assert admin.get(url).json()["error"]["code"] == "OBS_INTEGRITY"
    monkeypatch.setenv("MT_OBS_BUCKET", "another-bucket")
    assert admin.get(path).json()["data"][0]["obs_verified_at"] is None
    monkeypatch.delenv("MT_OBS_SK")
    assert "obs_enabled" not in admin.get(path).json()["data"][0]
    assert admin.post(url).status_code == 503
    assert admin.get(url).status_code == 503
    assert admin.get(f"{path}/{version['id']}/preview").status_code == 200


def test_failure_is_safe_and_retryable(admin, uploaded, cloud, monkeypatch, settings):
    path, version, content = uploaded
    url = f"{path}/{version['id']}/obs-backup"
    cloud.status = 403
    assert admin.post(url).json()["error"]["code"] == "OBS_DENIED"
    cloud.status = 200
    with monkeypatch.context() as patch:
        def offline(*args):
            raise OSError("fake-secret")
        patch.setattr(cloud, "getObject", offline)
        error = admin.post(url)
        assert error.status_code == 502 and "fake-secret" not in error.text
    assert not admin.get(path).json()["data"][0]["obs_verified_at"]
    with monkeypatch.context() as patch:
        def corrupt(*args):
            return SimpleNamespace(status=200, body=SimpleNamespace(response=BytesIO(b"changed")))
        patch.setattr(cloud, "getObject", corrupt)
        assert admin.post(url).json()["error"]["code"] == "OBS_INTEGRITY"
        assert not admin.get(path).json()["data"][0]["obs_verified_at"]
    assert admin.post(url).status_code == 200
    next(settings.storage_dir.rglob("*.csv")).write_bytes(b"broken")
    assert admin.post(url).status_code == 409
    assert admin.get(url).content == content


def test_wrong_scope_and_viewer_cannot_upload(admin, app, workspace, uploaded, cloud):
    path, version, content = uploaded
    url = f"{path}/{version['id']}/obs-backup"
    other = admin.post("/api/v1/workspaces", json={"name": "其他空间"}).json()["data"]["id"]
    for wrong in [url.replace(workspace, other), url.replace(version["dataset_id"], "unknown")]:
        assert admin.post(wrong).status_code == admin.get(wrong).status_code == 404
    user = create_user(admin, group_id=create_group(admin)["id"])
    with TestClient(app) as member:
        login(member, "member")
        assert member.get(url).status_code == 404
        assert member.post(url).status_code == 404
        result = admin.post(f"/api/v1/workspaces/{workspace}/members", json={"user_id": user["id"], "role": "viewer"})
        assert result.is_success, result.text
        assert member.post(url).status_code == 403
        assert not cloud.objects
        assert admin.post(url).status_code == 200
        assert member.get(url).content == content


def test_isolated_platform_check(cloud, capsys, monkeypatch, tmp_path):
    script = Path(__file__).resolve().parents[2] / "scripts" / "check_obs.py"
    check = runpy.run_path(str(script))["platform_check"]
    monkeypatch.setenv("MT_DATABASE_URL", "invalid://not-used")
    monkeypatch.setenv("MT_RUNTIME_DIR", str(tmp_path / "untouched"))
    check()
    assert len(cloud.objects) == 1
    (bucket, key), = cloud.objects
    output = capsys.readouterr().out
    assert key.startswith("workspaces/") and key.endswith(".csv") and key in output
    assert sha256(cloud.objects[bucket, key]).hexdigest() in output
    assert "fake-secret" not in output
    cloud.status = 403
    with pytest.raises(SystemExit, match="OBS_DENIED"):
        check()
    assert not (tmp_path / "untouched").exists()
