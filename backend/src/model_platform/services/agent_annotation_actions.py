"""Recorded sample decisions. Raw source rows stay inside the normal annotation UI."""
from sqlalchemy import func, select

from ..data_models import AnnotationBatch, AnnotationResult
from ..data_schemas import AnnotationInput, ResultInput, ReviewInput
from ..errors import Problem
from ..models import Dataset, DatasetVersion
from . import annotations
from .asset_lifecycle import ensure_active
from .common import audit, commit

ACTIONS = {"find_annotation_sources": ("datasets.read",), "find_annotation_batches": ("datasets.read",),
           **dict.fromkeys(("create_annotation", "label_sample", "review_annotation", "publish_annotation"),
                           ("datasets.read", "datasets.write"))}
WRITE = set(ACTIONS) - {"find_annotation_sources", "find_annotation_batches"}
TOOLS = {
    "find_annotation_sources": {"query": "数据集精确名称", "version": "可选整数版本；可找待标注版本"},
    "find_annotation_batches": {"query": "批次精确名称；只返回计数和 A 代号"},
    "create_annotation": {"dataset": "标注来源 D", "name": "批次名", "labels": "用户给定的标签集合", "limit": "1..1000"},
    "label_sample": {"batch": "A", "index": "明确样本下标（从0）", "value": "由用户确定的标签或指令输出", "submit": "是否提交复核"},
    "review_annotation": {"batch": "A", "indices": "明确待复核下标列表", "decision": "approved|rejected"},
    "publish_annotation": {"batch": "已完成复核的 A"},
}


def _observe(db, actor, run, tool, receipt, card=None):
    from .adaptive_agent import _observe as save
    save(run, tool, receipt, card=card)
    audit(db, actor, "agent.adaptive.tool." + tool, run.id, run.workspace_id)


def _card(title, rows):
    return {"kind": "platform", "title": title, "rows": rows}


def _source(db, run, choice, alias):
    from .agent_read_tools import _data_rows
    query = (select(DatasetVersion, Dataset).join(Dataset, Dataset.id == DatasetVersion.dataset_id)
             .where(Dataset.workspace_id == run.workspace_id, Dataset.archived.is_(False),
                    func.lower(Dataset.name) == choice.query.lower()))
    if choice.version:
        query = query.where(DatasetVersion.number == choice.version)
    entries = db.execute(query.order_by(DatasetVersion.created_at.desc(), DatasetVersion.id).limit(6)).all()
    items, rows = _data_rows(run, entries[:5], alias)
    # Sources may also be in needs_annotation state; provenance is rechecked at creation.
    for item, row, pair in zip(items, rows, entries[:5], strict=True):
        item["source_status"] = row["source_status"] = pair[0].status
    return {"match": "exact" if len(entries) == 1 else "ambiguous" if entries else "none", "items": items,
            "truncated": len(entries) > 5}, {"kind": "datasets", "title": "可用于标注的数据版本", "rows": rows}


def _batch_access(db, actor, batch, *, edit=False, review=False):
    if (review or (batch.assigned_to and batch.assigned_to != actor.id)) and not annotations.reviewer(db, actor, batch):
        raise Problem(403, "FORBIDDEN", "当前用户不是该批次的标注者或复核人")
    if edit and batch.status != "open":
        raise Problem(409, "INVALID_STATE", "该批次已关闭")


def _batch_row(db, actor, run, alias, batch):
    value = annotations.batch_view(db, batch)
    ref = alias(run, "A", {"id": batch.id})
    row = {"batch": ref, "status": batch.status, "counts": value["counts"],
           "can_review": annotations.reviewer(db, actor, batch)}
    detail = "样本 %d · 待标注 %d · 待复核 %d" % (row["counts"]["total"], row["counts"]["pending"], row["counts"].get("submitted", 0))
    return row, {"ref": ref, "title": batch.name, "path": "/annotation", "detail": detail}


def _find(db, actor, run, choice, alias):
    query = select(AnnotationBatch).where(AnnotationBatch.workspace_id == run.workspace_id,
                                          func.lower(AnnotationBatch.name) == choice.query.lower())
    candidates = db.scalars(query.order_by(AnnotationBatch.created_at.desc(), AnnotationBatch.id).limit(12)).all()
    items, rows = [], []
    for batch in candidates:
        try:
            _batch_access(db, actor, batch)
        except Problem:
            continue
        item, row = _batch_row(db, actor, run, alias, batch)
        items.append(item)
        rows.append(row)
        if len(items) == 5:
            break
    _observe(db, actor, run, choice.tool, {"items": items, "truncated": len(candidates) >= 12},
             _card("匹配的标注批次", rows))
    commit(db)


def _create(db, settings, actor, run, choice, alias):
    from .direct_agent_tools import _approve, _ref, _data_info
    entry = _ref(run, choice.dataset)
    dataset, version = annotations.source(db, run.workspace_id, entry["id"])
    ensure_active(dataset)
    if version.sha256 != entry["sha256"] or dataset.task_type != entry["task_type"]:
        raise Problem(409, "AGENT_TARGET_CHANGED", "标注数据版本已变化")
    if len(set(choice.labels)) != len(choice.labels):
        raise Problem(422, "INVALID_LABELS", "标注标签不能重复")
    payload = AnnotationInput(name=choice.name, version_id=version.id, labels=choice.labels, limit=choice.limit)
    key = payload.model_dump_json()
    receipts = dict(run.memory.get("annotation_receipts", {}))
    if key in receipts:
        existing = db.get(AnnotationBatch, receipts[key])
        if existing:
            _batch_access(db, actor, existing)
            item, row = _batch_row(db, actor, run, alias, existing)
            _observe(db, actor, run, choice.tool, {**item, "reused": True}, _card("标注批次", [row]))
            return commit(db)
    if not _approve(db, run, choice, {"源版本": _data_info(dataset, version), "批次名称": payload.name, "标签": payload.labels,
                                     "样本上限": payload.limit, "效果": "只建标注批次，不写标注值或发布"}):
        return

    def done(batch):
        item, row = _batch_row(db, actor, run, alias, batch)
        receipts[key] = batch.id
        run.memory = {**run.memory, "annotation_receipts": dict(list(receipts.items())[-16:])}
        _observe(db, actor, run, choice.tool, item, _card("已创建标注批次", [row]))

    annotations.create_batch(db, settings, actor, run.workspace_id, payload, finalize=done)


def _change(db, settings, actor, run, choice):
    from .agent_asset_actions import _done_data
    from .direct_agent_tools import _approve, _ref
    batch = annotations.find_batch(db, run.workspace_id, _ref(run, choice.batch)["id"])
    _batch_access(db, actor, batch, edit=choice.tool != "publish_annotation",
                  review=choice.tool in {"review_annotation", "publish_annotation"})
    summary = {"批次": batch.name, "批次 ID": batch.id, "批次修订": batch.revision}
    if choice.tool == "label_sample":
        existing = db.scalar(select(AnnotationResult).where(AnnotationResult.batch_id == batch.id,
                                                           AnnotationResult.sample_index == choice.index))
        if choice.index not in batch.sample_indices or (existing and existing.state == "approved"):
            raise Problem(409, "INVALID_STATE", "不能修改已审核样本或批次之外的下标")
        payload = ResultInput(value=choice.value, revision=existing.revision if existing else 0, submit=choice.submit)
        summary.update({"下标": choice.index, "原内容": existing.value if existing else "", "新标注": payload.value,
                        "样本修订": payload.revision, "效果": "提交复核" if payload.submit else "保存草稿，不提交复核"})
        if _approve(db, run, choice, summary):
            def done(item):
                item.origin = {**(item.origin or {}), "approved_agent": run.id}
                _observe(db, actor, run, choice.tool, {"batch": choice.batch, "index": choice.index, "status": item.state})
            annotations.save_result(db, actor, batch, choice.index, payload, finalize=done)
    elif choice.tool == "review_annotation":
        if any(index < 0 for index in choice.indices) or len(set(choice.indices)) != len(choice.indices):
            raise Problem(422, "VALIDATION_ERROR", "只接受不可重复的非负样本下标")
        payload = ReviewInput(indices=choice.indices, decision=choice.decision, revision=batch.revision)
        submitted = db.scalars(select(AnnotationResult).where(AnnotationResult.batch_id == batch.id,
                    AnnotationResult.sample_index.in_(choice.indices), AnnotationResult.state == "submitted")).all()
        if len(submitted) != len(choice.indices):
            raise Problem(409, "INVALID_STATE", "只复核已提交、未审核的样本")
        summary.update({"下标": sorted(choice.indices), "结果": choice.decision, "效果": "只复核这一组样本，不发布"})
        if _approve(db, run, choice, summary):
            annotations.review_results(db, actor, batch, payload, finalize=lambda _: _observe(db, actor, run,
                choice.tool, {"batch": choice.batch, "count": len(payload.indices), "status": payload.decision}))
    elif batch.output_version_id:
        asset, version = annotations.source(db, run.workspace_id, batch.output_version_id)
        _done_data(db, actor, run, choice.tool, asset, version)
        commit(db)
    else:
        summary.update({"样本数": len(batch.sample_indices), "效果": "仅当所有样本已审批通过才发布新版本，来源不变"})
        if _approve(db, run, choice, summary):
            annotations.publish_batch(db, settings, actor, batch, finalize=lambda dataset, version:
                _done_data(db, actor, run, choice.tool, dataset, version))


def execute(db, settings, actor, run, choice, alias):
    if choice.tool == "find_annotation_sources":
        data, card = _source(db, run, choice, alias)
        _observe(db, actor, run, choice.tool, data, card)
        return commit(db)
    if choice.tool == "find_annotation_batches":
        return _find(db, actor, run, choice, alias)
    if choice.tool == "create_annotation":
        return _create(db, settings, actor, run, choice, alias)
    return _change(db, settings, actor, run, choice)
