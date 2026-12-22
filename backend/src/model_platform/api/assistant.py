from fastapi import APIRouter, Request
from sqlalchemy import func, select

from ..adaptive_schemas import RunAnswer, RunChange, RunDecision, RunFollowup, RunInput, RunModelConfirm
from ..administration_schemas import PersonalModelInput
from ..assistant_models import AssistantRequest
from ..assistant_schemas import (AI_OUTPUT_TOKEN_LIMIT, AIPolicyInput, AgentGrant, AgentQuery, AgentSubmit, AgentSubmissionApproval,
                                 AssistantApply, AssistantConfirm, AssistantPrepare)
from ..services import adaptive_agent, agent_authorization, agent_workflows
from ..errors import Problem, response
from ..outputs import Envelope
from ..permissions import workspace_access, effective_policy
from ..services.assistant_policy import agent_default, policy_view, public_connections, save_policy
from ..services.personal_agent import change_personal, own_connection, personal_view
from ..services.assistant_requests import cancel, confirm, find_request, prepare, request_view, visible
from ..services.assistant_requests import apply as apply_result
from ..services.assistant_sources import permission
from ..workflow_schemas import WorkflowChange, WorkflowDecision, WorkflowInput
from .deps import Actor, Db, Expected, Page, PageSize

router = APIRouter(tags=["智能辅助"])
base = "/api/v1/workspaces/{workspace_id}"


@router.get(base + "/assistant-policy", response_model=Envelope[dict])
def read_policy(workspace_id: str, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "assistants.use")
    return response(request, policy_view(db, workspace_id))


@router.post(base + "/assistant-policy", response_model=Envelope[dict])
def update_policy(workspace_id: str, payload: AIPolicyInput, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "members.manage")
    return response(request, save_policy(db, actor, workspace_id, payload))


@router.get(base + "/assistant-options", response_model=Envelope[dict])
def options(workspace_id: str, request: Request, actor: Actor, db: Db):
    space = workspace_access(db, actor, workspace_id, "assistants.use")
    policy = policy_view(db, workspace_id)
    manager = (actor.is_admin or space.owner_id == actor.id) and "members.manage" in effective_policy(db, actor)[0]
    return response(request, {"policy": policy, "connections": public_connections(db, None if manager else policy["connection_ids"]),
        "agent_default_id": agent_default(db, policy), "personal_agent": personal_view(own_connection(db, actor, workspace_id)),
        "policy_limits": {"max_tokens": AI_OUTPUT_TOKEN_LIMIT},
        "purposes": [{"key": "annotation", "name": "智能标注"}, {"key": "parameters", "name": "智能参数"},
                     {"key": "logs", "name": "智能解释"}, {"key": "agent", "name": "训练助手"}]})


@router.post(base + "/personal-agent", response_model=Envelope[dict])
def save_personal(workspace_id: str, payload: PersonalModelInput, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "assistants.use")
    return response(request, change_personal(db, request.app.state.settings, actor, workspace_id, payload.revision, payload))


@router.post(base + "/personal-agent/remove", response_model=Envelope[dict])
def remove_personal(workspace_id: str, request: Request, actor: Actor, db: Db, expected: Expected):
    workspace_access(db, actor, workspace_id, "assistants.use")
    return response(request, change_personal(db, request.app.state.settings, actor, workspace_id, expected))


@router.post(base + "/agent-tools", response_model=Envelope[dict])
def agent_tools(workspace_id: str, payload: AgentQuery, request: Request, actor: Actor, db: Db):
    return response(request, agent_authorization.query(db, request.app.state.settings, actor, workspace_id, payload))


@router.get(base + "/agent-authorizations", response_model=Envelope[dict])
def agent_authorizations(workspace_id: str, request: Request, actor: Actor, db: Db):
    return response(request, agent_authorization.list_grants(db, actor, workspace_id))


@router.post(base + "/agent-authorizations", response_model=Envelope[dict])
def authorize_agent(workspace_id: str, payload: AgentGrant, request: Request, actor: Actor, db: Db):
    return response(request, agent_authorization.grant_tool(db, actor, workspace_id, payload))


@router.post(base + "/agent-authorizations/{authorization_id}/revoke", response_model=Envelope[dict])
def revoke_agent(workspace_id: str, authorization_id: str, request: Request, actor: Actor, db: Db):
    return response(request, agent_authorization.revoke_grant(db, actor, workspace_id, authorization_id))


@router.post(base + "/agent-submissions/preview", response_model=Envelope[dict])
def agent_submission_preview(workspace_id: str, payload: AgentSubmit, request: Request, actor: Actor, db: Db):
    return response(request, agent_authorization.prepare_submission(db, actor, workspace_id, payload.job_id))


@router.post(base + "/agent-submissions/confirm", response_model=Envelope[dict])
def agent_submission_confirm(workspace_id: str, payload: AgentSubmissionApproval, request: Request, actor: Actor, db: Db):
    return response(request, agent_authorization.approve_submission(db, request.app.state.settings, actor,
                                                                   workspace_id, payload))


@router.get(base + "/assistant-requests")
def requests_list(workspace_id: str, request: Request, actor: Actor, db: Db,
                  page: Page = 1, page_size: PageSize = 20,
                  status: str = "", purpose: str = ""):
    workspace_access(db, actor, workspace_id, "assistants.use")
    query = select(AssistantRequest).where(AssistantRequest.workspace_id == workspace_id)
    actions = effective_policy(db, actor)[0]
    purposes = (["annotation"] if "datasets.read" in actions else []) + (["parameters", "logs"] if "training.read" in actions else [])
    query = query.where(AssistantRequest.purpose.in_([*purposes, "agent"]))
    if not actor.is_admin:
        # 普通成员只看到自己的请求，避免跨成员读取他人预览与结果。
        query = query.where(AssistantRequest.created_by == actor.id)
    if status:
        query = query.where(AssistantRequest.status == status)
    if purpose:
        query = query.where(AssistantRequest.purpose == purpose)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(query.order_by(AssistantRequest.created_at.desc(), AssistantRequest.id)
                       .offset((page - 1) * page_size).limit(page_size)).all()
    return response(request, [request_view(db, item) for item in items],
                    pagination={"page": page, "page_size": page_size, "total": total})


@router.post(base + "/assistant-requests", status_code=201, response_model=Envelope[dict])
def create_request(workspace_id: str, payload: AssistantPrepare, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "assistants.use")
    return response(request, prepare(db, request.app.state.settings, actor, workspace_id, payload))


@router.get(base + "/assistant-requests/{request_id}", response_model=Envelope[dict])
def get_request(workspace_id: str, request_id: str, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "assistants.use")
    item = find_request(db, workspace_id, request_id)
    if item.purpose == "agent_step" or not visible(db, actor, workspace_id, item):
        raise Problem(403, "FORBIDDEN", "无权查看其他成员的智能请求")
    permission(db, actor, workspace_id, item.purpose)
    return response(request, request_view(db, item))


@router.post(base + "/assistant-requests/{request_id}/confirm", response_model=Envelope[dict])
def confirm_request(workspace_id: str, request_id: str, payload: AssistantConfirm, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "assistants.use")
    item = find_request(db, workspace_id, request_id)
    if item.purpose == "agent_step":
        raise Problem(404, "NOT_FOUND", "请在本人智能执行中查看预览")
    return response(request, confirm(db, actor, item, payload.input_digest, settings=request.app.state.settings))


@router.post(base + "/assistant-requests/{request_id}/cancel", response_model=Envelope[dict])
def cancel_request(workspace_id: str, request_id: str, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "assistants.use")
    item = find_request(db, workspace_id, request_id)
    if item.purpose == "agent_step":
        raise Problem(404, "NOT_FOUND", "请在本人智能执行中取消")
    return response(request, cancel(db, actor, item))


@router.post(base + "/assistant-requests/{request_id}/apply", response_model=Envelope[dict])
def apply_request(workspace_id: str, request_id: str, payload: AssistantApply, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, "assistants.use")
    return response(request, apply_result(db, actor, find_request(db, workspace_id, request_id), payload))


@router.get(base + "/agent-workflows", response_model=Envelope[list[dict]])
def workflows(workspace_id: str, request: Request, actor: Actor, db: Db):
    return response(request, agent_workflows.list_flows(db, actor, workspace_id))


@router.post(base + "/agent-workflows", status_code=201, response_model=Envelope[dict])
def create_workflow(workspace_id: str, payload: WorkflowInput, request: Request, actor: Actor, db: Db):
    return response(request, agent_workflows.create(db, actor, workspace_id, payload))


@router.get(base + "/agent-workflows/{flow_id}", response_model=Envelope[dict])
def workflow(workspace_id: str, flow_id: str, request: Request, actor: Actor, db: Db):
    return response(request, agent_workflows.view(db, actor, workspace_id, flow_id))


@router.post(base + "/agent-workflows/{flow_id}/decision", response_model=Envelope[dict])
def decide_workflow(workspace_id: str, flow_id: str, payload: WorkflowDecision, request: Request, actor: Actor, db: Db):
    return response(request, agent_workflows.decide(db, actor, workspace_id, flow_id, payload))


@router.post(base + "/agent-workflows/{flow_id}/cancel", response_model=Envelope[dict])
def cancel_workflow(workspace_id: str, flow_id: str, payload: WorkflowChange, request: Request, actor: Actor, db: Db):
    return response(request, agent_workflows.cancel(db, actor, workspace_id, flow_id, payload.revision))


@router.post(base + "/agent-workflows/{flow_id}/retry", response_model=Envelope[dict])
def retry_workflow(workspace_id: str, flow_id: str, payload: WorkflowChange, request: Request, actor: Actor, db: Db):
    return response(request, agent_workflows.retry(db, actor, workspace_id, flow_id, payload.revision))


@router.get(base + "/adaptive-agents", response_model=Envelope[list[dict]])
def adaptive_list(workspace_id: str, request: Request, actor: Actor, db: Db):
    return response(request, adaptive_agent.list_runs(db, actor, workspace_id))


@router.post(base + "/adaptive-agents", status_code=201, response_model=Envelope[dict])
def adaptive_start(workspace_id: str, payload: RunInput, request: Request, actor: Actor, db: Db):
    return response(request, adaptive_agent.start(db, actor, workspace_id, payload))


@router.get(base + "/adaptive-agents/{run_id}", response_model=Envelope[dict])
def adaptive_read(workspace_id: str, run_id: str, request: Request, actor: Actor, db: Db):
    return response(request, adaptive_agent.get_run(db, actor, workspace_id, run_id))


@router.get(base + "/adaptive-agents/{run_id}/history", response_model=Envelope[dict])
def adaptive_history(workspace_id: str, run_id: str, request: Request, actor: Actor, db: Db, before: int | None = None):
    return response(request, adaptive_agent.history(db, actor, workspace_id, run_id, before))


@router.post(base + "/adaptive-agents/{run_id}/model-confirm", response_model=Envelope[dict])
def adaptive_confirm(workspace_id: str, run_id: str, payload: RunModelConfirm, request: Request, actor: Actor, db: Db):
    return response(request, adaptive_agent.approve_model(db, actor, workspace_id, run_id, payload, request.app.state.settings))


@router.post(base + "/adaptive-agents/{run_id}/decision", response_model=Envelope[dict])
def adaptive_decide(workspace_id: str, run_id: str, payload: RunDecision, request: Request, actor: Actor, db: Db):
    return response(request, adaptive_agent.decide(db, actor, workspace_id, run_id, payload))


@router.post(base + "/adaptive-agents/{run_id}/resume", response_model=Envelope[dict])
def adaptive_resume(workspace_id: str, run_id: str, payload: RunAnswer, request: Request, actor: Actor, db: Db):
    return response(request, adaptive_agent.resume(db, actor, workspace_id, run_id, payload))


@router.post(base + "/adaptive-agents/{run_id}/messages", response_model=Envelope[dict])
def adaptive_message(workspace_id: str, run_id: str, payload: RunFollowup, request: Request, actor: Actor, db: Db):
    return response(request, adaptive_agent.follow_up(db, actor, workspace_id, run_id, payload))


@router.delete(base + "/adaptive-agents/{run_id}/messages/{key}", response_model=Envelope[dict])
def adaptive_unqueue(workspace_id: str, run_id: str, key: str, request: Request, actor: Actor, db: Db):
    return response(request, adaptive_agent.remove_queued(db, actor, workspace_id, run_id, key))


@router.post(base + "/adaptive-agents/{run_id}/retry-model", response_model=Envelope[dict])
def adaptive_retry_model(workspace_id: str, run_id: str, payload: RunChange, request: Request, actor: Actor, db: Db):
    return response(request, adaptive_agent.retry_model(db, actor, workspace_id, run_id, payload))


@router.post(base + "/adaptive-agents/{run_id}/cancel", response_model=Envelope[dict])
def adaptive_cancel(workspace_id: str, run_id: str, payload: RunChange, request: Request, actor: Actor, db: Db):
    return response(request, adaptive_agent.cancel(db, actor, workspace_id, run_id, payload))
