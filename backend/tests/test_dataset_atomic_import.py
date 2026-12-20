import pytest
from sqlalchemy import func, select

from model_platform.governance_models import StoredObject
from model_platform.models import AuditEvent, Dataset, DatasetVersion, UserGroup
from model_platform.errors import Problem


CONTENT = b"text,label\nfirst,positive\nsecond,negative\n"


def import_url(workspace):
    return f"/api/v1/workspaces/{workspace}/dataset-imports"


def import_request(admin, workspace, *, name="首次导入", filename="sample.csv", content=CONTENT):
    return admin.post(import_url(workspace), data={
        "name": name, "task_type": "text_classification", "description": "原子导入测试",
    }, files={"file": (filename, content, "text/csv")})


def counts(app):
    with app.state.sessions() as db:
        return (
            db.scalar(select(func.count()).select_from(Dataset)),
            db.scalar(select(func.count()).select_from(DatasetVersion)),
            db.scalar(select(func.count()).select_from(StoredObject)),
            db.scalar(select(func.count()).select_from(AuditEvent).where(
                AuditEvent.action == "datasets.create", AuditEvent.result == "success")),
        )


def stored_files(settings):
    return [path for path in settings.storage_dir.rglob("*") if path.is_file()] if settings.storage_dir.exists() else []


def test_atomic_import_creates_dataset_version_and_file(admin, workspace, app):
    result = import_request(admin, workspace)
    assert result.status_code == 201, result.text
    data = result.json()["data"]
    dataset, version = data["dataset"], data["version"]
    assert dataset["name"] == "首次导入" and dataset["revision"] == 2 and dataset["archived"] is False
    assert version["dataset_id"] == dataset["id"] and version["number"] == 1
    assert version["sample_count"] == 2 and version["status"] == "available"
    assert counts(app) == (1, 1, 1, 1)
    versions = admin.get(f"/api/v1/workspaces/{workspace}/datasets/{dataset['id']}/versions").json()["data"]
    assert [item["id"] for item in versions] == [version["id"]]
    preview = admin.get(
        f"/api/v1/workspaces/{workspace}/datasets/{dataset['id']}/versions/{version['id']}/preview"
    )
    assert preview.status_code == 200 and preview.json()["data"]["total"] == 2


def test_atomic_import_applies_column_mapping_before_creating_records(admin, workspace, app):
    raw = "正文,结论\n第一条,正向\n第二条,负向\n".encode("utf-8")
    result = admin.post(import_url(workspace), data={
        "name": "映射导入", "task_type": "text_classification",
        "column_mapping": '{"text":"正文","label":"结论"}',
    }, files={"file": ("raw.csv", raw, "text/csv")})
    assert result.status_code == 201, result.text
    data = result.json()["data"]
    dataset, version = data["dataset"], data["version"]
    preview = admin.get(
        f"/api/v1/workspaces/{workspace}/datasets/{dataset['id']}/versions/{version['id']}/preview"
    ).json()["data"]
    assert preview["samples"] == [
        {"text": "第一条", "label": "正向"},
        {"text": "第二条", "label": "负向"},
    ]
    assert counts(app) == (1, 1, 1, 1)


@pytest.mark.parametrize("filename,content,status", [
    ("sample.csv", b"text,wrong\na,b\n", 422),
    ("sample.csv", b"", 422),
    ("sample.zip", b"not a csv", 415),
    ("sample.csv", b"x" * 2049, 413),
])
def test_invalid_first_import_leaves_no_dataset_version_or_file(admin, workspace, app, settings,
                                                                 filename, content, status):
    result = import_request(admin, workspace, filename=filename, content=content)
    assert result.status_code == status, result.text
    assert counts(app) == (0, 0, 0, 0)
    assert stored_files(settings) == []


def test_storage_limit_during_first_import_leaves_no_dataset(admin, workspace, app, settings):
    with app.state.sessions() as db:
        group = db.scalar(select(UserGroup))
        group.quota = {**group.quota, "storage_gib": 0}
        db.commit()
    result = import_request(admin, workspace)
    assert result.status_code == 413
    assert result.json()["error"]["code"] == "STORAGE_LIMIT"
    assert counts(app) == (0, 0, 0, 0)
    assert stored_files(settings) == []


def test_file_write_failure_rolls_back_first_import(admin, workspace, app, settings, monkeypatch):
    def fail_write(*args, **kwargs):
        raise OSError("simulated disk failure")

    monkeypatch.setattr("model_platform.services.datasets.write_atomic", fail_write)
    result = import_request(admin, workspace)
    assert result.status_code == 500
    assert result.json()["error"]["code"] == "INTERNAL_ERROR"
    assert counts(app) == (0, 0, 0, 0)
    assert stored_files(settings) == []


def test_commit_failure_rolls_back_database_and_removes_written_file(admin, workspace, app, settings, monkeypatch):
    def fail_commit(db):
        raise Problem(503, "DATABASE_UNAVAILABLE", "模拟提交失败")

    monkeypatch.setattr("model_platform.services.datasets.commit", fail_commit)
    result = import_request(admin, workspace)
    assert result.status_code == 503
    assert result.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert counts(app) == (0, 0, 0, 0)
    assert stored_files(settings) == []


def test_duplicate_name_does_not_add_version_or_second_file(admin, workspace, app, settings):
    first = import_request(admin, workspace)
    assert first.status_code == 201, first.text
    second = import_request(admin, workspace, content=b"text,label\nthird,positive\n")
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "CONFLICT"
    assert counts(app) == (1, 1, 1, 1)
    assert len(stored_files(settings)) == 1


def test_failed_append_keeps_existing_dataset_and_version(admin, workspace, app, settings):
    first = import_request(admin, workspace)
    assert first.status_code == 201, first.text
    dataset = first.json()["data"]["dataset"]
    with app.state.sessions() as db:
        group = db.scalar(select(UserGroup))
        group.quota = {**group.quota, "storage_gib": 0}
        db.commit()
    result = admin.post(
        f"/api/v1/workspaces/{workspace}/datasets/{dataset['id']}/versions",
        files={"file": ("second.csv", b"text,label\nthird,positive\n")},
    )
    assert result.status_code == 413
    assert result.json()["error"]["code"] == "STORAGE_LIMIT"
    assert counts(app) == (1, 1, 1, 1)
    detail = admin.get(f"/api/v1/workspaces/{workspace}/datasets/{dataset['id']}").json()["data"]
    assert detail["revision"] == dataset["revision"] == 2
    assert len(stored_files(settings)) == 1


def test_atomic_import_supports_multilabel_csv(admin, workspace, app):
    result = admin.post(import_url(workspace), data={
        "name": "多标签首次导入", "task_type": "text_multilabel",
    }, files={"file": ("multi.csv", b"text,labels\nexample,b|a\n", "text/csv")})
    assert result.status_code == 201, result.text
    data = result.json()["data"]
    dataset, version = data["dataset"], data["version"]
    assert dataset["task_type"] == "text_multilabel"
    assert version["status"] == "annotated"
    preview = admin.get(
        f"/api/v1/workspaces/{workspace}/datasets/{dataset['id']}/versions/{version['id']}/preview"
    )
    assert preview.status_code == 200 and preview.json()["data"]["samples"] == [{"text": "example", "labels": "a|b"}]
    assert counts(app) == (1, 1, 1, 1)


def test_atomic_import_converts_tar_images_and_retains_source(admin, workspace, app):
    import io
    import tarfile

    from PIL import Image

    png, source = io.BytesIO(), io.BytesIO()
    Image.new("RGB", (4, 4)).save(png, format="PNG")
    with tarfile.open(fileobj=source, mode="w:gz") as archive:
        for path, content in [
            ("labels.csv", b"filename,label\nimages/example.png,cat\n"),
            ("images/example.png", png.getvalue()),
        ]:
            entry = tarfile.TarInfo(path)
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
    result = admin.post(import_url(workspace), data={"name": "图片包首次导入", "task_type": "image_classification"},
                        files={"file": ("images.tar.gz", source.getvalue(), "application/gzip")})
    assert result.status_code == 201, result.text
    version = result.json()["data"]["version"]
    assert version["format"] == "zip" and version["provenance"]["source"]["filename"] == "images.tar.gz"
    assert counts(app) == (1, 1, 1, 1)
