from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse

from ..errors import Problem, response
from ..permissions import workspace_access
from ..services.jobs import get_job
from ..services.reports import comparison_csv, comparison_report, with_comparison_baseline
from ..services.result_views import compare_evaluations, call_history, call_statistics
from ..services.service_calls import rotate_key
from ..services.evaluation_errors import error_samples
from .deps import Actor, Db, Page, PageSize

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", tags=["评估与调用记录"])


@router.get("/evaluation-comparison")
def comparison(workspace_id: str, request: Request, actor: Actor, db: Db,
               ids: Annotated[list[str], Query(min_length=2, max_length=6)],
               baseline: Annotated[str | None, Query(min_length=1, max_length=100)] = None):
    checked = compare_evaluations(db, actor, workspace_id, ids)
    return response(request, with_comparison_baseline(checked, baseline or ids[0]))


@router.get("/evaluation-comparison/export", response_class=Response, responses={
    200: {"content": {"application/json": {"schema": {"type": "object"}}, "text/csv": {"schema": {"type": "string"}}}}
})
def export_comparison(workspace_id: str, actor: Actor, db: Db,
                      ids: Annotated[list[str], Query(min_length=2, max_length=6)],
                      baseline: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
                      format: Literal["json", "csv"] = "json"):
    checked = compare_evaluations(db, actor, workspace_id, ids)
    report = comparison_report(with_comparison_baseline(checked, baseline or ids[0]))
    headers = {"Content-Disposition": f'attachment; filename="evaluation-comparison.{format}"',
               "Cache-Control": "private, no-store"}
    if format == "json":
        return JSONResponse(report, headers=headers)
    return Response(comparison_csv(report), media_type="text/csv", headers=headers)


@router.get("/jobs/{job_id}/call-history")
def history(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db,
            page: Page = 1, page_size: PageSize = 20,
            status: Literal["pending", "succeeded", "failed"] | None = None):
    rows, pagination = call_history(db, actor, workspace_id, job_id, page, page_size, status)
    return response(request, rows, pagination=pagination)


@router.get("/jobs/{job_id}/call-statistics")
def statistics(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db):
    return response(request, call_statistics(db, actor, workspace_id, job_id))


@router.post("/service-keys/{key_id}/rotate")
def rotate(workspace_id: str, key_id: str, request: Request, actor: Actor, db: Db):
    return response(request, rotate_key(db, actor, workspace_id, key_id))


@router.get("/jobs/{job_id}/segmentation-examples")
def segmentation_examples(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db, output: Response):
    workspace_access(db, actor, workspace_id, "datasets.read")
    job = get_job(db, actor, workspace_id, job_id)
    if job.kind != "evaluate" or job.snapshot.get("task_type") != "image_segmentation" or job.status != "succeeded":
        raise Problem(404, "NOT_FOUND", "没有可展示的分割评估样本")
    output.headers["Cache-Control"] = "private, no-store"
    return response(request, (job.result or {}).get("segmentation_examples", []))


@router.get("/jobs/{job_id}/error-samples")
def errors(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db,
           page: Page = 1, page_size: PageSize = 20):
    return response(request, error_samples(db, request.app.state.settings, actor, workspace_id, job_id, page, page_size))
