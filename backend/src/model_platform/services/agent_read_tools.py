"""Authoritative projections: privacy-bounded tool observations and actor-only cards."""
import math

from sqlalchemy import and_, case, func, or_, select

from ..errors import Problem
from ..job_models import Job
from ..models import Dataset, DatasetVersion, ModelAsset, ModelVersion
from ..permissions import allowed_training_types
from . import result_views
from .common import search_query
from .jobs import BUILTINS

TOOLS = {
    "list_datasets": {"task_type": "可选任务类型", "page": "正整数，默认 1；一项一个数据集"},
    "lookup_data": {"query": "用户给出的数据集名称或 ID", "partition": "可选 train|validation|test|unassigned", "version": "可选版本整数，例如 v2 填 2", "task_type": "可选任务类型"},
    "lookup_models": {"query": "用户给出的模型名称或 ID", "version": "可选完整模型版本字符串", "task_type": "可选任务类型"},
    "lookup_jobs": {"query": "训练或评估的名字或 ID", "kind": "可选 train|evaluate"},
    "lookup_services": {"query": "本人服务的名称或 ID（同空间）"},
    "list_training_runs": {"status": "可选任务状态，如 queued|failed|succeeded", "page": "正整数"},
    "list_services": {"status": "可选服务状态，如 draft|ready|stopped", "page": "正整数"},
    "read_job_result": {"job": "查找任务返回的 R 代号；区分训练验证和独立测试"},
    "compare_job_results": {"jobs": "2～6 个经过核对的 R 代号；同口径评估对比或训练与独立测试说明"},
}
PAGE = 5


def _data_rows(run, rows, alias):
    items, local = [], []
    for version, dataset in rows:
        part = (version.provenance or {}).get("partition")
        part = part if part in {"train", "validation", "test"} else "unassigned"
        key = alias(run, "D", {"id": version.id, "task_type": dataset.task_type,
                               "sha256": version.sha256, "partition": part})
        row = {"ref": key, "partition": part, "samples": version.sample_count, "task_type": dataset.task_type,
               "version": version.number}
        items.append(row)
        local.append({**row, "title": dataset.name, "path": "/datasets/" + dataset.id})
    return items, local


def _dataset_versions(run, task_type):
    query = (select(DatasetVersion, Dataset).join(Dataset, DatasetVersion.dataset_id == Dataset.id)
             .where(Dataset.workspace_id == run.workspace_id, Dataset.archived.is_(False),
                    DatasetVersion.status == "available"))
    return query.where(Dataset.task_type == task_type) if task_type else query


def _page_info(choice, total):
    more = total > choice.page * PAGE
    return {"task_type": choice.task_type, "page": choice.page, "total": total, "truncated": more,
            "next_page": choice.page + 1 if more and choice.page < 1000 else None}


def _partition(query, partition):
    part = DatasetVersion.provenance["partition"].as_string()
    if partition == "unassigned":
        return query.where(or_(part.is_(None), part.not_in(("train", "validation", "test"))))
    return query.where(part == partition) if partition else query


def _without_dataset_suffix(term):
    if term.endswith("数据集"):
        return term[:-3].strip()
    return ""


def dataset_page(db, run, choice, alias):
    query = _partition(_dataset_versions(run, choice.task_type), choice.partition)
    term = (choice.query or "").strip()
    if choice.query is not None:
        if not term or term == "数据集":
            query = query.where(False)
        else:
            filtered = search_query(query, term, Dataset.name)
            shorter = _without_dataset_suffix(term)
            if shorter and not db.scalar(select(func.count()).select_from(filtered.subquery())):
                filtered = search_query(query, shorter, Dataset.name)
            query = filtered
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(DatasetVersion.created_at.desc(), DatasetVersion.id)
                      .offset((choice.page - 1) * PAGE).limit(PAGE))
    items, local = _data_rows(run, rows, alias)
    return {**_page_info(choice, total), "items": items, "total_unit": "versions",
            "name_filtered": bool(choice.query), "partition_filter": choice.partition}, {
        "kind": "datasets", "rows": local, "page": choice.page, "total": total}


def dataset_assets(db, run, choice, alias):
    # Aggregate before paging; count assets, not every historical version or split.
    grouped = (select(DatasetVersion.dataset_id.label("dataset_id"), func.max(DatasetVersion.number).label("latest"),
                      func.count().label("versions"))
               .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
               .where(Dataset.workspace_id == run.workspace_id, Dataset.archived.is_(False),
                      DatasetVersion.status == "available"))
    if choice.task_type:
        grouped = grouped.where(Dataset.task_type == choice.task_type)
    grouped = grouped.group_by(DatasetVersion.dataset_id).subquery()
    total = db.scalar(select(func.count()).select_from(grouped))
    rows = db.execute(select(DatasetVersion, Dataset, grouped.c.versions)
                      .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
                      .join(grouped, and_(grouped.c.dataset_id == Dataset.id, grouped.c.latest == DatasetVersion.number))
                      .order_by(DatasetVersion.created_at.desc(), Dataset.id)
                      .offset((choice.page - 1) * PAGE).limit(PAGE)).all()
    items, local = _data_rows(run, [(version, asset) for version, asset, _ in rows], alias)
    for item, card, row in zip(items, local, rows, strict=True):
        item["versions"] = card["versions"] = row[2]
    return {**_page_info(choice, total), "items": items, "total_unit": "datasets"}, {
        "kind": "dataset_assets", "rows": local, "page": choice.page, "total": total}


def _lookup(db, query, term, asset, version):
    order = (version.created_at.desc(), version.id)
    exact_id = version.id == term
    by_id = db.execute(query.where(exact_id).limit(1)).all()
    if by_id:
        return by_id, "exact"
    exact = db.execute(query.where(or_(asset.id == term, func.lower(asset.name) == term.lower()))
                       .order_by(*order).limit(PAGE + 1)).all()
    if exact:
        return exact, "exact" if len(exact) == 1 else "ambiguous"
    candidates = db.execute(search_query(query, term, asset.name).order_by(*order).limit(PAGE + 1)).all()
    return candidates, ("candidate" if len(candidates) == 1 else "ambiguous" if candidates else "none")


def lookup_data(db, run, choice, alias):
    query = _partition(_dataset_versions(run, choice.task_type), choice.partition)
    if choice.version is not None:
        query = query.where(DatasetVersion.number == choice.version)
    term = choice.query.strip()
    rows, match = _lookup(db, query, term, Dataset, DatasetVersion) if term and term != "数据集" else ([], "none")
    shorter = _without_dataset_suffix(term)
    if not rows and shorter:
        rows, match = _lookup(db, query, shorter, Dataset, DatasetVersion)
    items, local = _data_rows(run, rows[:PAGE], alias)
    return {"match": match, "items": items, "truncated": len(rows) > PAGE}, {
        "kind": "datasets", "title": "匹配的数据版本", "rows": local, "match": match}


def lookup_models(db, actor, run, choice, alias):
    builtins = or_(*(and_(ModelAsset.trainer_id == name, ModelVersion.source_ref == source)
                    for name, source in BUILTINS.items()))
    checkpoint = and_(ModelVersion.status == "available", or_(ModelVersion.source_ref.startswith("artifact://"),
        and_(ModelVersion.source_ref.startswith("upload://"), ModelVersion.storage_key.is_not(None))))
    query = (select(ModelVersion, ModelAsset).join(ModelAsset, ModelAsset.id == ModelVersion.model_id)
             .where(ModelAsset.workspace_id == run.workspace_id, ModelAsset.archived.is_(False),
                    ModelAsset.trainer_id.in_(BUILTINS), ModelVersion.status.in_(("registered", "available")),
                    or_(builtins, checkpoint)))
    if choice.task_type:
        query = query.where(ModelAsset.task_type == choice.task_type)
    if choice.version is not None:
        query = query.where(func.lower(ModelVersion.version) == choice.version.strip().lower())
    term = choice.query.strip()
    rows, match = _lookup(db, query, term, ModelAsset, ModelVersion) if term else ([], "none")
    items, local = [], []
    allowed = set(allowed_training_types(db, actor))
    for version, asset in rows[:PAGE]:
        form = "builtin" if version.source_ref == BUILTINS[asset.trainer_id] else "checkpoint"
        ref = alias(run, "M", {"id": version.id, "task_type": asset.task_type, "trainer": asset.trainer_id,
                               "source": version.source_ref, "sha256": version.sha256, "status": version.status})
        # Model version labels are user-defined and may contain private project names.
        row = {"ref": ref, "trainer": asset.trainer_id, "type": form, "task_type": asset.task_type,
               "training_allowed": asset.task_type in allowed, "service_eligible": form == "checkpoint"}
        items.append(row)
        local.append({**row, "title": asset.name, "version_label": version.version, "path": "/models/" + asset.id})
    return {"match": match, "items": items, "truncated": len(rows) > PAGE}, {
        "kind": "models", "rows": local, "match": match}


def lookup_jobs(db, run, choice, alias, *, services=False):
    term = " ".join(choice.query.split())
    query = select(Job).where(Job.workspace_id == run.workspace_id, Job.created_by == run.actor_id)
    if not term:
        return {"match": "none", "items": []}, {"kind": "jobs", "rows": [], "match": "none"}
    if services:
        query = query.where(Job.kind == "service")
    elif choice.kind and choice.kind != "service":
        query = query.where(Job.kind == choice.kind)
    elif choice.kind == "service":
        return {"match": "none", "items": [], "use": "lookup_services"}, {"kind": "jobs", "rows": [], "match": "none"}
    else:
        query = query.where(Job.kind.in_(("train", "evaluate")))
    exact_name = func.lower(Job.name) == term.lower()
    exact_id = Job.id == term
    exact = db.scalars(query.where(or_(exact_id, exact_name))
                       .order_by(case((exact_id, 0), else_=1), Job.created_at.desc(), Job.id).limit(PAGE + 1)).all()
    if exact and exact[0].id == term:
        return _job_matches(run, exact[:1], alias, "exact")
    if exact:
        return _job_matches(run, exact, alias, "exact" if len(exact) == 1 else "ambiguous")
    candidates = db.scalars(search_query(query, term, Job.name).order_by(Job.created_at.desc(), Job.id).limit(PAGE + 1)).all()
    return _job_matches(run, candidates, alias, "candidate" if len(candidates) == 1 else "ambiguous" if candidates else "none")


def job_directory(db, run, choice, alias, *, services):
    kinds = ("service",) if services else ((choice.kind,) if choice.tool == "find_jobs" else ("train", "evaluate"))
    query = select(Job).where(Job.workspace_id == run.workspace_id, Job.created_by == run.actor_id, Job.kind.in_(kinds))
    if choice.status == "active":
        action_states = ("queued", "preparing", "running", "stopping")
        query = query.where(Job.status.in_((*action_states, "ready") if services else action_states))
    elif choice.status:
        query = query.where(Job.status == choice.status)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    jobs = db.scalars(query.order_by(Job.created_at.desc(), Job.id).offset((choice.page - 1) * PAGE).limit(PAGE)).all()
    value, card = _job_matches(run, jobs, alias, None)
    truncated = total > choice.page * PAGE
    title = "本人推理服务" if services else ("本人训练" if kinds == ("train",) else
            "本人评估" if kinds == ("evaluate",) else "本人训练与评估")
    return {**value, "status": choice.status, "filter": choice.status, "total": total, "page": choice.page,
            "truncated": truncated, "next_page": choice.page + 1 if truncated and choice.page < 1000 else None}, {
                **card, "total": total, "page": choice.page, "title": title}


def _job_matches(run, jobs, alias, match):
    remote, local = [], []
    for job in jobs[:PAGE]:
        ref = alias(run, "R", {"id": job.id, "kind": job.kind})
        code = (job.result or {}).get("failure_code")
        row = {"ref": ref, "kind": job.kind, "status": job.status, "device": job.device_kind, "mock": job.mock,
               "failure_code": code if code in {"OUT_OF_MEMORY", "RUNTIME_ERROR", "INPUT_ERROR", "EMPTY_DATASET",
                                                "NON_FINITE_LOSS", "WORKER_LOST"} else None}
        remote.append(row)
        local.append({**row, "title": job.name, "path": "/runs/" + job.id})
    return {"match": match, "items": remote, "truncated": len(jobs) > PAGE}, {"kind": "jobs", "rows": local, "match": match}


def _resolve(db, run, ref):
    item = run.memory["catalog"].get(ref)
    return db.scalar(select(Job).where(Job.id == item["id"], Job.kind == item["kind"],
                     Job.workspace_id == run.workspace_id, Job.created_by == run.actor_id,
                     Job.kind.in_(("train", "evaluate")))) if item and ref.startswith("R") else None


def _numbers(data, keys):
    return {key: value for key in keys if type(value := data.get(key)) in (float, int)
            and abs(value) < 10**12 and math.isfinite(value)}


def _result(db, ref, job):
    result = job.result or {}
    task = (job.snapshot or {}).get("task_type")
    row = {"ref": ref, "kind": job.kind, "status": job.status, "task_type": task, "metrics": {}, "basis": "not_ready"}
    if job.status == "succeeded" and job.kind == "train":
        row["artifact_ready"] = bool(job.output_model_version_id and job.artifact_key)
        row["basis"] = "training"
        validation = result.get("validation_samples")
        # Classification workers place final validation scores at the top level; training metrics are separate.
        if task in {"text_classification", "image_classification"} and type(validation) is int and validation > 0:
            row["basis"] = "validation"
            row["metrics"] = _numbers(result, ("accuracy", "precision", "recall", "f1", "loss", "validation_samples"))
        elif task == "image_segmentation" and type(validation) is int and validation > 0:
            row["basis"] = "validation"
            row["metrics"] = _numbers(result, ("mean_iou", "foreground_iou", "foreground_dice", "loss",
                                                "validation_loss", "validation_samples", "valid_pixels"))
        elif task == "llm_sft":
            row["metrics"] = _numbers(result, ("eval_loss", "validation_loss", "perplexity"))
            if row["metrics"]:
                row["basis"] = "validation"
    elif job.status == "succeeded" and job.kind == "evaluate":
        version = db.get(DatasetVersion, job.dataset_version_id)
        row["basis"] = "test" if version and (version.provenance or {}).get("partition") == "test" else "evaluation"
        row["metrics"] = _numbers(result, result_views.METRICS)
    return row


def job_result(db, run, choice):
    job = _resolve(db, run, choice.job)
    if not job:
        return {"status": "unknown_reference"}, {"kind": "results", "rows": [], "code": "unknown_reference"}
    row = _result(db, choice.job, job)
    return row, {"kind": "results", "rows": [{**row, "title": job.name, "path": "/runs/" + job.id}]}


def compare_jobs(db, actor, run, choice):
    # Even during comparison, resolution requires a current row in the owned workspace.
    pairs = [(ref, _resolve(db, run, ref)) for ref in choice.jobs]
    if len(set(choice.jobs)) != len(choice.jobs) or any(not job for _, job in pairs):
        return {"status": "unknown_reference"}, {"kind": "comparison", "rows": [], "code": "unknown_reference"}
    jobs = [job for _, job in pairs]
    rows = [_result(db, ref, job) for ref, job in pairs]
    if all(job.kind == "evaluate" for job in jobs):
        try:
            compared = result_views.compare_evaluations(db, actor, run.workspace_id, [job.id for job in jobs])
        except Problem as error:
            if error.status not in (409, 422):
                raise
            return {"status": error.code}, {"kind": "comparison", "rows": [], "code": error.code}
        rows = [{**row, "metrics": _numbers(item["metrics"], result_views.METRICS)}
                for row, item in zip(rows, compared["items"], strict=True)]
        baseline = rows[0]["metrics"]
        rows = [rows[0], *[{**row, "deltas": {key: value - baseline[key] for key, value in row["metrics"].items()
                                              if key in baseline}} for row in rows[1:]]]
        status = "compatible"
    elif len(jobs) == 2 and {job.kind for job in jobs} == {"train", "evaluate"}:
        if any(job.status != "succeeded" for job in jobs):
            return {"status": "not_ready"}, {"kind": "comparison", "rows": [], "code": "not_ready"}
        train = next(job for job in jobs if job.kind == "train")
        evaluated = next(job for job in jobs if job.kind == "evaluate")
        model = db.get(ModelVersion, evaluated.model_version_id)
        linked = bool(model and train.artifact_key and model.id == train.output_model_version_id
                      and model.source_ref == "artifact://" + train.id)
        source = db.get(DatasetVersion, train.dataset_version_id)
        tested = db.get(DatasetVersion, evaluated.dataset_version_id)
        independent = bool(source and tested and source.id != tested.id and source.sha256 != tested.sha256
                           and (tested.provenance or {}).get("partition") == "test")
        if not independent:
            rows = [{**row, "basis": "evaluation"} if row["kind"] == "evaluate" else row for row in rows]
            status = "independence_unverified"
        else:
            status = "different_protocols_linked" if linked else "different_protocols"
    else:
        return {"status": "incompatible_kind"}, {"kind": "comparison", "rows": [], "code": "incompatible_kind"}
    values = [{**row, "title": job.name, "path": "/runs/" + job.id} for row, job in zip(rows, jobs, strict=True)]
    return {"status": status, "items": rows}, {"kind": "comparison", "rows": values, "code": status}
