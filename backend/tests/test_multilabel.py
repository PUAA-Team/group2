import pytest

from model_platform.errors import Problem
from model_platform.data_schemas import ProcessingOptions
from model_platform.services.dataset_mapping import normalize_upload
from model_platform.services.data_processors import process_data
from model_platform.services.dataset_files import parse_samples


TASK = "text_multilabel"


@pytest.mark.parametrize("value", ["a||b", "a| a", "|b", "a|", "x" * 65, "未标注"])
def test_bad_label_feedback(value):
    with pytest.raises(Problem) as exc:
        parse_samples(f"text,labels\nhello,{value}\n".encode(), TASK, "data.csv", 10)
    assert exc.value.code == "INVALID_LABELS" and "第 1 条" in exc.value.message


def test_processing_preserves_sets_and_partition_membership():
    content = b"body,tags\nhello,b|a\nhello,a|b\nworld,b\nempty,\n"
    _, _, _, rows, meta = normalize_upload(content, TASK, "raw.csv", 10, {"text": "body", "labels": "tags"})
    assert meta["status"] == "needs_annotation"

    def run(kind, items, **options):
        return [(name, parse_samples(data, TASK, file, 50)[0]) for name, file, data in
                process_data(TASK, items, b"", kind, ProcessingOptions(**options).model_dump(), lambda *_: None, 50)]

    clean = run("clean", rows, drop_unlabeled=True, label_map={"b": "c"})[0][1]
    assert clean == [{"text": "hello", "labels": "a|c"}, {"text": "world", "labels": "c"}]
    augmented = run("augment", clean, methods=["punctuation"])[0][1]
    assert [r["labels"] for r in augmented] == ["a|c", "a|c", "c", "c"]
    with pytest.raises(Problem) as err:
        run("split", rows)
    assert err.value.code == "MISSING_LABEL"
    source = [{"text": str(i), "labels": ["a", "a|b", "b"][i % 3]} for i in range(12)]
    parts = run("split", source)
    assert parts == run("split", source)
    assert [len(part) for _, part in parts] == [10, 1, 1]
    assert sorted(int(r["text"]) for _, part in parts for r in part) == list(range(12))
    assert all(set("|".join(r["labels"] for r in part).split("|")) == {"a", "b"} for _, part in parts)


def test_multilabel_review_publish_and_training_boundary(admin, workspace):
    base = f"/api/v1/workspaces/{workspace}"
    created = admin.post(base + "/datasets", json={"name": "反馈标签", "task_type": TASK})
    url = base + "/datasets/" + created.json()["data"]["id"] + "/versions"
    data = b"text,labels\none,\ntwo,b|a\nthree,a\n"
    upload = admin.post(url, files={"file": ("data.csv", data)})
    v1 = upload.json()["data"]
    assert v1["status"] == "needs_annotation"
    report = admin.get(url + "/" + v1["id"] + "/report").json()["data"]
    assert report["empty_labels"] == 1
    assert {r["label"]: r["count"] for r in report["label_distribution"]} == {"a": 2, "b": 1}
    path = base + "/annotation-batches"
    batch = admin.post(path, json={"name": "复核", "version_id": v1["id"], "labels": ["a", "b"], "limit": 1})
    path += "/" + batch.json()["data"]["id"]
    save = path + "/results/0"
    assert admin.post(save, json={"value": "b|c", "revision": 0}).status_code == 422
    assert admin.post(save, json={"value": "b|a", "revision": 0, "submit": True}).status_code == 200
    revision = admin.get(path).json()["data"]["revision"]
    assert admin.post(path + "/review", json={"indices": [0], "decision": "approved", "revision": revision}).status_code == 200
    v2 = admin.post(path + "/publish").json()["data"]
    assert v2["status"] == "annotated" and v2["parent_version_id"] == v1["id"]
    sample = base + "/dataset-versions/" + v2["id"] + "/samples"
    assert admin.get(sample).json()["data"]["labels"] == {"a": 3, "b": 2}
    assert admin.get(base + "/job-options").json()["data"]["datasets"] == []
