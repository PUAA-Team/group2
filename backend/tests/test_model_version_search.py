from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import model_payload
from model_platform.database import new_id, utcnow
from model_platform.models import ModelVersion, User


def test_model_version_search_filters_before_paging_and_stays_in_asset(app, admin, workspace):
    base = f"/api/v1/workspaces/{workspace}"
    model = admin.post(base + "/models", json=model_payload()).json()["data"]
    neighbor = admin.post(base + "/models", json=model_payload(name="邻近模型")).json()["data"]
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == "owner"))
        clock = utcnow()
        versions = [ModelVersion(id=new_id("mvr"), model_id=model["id"], version=f"版-{index}",
            source_ref=(f"team/匹配%/{index}" if index >= 20 else "team/普通"),
            sha256="ab" * 32 if index == 23 else None, created_by=owner.id,
            created_at=clock + timedelta(minutes=index)) for index in range(24)]
        db.add_all(versions)
        db.add(ModelVersion(id=new_id("mvr"), model_id=neighbor["id"], version="匹配%", source_ref="team/匹配%",
                            created_by=owner.id))
        known = versions[-1].id
        db.commit()
    path = base + f"/models/{model['id']}/versions"
    page = admin.get(path).json()
    assert page["pagination"]["total"] == 24
    assert known not in [item["id"] for item in page["data"]]
    matched = admin.get(path, params={"q": "匹配%", "page_size": 2, "page": 2}).json()
    assert matched["pagination"] == {"page": 2, "page_size": 2, "total": 4}
    assert known == matched["data"][-1]["id"]
    for q in [known.upper(), "AB" * 32, "版-23"]:
        found = admin.get(path, params={"q": q}).json()["data"]
        assert [item["id"] for item in found] == [known]
    assert admin.get(path, params={"q": "匹配_"}).json()["pagination"]["total"] == 0
    other = admin.post("/api/v1/workspaces", json={"name": "隔离版本搜索"}).json()["data"]["id"]
    assert admin.get(f"/api/v1/workspaces/{other}/models/{model['id']}/versions", params={"q": known}).status_code == 404
    with TestClient(app) as anonymous:
        assert anonymous.get(path, params={"q": known}).status_code == 401
