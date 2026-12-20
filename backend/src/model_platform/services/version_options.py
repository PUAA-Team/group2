"""资产历史和作业表单共用版本检索条件。"""
from sqlalchemy import String, cast, func, select

from ..errors import Problem
from ..models import Dataset, DatasetVersion, ModelAsset, ModelVersion
from ..permissions import effective_policy, workspace_access
from .common import search_query, serialize
from .inference_contracts import inference_suggestion


def model_search(query, q, *extra):
    return search_query(query, q, ModelVersion.version, ModelVersion.id, ModelVersion.sha256,
                        ModelVersion.source_ref, *extra)


def dataset_search(query, q, *extra):
    term = q.strip().lower()
    if term.startswith("v") and term[1:].isascii() and term[1:].isdigit():
        return query.where(cast(DatasetVersion.number, String) == term[1:])
    return search_query(query, q, DatasetVersion.filename, DatasetVersion.id, DatasetVersion.sha256,
                        cast(DatasetVersion.number, String), *extra)


def options_query(workspace_id, models, available_only):
    asset, version = (ModelAsset, ModelVersion) if models else (Dataset, DatasetVersion)
    query = select(version, asset).join(asset).where(asset.workspace_id == workspace_id, asset.archived.is_(False))
    if available_only:
        query = query.where(version.status == "available")
    return query


def option_rows(db, query, settings, workspace_id, include_suggestion):
    rows = []
    for version, asset in db.execute(query):
        item = {**serialize(version), "name": asset.name, "task_type": asset.task_type}
        if isinstance(asset, ModelAsset):
            item["trainer_id"] = asset.trainer_id
            if include_suggestion and asset.trainer_id == "qwen-lora-v1" and version.status == "available":
                item["inference_suggestion"] = inference_suggestion(db, settings, workspace_id, version)
        rows.append(item)
    return rows


def search_options(db, settings, actor, workspace_id, kind, purpose, task_type, q, page, page_size):
    models = kind == "models"
    workspace_access(db, actor, workspace_id, "models.read")
    if purpose == "service":
        workspace_access(db, actor, workspace_id, "services.write")
        if not models:
            raise Problem(422, "INVALID_SELECTION", "部署服务只需选择模型版本")
    allow_data = purpose != "service" or "datasets.read" in effective_policy(db, actor)[0]
    if allow_data:
        workspace_access(db, actor, workspace_id, "datasets.read")
    asset, version = (ModelAsset, ModelVersion) if models else (Dataset, DatasetVersion)
    query = options_query(workspace_id, models, not models or purpose != "train")
    if task_type:
        query = query.where(asset.task_type == task_type)
    if not models and purpose == "train":
        partition = DatasetVersion.provenance["partition"].as_string()
        query = query.where(func.coalesce(partition, "").not_in(("validation", "test")))
    query = (model_search if models else dataset_search)(query, q, asset.name)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    query = query.order_by(version.created_at.desc(), version.id).offset((page - 1) * page_size).limit(page_size)
    return option_rows(db, query, settings, workspace_id, allow_data), {
        "total": total, "page": page, "page_size": page_size}
