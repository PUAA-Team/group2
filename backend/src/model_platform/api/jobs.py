import asyncio
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from anyio import to_thread
from fastapi.responses import FileResponse, Response
from sqlalchemy import select

from ..database import new_id
from ..errors import Problem, response
from ..job_models import Execution, ExecutionEvent, Job, Project
from ..job_schemas import JobInput, JobPriorityInput, ProjectInput
from ..models import Dataset, DatasetVersion, ModelAsset, ModelVersion, User
from ..permissions import allowed_training_types, require_training_type, workspace_access
from ..schemas import Input, TaskType
from pydantic import Field
from ..services.common import audit, commit, find_asset, page_data, page_items, revision_update, search_query, serialize
from ..services.dataset_files import controlled_path
from ..services.jobs import BUILTINS, TERMINAL, action_for, create_job, get_job, inputs, job_view, requested_device, stop_job, submit_job, update_job_priority
from ..services.presets import seed_presets
from ..services.inference_contracts import inference_suggestion
from ..services.assets import LORA_TRAINERS, SMOLLM2_TRAINER
from ..services.console import job_summaries
from ..services.tensorboard_events import encode_events, encode_final_result, last_observed_step
from ..services.assistant_sources import redact
from .deps import Actor, Db, Expected, Page, PageSize, Search, session_user

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", tags=["训练与执行"])


class PresetInput(Input):
    task_types: list[TaskType] = Field(default_factory=lambda: ["text_classification", "image_classification", "llm_sft"], min_length=1, max_length=3)
    lightweight_only: bool = False


@router.post("/presets")
async def presets(workspace_id: str, payload: PresetInput, request: Request, actor: Actor, db: Db):
    return response(request, await seed_presets(db, request.app.state.settings, actor, workspace_id, payload.task_types,
                                         lightweight_only=payload.lightweight_only))


@router.get("/job-options")
def job_options(workspace_id: str, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "models.read")
    workspace_access(db, actor, workspace_id, "datasets.read")
    candidates = db.execute(select(ModelVersion, ModelAsset).join(ModelAsset).where(
        ModelAsset.workspace_id == workspace_id, ModelAsset.archived.is_(False))
        .order_by(ModelVersion.created_at.desc()).limit(500)).all()
    adapter_ids = [version.id for version, model in candidates if model.trainer_id == SMOLLM2_TRAINER
                   and version.status == "available" and version.source_ref.startswith("artifact://")]
    parents = {job.output_model_version_id: job for job in db.scalars(select(Job).where(
        Job.workspace_id == workspace_id, Job.output_model_version_id.in_(adapter_ids), Job.status == "succeeded"))} if adapter_ids else {}
    models = []
    for version, model in candidates:
        item = {**serialize(version), "name": model.name, "task_type": model.task_type, "trainer_id": model.trainer_id}
        known_source = version.source_ref == BUILTINS.get(model.trainer_id) or (
            version.source_ref.startswith("artifact://") or
            (version.source_ref.startswith("upload://") and bool(version.storage_key)))
        item["trainable"] = known_source and (
            version.status == "available" or
            (version.status == "registered" and version.source_ref == BUILTINS.get(model.trainer_id)))
        parent = parents.get(version.id)
        if parent and version.source_ref == "artifact://" + parent.id and parent.config.get("lora_rank") in {4, 8, 16}:
            item["adapter_rank"] = parent.config["lora_rank"]
        if model.trainer_id in LORA_TRAINERS and version.status == "available":
            item["inference_suggestion"] = inference_suggestion(db, request.app.state.settings, workspace_id, version)
        models.append(item)
    datasets = [{**serialize(version), "name": dataset.name, "task_type": dataset.task_type} for version, dataset in db.execute(select(DatasetVersion, Dataset).join(Dataset).where(Dataset.workspace_id == workspace_id, Dataset.archived.is_(False), DatasetVersion.status == "available").order_by(DatasetVersion.created_at.desc()).limit(500))]
    return response(request, {"models": models, "datasets": datasets, "allowed_training_types": allowed_training_types(db, actor)})


@router.get("/projects")
def projects(workspace_id: str, request: Request, actor: Actor, db: Db, page: Page = 1, page_size: PageSize = 20, q: Search = "", status: Literal['all', 'active', 'archived'] = 'all'):
    workspace_access(db, actor, workspace_id, "training.read")
    query = select(Project).where(Project.workspace_id == workspace_id)
    if status != 'all':
        query = query.where(Project.archived.is_(status == 'archived'))
    data, pagination = page_data(db, search_query(query, q, Project.name), page, page_size)
    return response(request, data, pagination=pagination)


@router.post("/projects", status_code=201)
def new_project(workspace_id: str, payload: ProjectInput, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "training.write")
    item = Project(id=new_id("prj"), workspace_id=workspace_id, **payload.model_dump(), created_by=actor.id)
    db.add(item); audit(db, actor, "projects.create", item.id, workspace_id); commit(db)
    return response(request, serialize(item))


@router.get("/jobs")
def jobs(workspace_id: str, request: Request, actor: Actor, db: Db, kind: Literal["train", "evaluate", "service"] = "train", page: Page = 1, page_size: PageSize = 20, q: Search = "", project_id: str | None = None,
         status: Literal["draft", "queued", "preparing", "running", "ready", "stopping", "stopped", "cancelled", "succeeded", "failed"] | None = None,
         device_kind: Literal["cpu", "cuda"] | None = None, task_type: TaskType | None = None, sort: Literal["newest", "oldest"] = "newest"):
    workspace_access(db, actor, workspace_id, action_for(kind))
    query = select(Job).where(Job.workspace_id == workspace_id, Job.kind == kind)
    if project_id:
        query = query.where(Job.project_id == project_id)
    if status:
        query = query.where(Job.status == status)
    if device_kind:
        query = query.where(Job.device_kind == device_kind)
    if task_type:
        query = query.join(ModelVersion, ModelVersion.id == Job.model_version_id).join(ModelAsset, ModelAsset.id == ModelVersion.model_id).where(ModelAsset.task_type == task_type)
    query = query.order_by(Job.created_at.desc() if sort == "newest" else Job.created_at.asc())
    rows, pagination = page_items(db, search_query(query, q, Job.name), page, page_size)
    return response(request, job_summaries(db, rows), pagination=pagination)


@router.post("/jobs", status_code=201)
def new_job(workspace_id: str, payload: JobInput, request: Request, actor: Actor, db: Db):
    return response(request, job_view(db, create_job(db, actor, workspace_id, payload)))


@router.get("/jobs/{job_id}")
def detail(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db):
    return response(request, job_view(db, get_job(db, actor, workspace_id, job_id), request.app.state.settings))


@router.patch("/jobs/{job_id}")
def edit_job(workspace_id: str, job_id: str, payload: JobInput, request: Request, actor: Actor, db: Db, expected: Expected):
    job = get_job(db, actor, workspace_id, job_id, True)
    workspace_access(db, actor, workspace_id, action_for(payload.kind, True))
    if job.status != "draft":
        raise Problem(409, "INVALID_STATE", "只有草稿可以修改")
    model, _, _, _ = inputs(db, workspace_id, payload)
    owner = db.get(User, job.created_by)
    if payload.kind == "train":
        require_training_type(db, actor, model.task_type)
        if owner is not actor:
            require_training_type(db, owner, model.task_type)
    requested_device(db, workspace_id, payload, actor, owner, lock=True)
    revision_update(db, job, payload.model_dump(mode="json"), expected)
    audit(db, actor, "jobs.update", job.id, workspace_id); commit(db)
    return response(request, job_view(db, job))


@router.post("/jobs/{job_id}/submit")
def submit(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db, expected: Expected):
    job = get_job(db, actor, workspace_id, job_id, True)
    settings = request.app.state.settings
    return response(request, job_view(db, submit_job(db, settings, actor, job, expected), settings))


@router.post("/jobs/{job_id}/stop")
def stop(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db):
    return response(request, job_view(db, stop_job(db, actor, get_job(db, actor, workspace_id, job_id, True))))


@router.patch("/jobs/{job_id}/priority")
def change_priority(workspace_id: str, job_id: str, payload: JobPriorityInput, request: Request, actor: Actor, db: Db, expected: Expected):
    job = update_job_priority(db, actor, workspace_id, job_id, payload.priority, expected)
    return response(request, job_view(db, job, request.app.state.settings))


@router.post("/jobs/{job_id}/retry", status_code=201)
def retry(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db,
          idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)] = None):
    job = get_job(db, actor, workspace_id, job_id, True)
    if job.status not in TERMINAL:
        raise Problem(409, "INVALID_STATE", "结束后的任务可以重跑")
    if idempotency_key:
        drafts = db.scalars(select(Job).where(Job.workspace_id == workspace_id, Job.created_by == actor.id, Job.status == "draft").order_by(Job.created_at.desc()).limit(50)).all()
        for existing in drafts:
            if (existing.snapshot or {}).get("retry_idempotency_key") == idempotency_key:
                return response(request, job_view(db, existing))
    payload = JobInput(**{key: getattr(job, key) for key in JobInput.model_fields})
    payload.name = (job.name[:92] + " · 重跑")
    created = create_job(db, actor, workspace_id, payload)
    if idempotency_key:
        created.snapshot = {**(created.snapshot or {}), "retry_idempotency_key": idempotency_key}
        commit(db)
    return response(request, job_view(db, created))


EVENT_BATCH = 200
EVENT_POLL_SECONDS = 1
EVENT_KEEPALIVE_SECONDS = 15


def job_events(db, job, after):
    execution = db.scalar(select(Execution).where(Execution.job_id == job.id))
    rows = db.scalars(select(ExecutionEvent).where(ExecutionEvent.execution_id == execution.id, ExecutionEvent.seq > after).order_by(ExecutionEvent.seq).limit(EVENT_BATCH)).all() if execution else []
    events = [serialize(row) for row in rows]
    for event in events:
        if event["type"] == "log":
            # 只处理返回副本，历史事件的幂等比对仍使用原始载荷。
            event["payload"] = redact(event["payload"], {})
    return execution, events


@router.get("/jobs/{job_id}/events", openapi_extra={"x-websocket": {
    "path": "/api/v1/workspaces/{workspace_id}/jobs/{job_id}/monitor",
    "authentication": "同源 mt_session 会话；训练读权限",
    "resume": "after=最后收到的事件序号（排除该事件）",
    "frames": {"type": "training", "events": "同 /events 增量结果",
               "status": "任务状态", "revision": "任务修订", "cursor": "最新发送序号"},
}})
def events(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db, after: Annotated[int, Query(ge=0)] = 0):
    _, payload = job_events(db, get_job(db, actor, workspace_id, job_id), after)
    return response(request, payload)


def monitor_snapshot(sessions, raw, workspace_id, job_id, after):
    # Hold no connection/transaction across waits, and re-read the session and
    # workspace membership even when no new training events are produced.
    with sessions() as db:
        _, actor = session_user(db, raw)
        job = get_job(db, actor, workspace_id, job_id)
        if job.kind != "train":
            raise Problem(404, "NOT_FOUND", "没有此训练任务")
        execution, rows = job_events(db, job, after)
        return {"type": "training", "status": job.status, "revision": job.revision,
                "execution_id": execution.id if execution else None, "events": rows,
                "cursor": rows[-1]["seq"] if rows else after}


@router.websocket("/jobs/{job_id}/monitor")
async def monitor(workspace_id: str, job_id: str, websocket: WebSocket, after: Annotated[int, Query(ge=0)] = 0):
    state = websocket.app.state
    raw = websocket.cookies.get("mt_session", "")
    # CORS middleware does not authorize WebSocket upgrades.
    if not raw or websocket.headers.get("origin") not in state.settings.allowed_origins:
        return await websocket.close(code=1008)
    if state.training_monitors.locked():
        return await websocket.close(code=1013)
    async with state.training_monitors:
        try:
            first = True
            revision = None
            sent_at = 0.0
            while True:
                try:
                    frame = await to_thread.run_sync(monitor_snapshot, state.sessions, raw, workspace_id, job_id, after)
                except Problem:
                    return await websocket.close(code=1008)
                if first:
                    await websocket.accept()
                    first = False
                rows = frame["events"]
                now = time.monotonic()
                if rows or frame["revision"] != revision or now - sent_at >= EVENT_KEEPALIVE_SECONDS:
                    await websocket.send_json(jsonable_encoder(frame))
                    after, revision, sent_at = frame["cursor"], frame["revision"], now
                if len(rows) == EVENT_BATCH:
                    continue
                if frame["status"] in TERMINAL:
                    return await websocket.close(code=1000)
                try:
                    message = await asyncio.wait_for(websocket.receive(), timeout=EVENT_POLL_SECONDS)
                except TimeoutError:
                    continue
                if message["type"] == "websocket.disconnect":
                    return
                return await websocket.close(code=1003)
        except WebSocketDisconnect:
            return


@router.get("/jobs/{job_id}/tensorboard", response_class=Response, responses={
    200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}},
    409: {"description": "非训练任务或没有可导出的指标"},
    413: {"description": "超出单次导出数量限制"},
})
def tensorboard(workspace_id: str, job_id: str, actor: Actor, db: Db):
    job = get_job(db, actor, workspace_id, job_id)
    if job.kind != "train":
        raise Problem(409, "INVALID_JOB_KIND", "仅支持训练任务")
    events = db.scalars(select(ExecutionEvent).join(Execution).where(
        Execution.job_id == job.id, ExecutionEvent.type.in_(("metric", "distribution"))
    ).order_by(ExecutionEvent.seq).limit(2001)).all()
    if len(events) > 2000:
        raise Problem(413, "TOO_MANY_METRICS", "单次最多导出 2000 条指标")
    content = encode_events(events, job.result or {}, allow_empty=True)
    finished = db.scalar(select(Execution.finished_at).where(Execution.job_id == job.id))
    content += encode_final_result(job, finished, last_observed_step(events), include_header=not content)
    if not content:
        raise Problem(409, "NO_METRICS", "当前训练还没有可导出的指标")
    return Response(content, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="events.out.tfevents.{job.id}"',
    })


@router.get("/jobs/{job_id}/artifact")
def artifact(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db):
    job = get_job(db, actor, workspace_id, job_id)
    if not job.artifact_key or job.status != "succeeded":
        raise Problem(404, "NOT_FOUND", "没有可用模型产物")
    path = controlled_path(request.app.state.settings, job.artifact_key)
    if not path.is_file():
        raise Problem(503, "NOT_READY", "产物文件缺失")
    return FileResponse(path, filename=f"{job.id}.zip", media_type="application/zip", headers={"X-Content-SHA256": job.artifact_sha256})
