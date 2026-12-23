"""Same-origin authenticated access to the standalone official TensorBoard."""
from anyio import to_thread
from fastapi import APIRouter, Request
from fastapi.responses import Response

from ..errors import Problem
from ..services.jobs import get_job
from ..services.tensorboard_viewer import (MAX_REQUEST_BYTES, DEFAULT_EXPERIMENT, validated_path, viewer_prefix)
from .deps import session_user

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/jobs/{job_id}/tensorboard/view",
                   tags=["TensorBoard"])


def _read(request, workspace_id, job_id, path, body, content_type):
    state = request.app.state
    with state.sessions() as db:
        token, actor = session_user(db, request.cookies.get("mt_session", ""))
        request.state.actor_id, request.state.session_id = actor.id, token.id
        job = get_job(db, actor, workspace_id, job_id)
        if job.kind != "train" or job.mock:
            raise Problem(409, "INVALID_JOB_KIND", "TensorBoard 仅支持真实训练任务")
        validated_path(path, request.method, content_type)
        with state.tensorboard_pool.acquire(db, job, sync=(not path or path.removeprefix(DEFAULT_EXPERIMENT).startswith("data/"))) as viewer:
            status, content, headers = state.tensorboard_pool.proxy(
                viewer, path, request.method, request.url.query, body, content_type)
    return Response(content, status_code=status, headers=headers)


async def _view(workspace_id, job_id, request, path):
    viewer_prefix(workspace_id, job_id)
    if len(request.url.query) > MAX_REQUEST_BYTES:
        raise Problem(413, "FILE_TOO_LARGE", "TensorBoard 查询超过大小限制")
    body, content_type = b"", ""
    if request.method == "POST":
        # Official TensorBoard POSTs strictly read time series. They cannot
        # send the platform's X-CSRF-Token; authenticate and require same
        # configured origin, whitelist the routes and bound form data.
        if request.headers.get("origin") not in request.app.state.settings.allowed_origins:
            raise Problem(403, "FORBIDDEN", "TensorBoard 查询来源未获允许")
        content_type = request.headers.get("content-type", "")
        body = await request.body()
        if len(body) > MAX_REQUEST_BYTES:
            raise Problem(413, "FILE_TOO_LARGE", "TensorBoard 查询超过大小限制")
    return await to_thread.run_sync(_read, request, workspace_id, job_id, path, body, content_type)


@router.get("/", response_class=Response, summary="打开官方 TensorBoard",
            openapi_extra={"security": [{"APIKeyCookie": []}]},
            responses={200: {"content": {"text/html": {"schema": {"type": "string"}}}},
                       401: {"description": "未登录"}, 403: {"description": "无训练读取权限"},
                       404: {"description": "不可见任务"}, 409: {"description": "非真实训练任务"},
                       413: {"description": "指标超限"}, 503: {"description": "查看器繁忙或暂不可用"}})
async def view(workspace_id: str, job_id: str, request: Request):
    return await _view(workspace_id, job_id, request, "")


@router.api_route("/{path:path}", methods=["GET", "POST"], include_in_schema=False)
async def resource(workspace_id: str, job_id: str, path: str, request: Request):
    return await _view(workspace_id, job_id, request, path)
