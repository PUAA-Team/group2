from collections import Counter
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile
from sqlalchemy import func, select

from ..database import aware, new_id
from ..errors import Problem, response
from ..models import AuditEvent, Dataset, DatasetVersion
from ..outputs import DatasetVersionListItem
from ..outputs import DatasetImportOut, DatasetOut, DatasetVersionOut, Envelope, PageEnvelope, PreviewOut
from ..permissions import require_action, workspace_access
from ..schemas import DatasetCreate, DatasetPatch, DatasetTaskType, HfDatasetImport
from ..services.common import audit, commit, find_asset, page_data, revision_update, search_query, serialize
from ..services.dataset_files import parse_samples
from ..services.multilabel import label_list
from ..services.datasets import create_dataset_with_version, preview, store_version, store_versions
from ..services.file_storage import read_verified
from ..services.obs_storage import ObsStorage
from ..services.data_samples import source
from ..services.workspace_lifecycle import delete_dataset
from .deps import Actor, Db, Expected, Page, PageSize, Search

router = APIRouter(tags=["数据资产"])
base = "/api/v1/workspaces/{workspace_id}/datasets"


@router.get("/api/v1/dataset-templates/image-classification")
def image_template(actor: Actor, db: Db):
    from ..services.presets import preset_content
    require_action(db, actor, "datasets.read")
    filename, content = preset_content("image_classification")
    return Response(content, media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="image-template.zip"'})


@router.get("/api/v1/dataset-templates/image-segmentation")
def segmentation_template(actor: Actor, db: Db):
    from ..services.presets import preset_content
    require_action(db, actor, "datasets.read")
    filename, content = preset_content("image_segmentation")
    return Response(content, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get(base, response_model=PageEnvelope[DatasetOut])
def list_datasets(workspace_id: str, request: Request, actor: Actor, db: Db,
                  page: Page = 1, page_size: PageSize = 20, q: Search = ""):
    workspace_access(db, actor, workspace_id, "datasets.read")
    query = select(Dataset).where(Dataset.workspace_id == workspace_id)
    data, pagination = page_data(db, search_query(query, q, Dataset.name), page, page_size)
    return response(request, data, pagination=pagination)


@router.post(base, status_code=201, response_model=Envelope[DatasetOut])
def create_dataset(workspace_id: str, payload: DatasetCreate, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "datasets.write")
    dataset = Dataset(id=new_id("dat"), workspace_id=workspace_id, **payload.model_dump())
    db.add(dataset)
    audit(db, actor, "datasets.create", dataset.id, workspace_id)
    commit(db)
    return response(request, serialize(dataset))


@router.post(base + '/imports/huggingface', status_code=201, response_model=Envelope[dict])
def import_huggingface_dataset(workspace_id: str, payload: HfDatasetImport, request: Request, actor: Actor, db: Db):
    from pathlib import PurePosixPath
    from ..services.dataset_mapping import normalize_upload
    from ..services.hf_datasets import fetch_hf_file
    from ..services.platform_settings import dataset_limits

    workspace_access(db, actor, workspace_id, 'datasets.write')
    settings = dataset_limits(db, request.app.state.settings)
    content, source = fetch_hf_file(settings, payload.repo_id, payload.file_path, payload.revision,
                                    settings.max_upload_bytes)
    filename = PurePosixPath(payload.file_path).name
    filename, normalized, mapping, _, _ = normalize_upload(content, payload.task_type, filename,
                                                             settings.max_samples, payload.column_mapping)
    provenance = {'operation': 'huggingface_import', 'source': source}
    if mapping:
        provenance['column_mapping'] = mapping['columns']
        provenance['ignored_columns'] = mapping['ignored_columns']
    dataset = Dataset(id=new_id('dat'), workspace_id=workspace_id, name=payload.name,
                      task_type=payload.task_type, description=payload.description)
    db.add(dataset)
    audit(db, actor, 'datasets.create', dataset.id, workspace_id)
    db.flush()
    version = store_versions(db, settings, actor, dataset, [(filename, normalized, provenance)])[0]
    return response(request, {'dataset': serialize(dataset), 'version': serialize(version)})


@router.post("/api/v1/workspaces/{workspace_id}/dataset-imports", status_code=201,
             response_model=Envelope[DatasetImportOut])
async def import_dataset(workspace_id: str, request: Request, actor: Actor, db: Db,
                         name: Annotated[str, Form(min_length=1, max_length=100)],
                         task_type: Annotated[DatasetTaskType, Form()],
                         file: Annotated[UploadFile, File()],
                         description: Annotated[str, Form(max_length=2000)] = "",
                         column_mapping: Annotated[str | None, Form(max_length=16384)] = None):
    workspace_access(db, actor, workspace_id, "datasets.write")
    cleaned_name = name.strip()
    if not cleaned_name:
        raise Problem(422, "VALIDATION_ERROR", "数据集名称不能为空")
    payload = DatasetCreate(name=cleaned_name, task_type=task_type, description=description.strip())
    from ..services.dataset_mapping import decode_mapping
    dataset, version = await create_dataset_with_version(
        db, request.app.state.settings, actor, workspace_id, payload, file, decode_mapping(column_mapping))
    return response(request, {"dataset": serialize(dataset), "version": serialize(version)})


@router.get(base + "/{dataset_id}", response_model=Envelope[DatasetOut])
def get_dataset(workspace_id: str, dataset_id: str, request: Request, output: Response, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "datasets.read")
    dataset = find_asset(db, Dataset, workspace_id, dataset_id)
    output.headers["ETag"] = f'"{dataset.revision}"'
    return response(request, serialize(dataset))


@router.patch(base + "/{dataset_id}", response_model=Envelope[DatasetOut])
def patch_dataset(workspace_id: str, dataset_id: str, payload: DatasetPatch, request: Request,
                  output: Response, actor: Actor, db: Db, expected: Expected):
    workspace_access(db, actor, workspace_id, "datasets.write")
    dataset = find_asset(db, Dataset, workspace_id, dataset_id)
    revision_update(db, dataset, payload.model_dump(exclude_unset=True), expected)
    audit(db, actor, "datasets.update", dataset.id, workspace_id)
    commit(db)
    output.headers["ETag"] = f'"{dataset.revision}"'
    return response(request, serialize(dataset))


@router.delete(base + "/{dataset_id}")
def remove_dataset(workspace_id: str, dataset_id: str, request: Request, actor: Actor, db: Db):
    return response(request, delete_dataset(db, request.app.state.settings, actor, workspace_id, dataset_id))


@router.get(base + "/{dataset_id}/versions", response_model=PageEnvelope[DatasetVersionListItem],
            response_model_exclude_unset=True)
def list_versions(workspace_id: str, dataset_id: str, request: Request, actor: Actor, db: Db,
                  page: Page = 1, page_size: PageSize = 20):
    workspace_access(db, actor, workspace_id, "datasets.read")
    find_asset(db, Dataset, workspace_id, dataset_id)
    data, pagination = page_data(db, select(DatasetVersion).where(DatasetVersion.dataset_id == dataset_id), page, page_size)
    storage = ObsStorage.configured()
    if storage and data:
        verified = dict(db.execute(select(AuditEvent.target_id, func.max(AuditEvent.created_at)).where(
            AuditEvent.workspace_id == workspace_id, AuditEvent.action == storage.audit_action,
            AuditEvent.result == "success", AuditEvent.target_id.in_([row["id"] for row in data])
        ).group_by(AuditEvent.target_id)).all())
        for row in data:
            timestamp = verified.get(row["id"])
            row.update(obs_enabled=True, obs_verified_at=aware(timestamp) if timestamp else None)
    return response(request, data, pagination=pagination)


def _obs_target(db, actor, workspace_id, dataset_id, version_id, *, writing=False):
    workspace_access(db, actor, workspace_id, "datasets.read")
    if writing:
        workspace_access(db, actor, workspace_id, "datasets.write")
    dataset, version = source(db, workspace_id, version_id)
    if dataset.id != dataset_id:
        raise Problem(404, "NOT_FOUND", "数据版本不存在")
    if writing and dataset.archived:
        raise Problem(409, "ARCHIVED", "请先恢复数据集再备份")
    storage = ObsStorage.configured()
    if not storage:
        raise Problem(503, "OBS_DISABLED", "当前环境未配置华为云 OBS")
    key = f"workspaces/{dataset.workspace_id}/datasets/{dataset.id}/{version.id}.{version.format}"
    return storage, version, key


backup_path = base + "/{dataset_id}/versions/{version_id}/obs-backup"


@router.post(backup_path, response_model=Envelope[dict])
def backup_version(workspace_id: str, dataset_id: str, version_id: str, request: Request, actor: Actor, db: Db):
    storage, version, key = _obs_target(db, actor, workspace_id, dataset_id, version_id, writing=True)
    _, content, digest = read_verified(request.app.state.settings, version.storage_key, version.sha256)
    storage.verified_copy(key, version.size_bytes, digest, upload=content)
    audit(db, actor, storage.audit_action, version.id, workspace_id)
    commit(db)
    return response(request, {"version_id": version_id, "sha256": digest})


@router.get(backup_path)
def download_backup(workspace_id: str, dataset_id: str, version_id: str, actor: Actor, db: Db):
    storage, version, key = _obs_target(db, actor, workspace_id, dataset_id, version_id)
    content = storage.verified_copy(key, version.size_bytes, version.sha256)
    return Response(content, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="dataset-v{version.number}.{version.format}"',
        "Cache-Control": "private, no-store"})


@router.post(base + "/{dataset_id}/versions", status_code=201, response_model=Envelope[DatasetVersionOut])
async def upload_version(workspace_id: str, dataset_id: str, request: Request, actor: Actor, db: Db,
                         file: Annotated[UploadFile, File()], column_mapping: Annotated[str | None, Form(max_length=16384)] = None):
    workspace_access(db, actor, workspace_id, "datasets.write")
    dataset = find_asset(db, Dataset, workspace_id, dataset_id)
    from ..services.dataset_mapping import decode_mapping
    version = await store_version(db, request.app.state.settings, actor, dataset, file, decode_mapping(column_mapping))
    return response(request, serialize(version))


@router.get(base + "/{dataset_id}/versions/{version_id}/preview", response_model=Envelope[PreviewOut])
def sample_preview(workspace_id: str, dataset_id: str, version_id: str, request: Request,
                   actor: Actor, db: Db, limit: Annotated[int, Query(ge=1, le=50)] = 10):
    workspace_access(db, actor, workspace_id, "datasets.read")
    dataset = find_asset(db, Dataset, workspace_id, dataset_id)
    version = db.scalar(select(DatasetVersion).where(DatasetVersion.id == version_id,
                                                     DatasetVersion.dataset_id == dataset_id))
    if version is None:
        raise Problem(404, "NOT_FOUND", "数据版本不存在")
    return response(request, preview(request.app.state.settings, dataset, version, limit))


@router.get(base + "/{dataset_id}/versions/{version_id}/report")
def version_report(workspace_id: str, dataset_id: str, version_id: str, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "datasets.read")
    dataset = find_asset(db, Dataset, workspace_id, dataset_id)
    version = db.scalar(select(DatasetVersion).where(DatasetVersion.id == version_id, DatasetVersion.dataset_id == dataset.id))
    if version is None:
        raise Problem(404, "NOT_FOUND", "数据版本不存在")
    settings = request.app.state.settings
    _, content, actual_sha = read_verified(settings, version.storage_key, version.sha256, missing_message="版本文件暂不可读")
    rows, metadata = parse_samples(content, dataset.task_type, version.filename, max(settings.max_samples, version.sample_count))
    total = len(rows)
    empty_labels = 0
    distribution = []
    if dataset.task_type not in {"llm_sft", "image_segmentation"}:
        counter = (Counter(label for row in rows for label in label_list(row["labels"]))
                   if dataset.task_type == "text_multilabel" else
                   Counter(row.get("label") or "" for row in rows))
        empty_labels = sum(not row["labels"] for row in rows) if dataset.task_type == "text_multilabel" else counter.pop("", 0)
        distribution = [
            {"label": label, "count": count, "ratio": round(count / total, 4) if total else 0}
            for label, count in counter.most_common()
        ]
    return response(request, {
        "version_id": version.id,
        "number": version.number,
        "task_type": dataset.task_type,
        "format": version.format,
        "filename": version.filename,
        "sample_count": total,
        "size_bytes": metadata["size_bytes"],
        "sha256": actual_sha,
        "integrity_ok": actual_sha == version.sha256,
        "status": version.status,
        "empty_labels": empty_labels,
        "label_distribution": distribution,
    })
