from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..database import new_id
from ..errors import Problem
from ..models import Dataset, DatasetVersion
from ..schemas import DatasetCreate
from .common import audit, commit, revision_update
from .dataset_files import parse_samples, upload_limit_text
from .file_storage import delete_object, read_verified, write_atomic
from .asset_lifecycle import ensure_active
from .budgets import charge_objects


async def _normalized_upload(settings, upload, task_type, column_mapping=None):
    content = await upload.read(settings.max_upload_bytes + 1)
    if len(content) > settings.max_upload_bytes:
        raise Problem(413, "FILE_TOO_LARGE", f"文件超过 {upload_limit_text(settings.max_upload_bytes)} 上限，请缩小文件后重试")
    from .dataset_mapping import normalize_upload
    filename, content, provenance, _, _ = normalize_upload(
        content, task_type, upload.filename, settings.max_samples, column_mapping)
    return filename, content, provenance


async def store_version(db, settings, actor, dataset, upload, column_mapping=None):
    from .platform_settings import dataset_limits
    settings = dataset_limits(db, settings)
    filename, content, provenance = await _normalized_upload(
        settings, upload, dataset.task_type, column_mapping)
    return store_versions(db, settings, actor, dataset, [(filename, content, provenance)])[0]


async def create_dataset_with_version(db, settings, actor, workspace_id, payload: DatasetCreate,
                                      upload, column_mapping=None):
    """新建数据集的首次导入与版本写入共用一个事务。"""
    from .platform_settings import dataset_limits
    settings = dataset_limits(db, settings)
    filename, content, provenance = await _normalized_upload(
        settings, upload, payload.task_type, column_mapping)
    dataset = Dataset(id=new_id("dat"), workspace_id=workspace_id, **payload.model_dump())
    try:
        db.add(dataset)
        db.flush()
        audit(db, actor, "datasets.create", dataset.id, workspace_id)
        version = store_versions(db, settings, actor, dataset,
                                 [(filename, content, provenance)])[0]
    except IntegrityError:
        db.rollback()
        raise Problem(409, "CONFLICT", "名称、版本或关联对象存在冲突") from None
    except Exception:
        db.rollback()
        raise
    return dataset, version


def store_versions(db, settings, actor, dataset, files, *, parent=None, finalize=None):
    """多个派生版本及业务发布记录共用一次提交，失败仅清理本次文件。"""
    from .platform_settings import dataset_limits
    settings = dataset_limits(db, settings)
    ensure_active(dataset)
    if parent is not None and parent.dataset_id != dataset.id:
        raise Problem(409, "CONFLICT", "来源版本不属于当前数据集")
    prepared = []
    for filename, content, provenance in files:
        if len(content) > settings.max_upload_bytes:
            raise Problem(413, "FILE_TOO_LARGE", f"结果文件超过 {upload_limit_text(settings.max_upload_bytes)} 上限")
        _, metadata = parse_samples(content, dataset.task_type, filename, settings.max_samples)
        prepared.append((filename, content, provenance, metadata))
    # 先取得父对象写入锁，再分配版本号；竞争更新由 revision 校验拒绝。
    revision_update(db, dataset, {}, dataset.revision)
    number = (db.scalar(select(func.max(DatasetVersion.number)).where(DatasetVersion.dataset_id == dataset.id)) or 0) + 1
    owned_paths, versions = [], []
    try:
        for offset, (filename, content, provenance, metadata) in enumerate(prepared):
            version_id = new_id("dvr")
            storage_key = f"{dataset.workspace_id}/{dataset.id}/{version_id}.{metadata['format']}"
            charge_objects(db, actor, [{'id': 'dataset:' + version_id, 'workspace_id': dataset.workspace_id,
                'kind': 'dataset', 'object_id': version_id, 'storage_key': storage_key, 'size_bytes': len(content)}])
            path, _, _ = write_atomic(settings, storage_key, content)
            owned_paths.append(storage_key)
            version = DatasetVersion(id=version_id, dataset_id=dataset.id, number=number + offset,
                storage_key=storage_key, filename=filename, parent_version_id=parent.id if parent else None,
                provenance=provenance, **metadata)
            db.add(version)
            versions.append(version)
            audit(db, actor, "dataset_versions.create", version_id, dataset.workspace_id)
        db.flush()
        if finalize:
            finalize(versions)
        commit(db)
        return versions
    except Exception:
        db.rollback()
        # 仅清理本次生成的随机文件；不扫描或删除用户历史资产。
        for key in owned_paths:
            delete_object(settings, key)
        raise


def preview(settings, dataset, version, limit):
    _, content, _ = read_verified(settings, version.storage_key, version.sha256, missing_message="版本文件暂不可读")
    rows, metadata = parse_samples(content, dataset.task_type, version.filename, max(settings.max_samples, version.sample_count))
    if metadata["sha256"] != version.sha256:
        raise Problem(409, "CONFLICT", "版本文件完整性校验失败")
    samples = rows[:limit]
    if dataset.task_type == "image_segmentation":
        samples = [{key: value for key, value in row.items() if key != "image_sha256"} for row in samples]
    return {"version_id": version.id, "samples": samples, "total": version.sample_count}
