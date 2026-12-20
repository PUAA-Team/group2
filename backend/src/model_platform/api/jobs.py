from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import Response
from sqlalchemy import select

from ..database import new_id
from ..errors import Problem, response
from ..job_models import Execution, ExecutionEvent, Job, Project
from ..job_schemas import JobInput, JobPriorityInput, ProjectInput
from ..models import DatasetVersion, ModelAsset, ModelVersion
from ..permissions import workspace_access
from ..schemas import Input, TaskType
from pydantic import Field
from ..services.common import audit, commit, find_asset, page_data, revision_update, search_query, serialize
from .weight_download import weight_response
from ..services.jobs import TERMINAL, action_for, create_job, get_job, inputs, job_view, stop_job, submit_job, update_job_priority
from ..services.presets import seed_presets
from ..services.version_options import option_rows, options_query, search_options
from ..services.console import job_summary
from .deps import Actor, Db, Expected, Page, PageSize, Search

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", tags=["训练与执行"])


class PresetInput(Input):
    task_types: list[TaskType] = Field(default_factory=lambda: ["text_classification", "image_classification", "llm_sft"], min_length=1, max_length=3)


@router.post("/presets")
async def presets(workspace_id: str, payload: PresetInput, request: Request, actor: Actor, db: Db):
    return response(request, await seed_presets(db, request.app.state.settings, actor, workspace_id, payload.task_types))


@router.get("/job-options")
def job_options(workspace_id: str, request: Request, actor: Actor, db: Db, models_only: bool = False,
                model_version_id: Annotated[list[str] | None, Query(max_length=6)] = None,
                dataset_version_id: str | None = None, available_only: bool = False):
    workspace_access(db, actor, workspace_id, "models.read")
    workspace_access(db, actor, workspace_id, "services.write" if models_only else "datasets.read")
    query = options_query(workspace_id, True, models_only or available_only)
    if model_version_id:
        query = query.order_by(ModelVersion.id.in_(model_version_id).desc())
    query = query.order_by(ModelVersion.created_at.desc(), ModelVersion.id).limit(500)
    models = option_rows(db, query, request.app.state.settings, workspace_id, not models_only)
    if models_only:
        return response(request, {"models": models, "datasets": []})
    data_query = options_query(workspace_id, False, True)
    if dataset_version_id:
        data_query = data_query.order_by((DatasetVersion.id == dataset_version_id).desc())
    data_query = data_query.order_by(DatasetVersion.created_at.desc(), DatasetVersion.id).limit(500)
    datasets = option_rows(db, data_query, request.app.state.settings, workspace_id, False)
    return response(request, {"models": models, "datasets": datasets})


@router.get("/job-versions")
def job_versions(workspace_id: str, request: Request, actor: Actor, db: Db,
                 kind: Literal["models", "datasets"], purpose: Literal["train", "evaluate", "service"],
                 task_type: TaskType | None = None, q: Search = "", page: Page = 1, page_size: PageSize = 20):
    rows, pagination = search_options(db, request.app.state.settings, actor, workspace_id,
                                      kind, purpose, task_type, q, page, page_size)
    return response(request, rows, pagination=pagination)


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
         model_version_id: Annotated[list[str] | None, Query(max_length=6)] = None,
         status: Literal["draft", "queued", "preparing", "running", "ready", "stopping", "stopped", "cancelled", "succeeded", "failed"] | None = None,
         device_kind: Literal["cpu", "cuda"] | None = None, task_type: TaskType | None = None, sort: Literal["newest", "oldest"] = "newest"):
    workspace_access(db, actor, workspace_id, action_for(kind))
    query = select(Job).where(Job.workspace_id == workspace_id, Job.kind == kind)
    if model_version_id:
        query = query.where(Job.model_version_id.in_(model_version_id))
    if project_id:
        query = query.where(Job.project_id == project_id)
    if status:
        query = query.where(Job.status == status)
    if device_kind:
        query = query.where(Job.device_kind == device_kind)
    if task_type:
        query = query.join(ModelVersion, ModelVersion.id == Job.model_version_id).join(ModelAsset, ModelAsset.id == ModelVersion.model_id).where(ModelAsset.task_type == task_type)
    query = query.order_by(Job.created_at.desc() if sort == "newest" else Job.created_at.asc())
    data, pagination = page_data(db, search_query(query, q, Job.name), page, page_size)
    return response(request, [job_summary(db, db.get(Job, row["id"])) for row in data], pagination=pagination)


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
    inputs(db, workspace_id, payload)
    revision_update(db, job, payload.model_dump(mode="json"), expected,
                    nullable=("node_id", "dataset_version_id", "project_id"))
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


@router.get("/jobs/{job_id}/events")
def events(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db, after: Annotated[int, Query(ge=0)] = 0):
    job = get_job(db, actor, workspace_id, job_id)
    execution = db.scalar(select(Execution).where(Execution.job_id == job.id))
    rows = db.scalars(select(ExecutionEvent).where(ExecutionEvent.execution_id == execution.id, ExecutionEvent.seq > after).order_by(ExecutionEvent.seq).limit(200)).all() if execution else []
    return response(request, [serialize(row) for row in rows])


@router.get("/jobs/{job_id}/artifact", response_class=Response,
            responses={200: {"content": {"application/zip": {}}}})
def artifact(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db):
    job = get_job(db, actor, workspace_id, job_id)
    workspace_access(db, actor, workspace_id, "models.download")
    if job.kind != "train" or not job.artifact_key or not job.artifact_sha256 or job.status != "succeeded":
        raise Problem(404, "NOT_FOUND", "没有可用模型产物")
    return weight_response(request, db, actor, workspace_id, job.id, job.artifact_key, job.artifact_sha256)
