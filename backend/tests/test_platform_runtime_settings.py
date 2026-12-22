from dataclasses import replace
from datetime import datetime, timedelta
import io
import json
import zipfile

from fastapi.testclient import TestClient
import pytest

from conftest import create_user, login
from model_platform.config import Settings
from model_platform.database import utcnow
from model_platform.errors import Problem
from model_platform.services.data_processors import process_data
from model_platform.services.dataset_files import parse_samples
from model_platform.services.image_files import MAX_IMAGE_ARCHIVE_ENTRIES, validate_archive
from model_platform.services.presets import preset_content
from test_compute import enrollment, registration


@pytest.fixture
def settings(tmp_path):
    return Settings(runtime_dir=tmp_path, database_url=None)


def update(admin, **changes):
    current = admin.get("/api/v1/admin/settings").json()["data"]
    return admin.patch("/api/v1/admin/settings", json=changes,
                       headers={"If-Match": str(current["revision"])})


def check_exceeded(response):
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "SAMPLE_LIMIT_EXCEEDED"
    assert "10,000" in error["message"] and "至少 10,001" in error["message"]
    assert error["details"] == [{"limit": 10000, "observed_samples": 10001, "count_exact": False}]


def test_actual_admin_limit_updates_column_inspection_local_and_hf_import(app, admin, workspace, monkeypatch):
    prefix = f"/api/v1/workspaces/{workspace}"
    body = ''.join(f'sample {i},label{i % 2}\n' for i in range(31_232)).encode()
    mapped = b'message,category\n' + body
    files = {"file": ("sample.csv", mapped)}
    mapping = {"text": "message", "label": "category"}
    fields = {"name": "mapped dataset", "task_type": "text_classification", "column_mapping": json.dumps(mapping)}
    plain = {"file": ("sample.csv", b'text,label\n' + body)}
    hf = {"name": "remote dataset", "task_type": "text_classification", "repo_id": "org/data",
          "file_path": "data.csv", "revision": "main", "column_mapping": mapping}
    from model_platform.services import hf_datasets
    monkeypatch.setattr(hf_datasets, "fetch_hf_file", lambda *_args: (mapped, {"repo_id": "org/data"}))
    assert admin.get(prefix + "/dataset-import-limits").json()["data"]["max_samples"] == 10_000
    check_exceeded(admin.post(prefix + "/dataset-column-inspection", files=files,
                              data={"task_type": fields["task_type"]}))
    check_exceeded(admin.post(prefix + "/dataset-previews", files=files, data=fields))
    check_exceeded(admin.post(prefix + "/dataset-previews", files=plain,
                              data={"task_type": fields["task_type"]}))
    check_exceeded(admin.post(prefix + "/dataset-imports", files=files, data=fields))
    check_exceeded(admin.post(prefix + "/datasets/imports/huggingface", json=hf))
    rejected = update(admin, max_samples=50_001)
    assert rejected.status_code == 422
    changed = update(admin, max_samples=40_000)
    assert changed.status_code == 200, changed.text
    assert changed.json()["data"]["effective"]["max_samples"] == 40_000
    assert admin.get(prefix + "/dataset-import-limits").json()["data"]["max_samples"] == 40_000
    with TestClient(app) as reopened:
        login(reopened)
        assert reopened.get("/api/v1/admin/settings").json()["data"]["max_samples"] == 40_000
    assert admin.post(prefix + "/dataset-column-inspection", files=files,
                      data={"task_type": fields["task_type"]}).json()["data"]["sample_count"] == 31_232
    assert admin.post(prefix + "/dataset-previews", files=files,
                      data=fields).json()["data"]["sample_count"] == 31_232
    malformed = admin.post(prefix + "/dataset-previews", files=files, data={
        **fields, "column_mapping": json.dumps({"text": "absent"})})
    assert malformed.status_code == 422 and malformed.json()["error"]["code"] == "INVALID_COLUMN_MAPPING"
    imported = admin.post(prefix + "/dataset-imports", files=files, data=fields)
    assert imported.status_code == 201, imported.text
    info = imported.json()["data"]
    remote = admin.post(prefix + "/datasets/imports/huggingface", json=hf)
    assert remote.status_code == 201, remote.text
    assert remote.json()["data"]["version"]["sample_count"] == 31_232
    assert update(admin, max_samples=10_000).status_code == 200
    version_url = prefix + f"/datasets/{info['dataset']['id']}/versions/{info['version']['id']}"
    assert admin.get(version_url + "/report").json()["data"]["sample_count"] == 31_232
    assert admin.get(version_url + "/preview").json()["data"]["total"] == 31_232


def test_settings_patch_preserves_other_fields_and_checks_admin_and_runtime(app, admin):
    create_user(admin, account="member")
    assert update(admin, platform_name="设置验证", global_concurrent_jobs=8).status_code == 200
    revision = admin.get("/api/v1/admin/settings").json()["data"]["revision"]
    with TestClient(app) as member:
        login(member, "member")
        assert member.patch("/api/v1/admin/settings", headers={"If-Match": str(revision)},
                            json={"max_samples": 40_000}).status_code == 403
    app.state.settings = replace(app.state.settings, max_samples=35_000, max_upload_bytes=8 * 1024**2)
    assert update(admin, max_samples=40_000).json()["error"]["code"] == "SETTINGS_RUNTIME_LIMIT"
    assert update(admin, max_upload_mib=9).json()["error"]["code"] == "SETTINGS_RUNTIME_LIMIT"
    result = update(admin, max_samples=30_000).json()["data"]
    assert result["effective"]["max_upload_bytes"] == 8 * 1024**2
    assert result["effective"]["sample_ceiling"] == 35_000
    assert result["platform_name"] == "设置验证" and result["global_concurrent_jobs"] == 8


@pytest.mark.parametrize("task, filename, content", [
    ("text_multilabel", "samples.csv", b"text,labels\nfirst,a\nsecond,b\nthird,b\n"),
    ("llm_sft", "samples.jsonl", b'{"instruction":"i","output":"o"}\n' * 3),
    ("image_classification", "samples.zip", preset_content("image_classification")[1]),
])
def test_other_import_formats_have_the_same_sample_limit(task, filename, content):
    with pytest.raises(Problem) as err:
        parse_samples(content, task, filename, 2)
    assert err.value.code == "SAMPLE_LIMIT_EXCEEDED"
    assert err.value.details == [{"limit": 2, "observed_samples": 3, "count_exact": False}]


def test_augmentation_uses_known_exact_count_and_archive_cap_is_independent(monkeypatch):
    with pytest.raises(Problem) as err:
        process_data("text_classification", [{"text": "a", "label": "a"}] * 2, b"", "augment",
                     {"seed": 42, "methods": ["punctuation"]}, lambda *_: None, 3)
    assert err.value.details == [{"limit": 3, "observed_samples": 4, "count_exact": True}]
    assert MAX_IMAGE_ARCHIVE_ENTRIES == 10_020
    monkeypatch.setattr("model_platform.services.image_files.MAX_IMAGE_ARCHIVE_ENTRIES", 1)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("one.png", b"1")
        archive.writestr("two.png", b"2")
    with zipfile.ZipFile(buffer) as archive, pytest.raises(Problem) as err:
        validate_archive(archive)
    assert err.value.code == "ARCHIVE_ENTRY_LIMIT_EXCEEDED"


def test_admin_expiry_overrides_affect_only_new_credentials_and_can_be_cleared(app, admin, workspace):
    create_user(admin, account="member")
    app.state.settings = replace(app.state.settings, password_reset_code_minutes=17, worker_credential_days=91)

    def issue():
        report = admin.post("/api/v1/auth/password-reset-codes", json={"account": "member"})
        assert report.status_code == 201
        return datetime.fromisoformat(report.json()["data"]["expires_at"]) - utcnow()

    def assert_duration(actual, expected):
        assert abs(actual - expected) < timedelta(seconds=10), actual

    assert_duration(issue(), timedelta(minutes=17))
    configured = update(admin, password_reset_code_minutes=20, worker_credential_days=45)
    assert configured.status_code == 200, configured.text
    assert_duration(issue(), timedelta(minutes=20))
    _, code = enrollment(admin, workspace)
    with TestClient(app) as worker:
        registered = worker.post("/api/worker/v1/register", json=registration(code, "test-only-worker-key"))
        assert registered.status_code == 200, registered.text
        expiry = registered.json()["data"]["credential_expires_at"]
        assert_duration(datetime.fromisoformat(expiry) - utcnow(), timedelta(days=45))
        assert update(admin, password_reset_code_minutes=None, worker_credential_days=None).status_code == 200
        unchanged = worker.post("/api/worker/v1/register", json=registration(code, "test-only-worker-key"))
        assert unchanged.json()["data"]["credential_expires_at"] == expiry
        rotated = worker.post("/api/worker/v1/rotate-credential", json={},
                              headers={"Authorization": "Bearer test-only-worker-key"})
        assert rotated.status_code == 200, rotated.text
        assert_duration(datetime.fromisoformat(rotated.json()["data"]["credential_expires_at"]) - utcnow(),
                        timedelta(days=91))
    assert_duration(issue(), timedelta(minutes=17))
