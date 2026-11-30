from typing import Literal

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from ..errors import response
from ..permissions import require_admin
from ..services.audit_object_types import list_audit_object_types
from ..services.reports import audit_csv_stream, evaluation_csv, evaluation_summary
from .catalog_filters import Filters
from .deps import Actor, Db, Search

router = APIRouter(prefix='/api/v1', tags=['审计与评估报告'])


@router.get('/admin/audit-object-types')
def audit_object_types(request: Request, actor: Actor, db: Db):
    """审计对象类型清单（stage 26-2）：供审计筛选弹窗下拉使用，新增操作代码
    首段时只需改后端清单，前端不再同步维护；日志里已出现的新首段自动补上。"""
    require_admin(db, actor, 'audit.read')
    return response(request, list_audit_object_types(db))


@router.get('/admin/audit-export')
def export_audit(request: Request, actor: Actor, db: Db, filters: Filters, q: Search = '', space: Search = '',
                 status: Literal['', 'success', 'failure'] = ''):
    require_admin(db, actor, 'audit.read')
    return StreamingResponse(audit_csv_stream(db, actor, q, space, status, filters),
        media_type='text/csv; charset=utf-8',
        headers={'Content-Disposition': 'attachment; filename="audit.csv"'})


@router.get('/workspaces/{workspace_id}/jobs/{job_id}/evaluation-summary')
def summary(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db):
    return response(request, evaluation_summary(db, actor, workspace_id, job_id))


@router.get('/workspaces/{workspace_id}/jobs/{job_id}/evaluation-report')
def export_evaluation(workspace_id: str, job_id: str, request: Request, actor: Actor, db: Db,
                      format: Literal['json', 'csv'] = 'json'):
    value = evaluation_summary(db, actor, workspace_id, job_id)
    headers = {'Content-Disposition': f'attachment; filename="evaluation-{job_id}.{format}"'}
    if format == 'json':
        return JSONResponse(value, headers=headers)
    return Response(evaluation_csv(value), media_type='text/csv; charset=utf-8', headers=headers)
