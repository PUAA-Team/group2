from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base
from .models import Revision, Timestamp


class WorkspaceAIPolicy(Timestamp, Revision, Base):
    __tablename__ = "workspace_ai_policies"
    id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class AssistantRequest(Timestamp, Revision, Base):
    __tablename__ = "assistant_requests"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(24))
    connection_id: Mapped[str] = mapped_column(ForeignKey("model_connections.id"))
    connection_revision: Mapped[int] = mapped_column(Integer)
    policy_revision: Mapped[int] = mapped_column(Integer)
    source: Mapped[dict] = mapped_column(JSON)
    messages: Mapped[list] = mapped_column(JSON)
    preview: Mapped[dict] = mapped_column(JSON)
    input_digest: Mapped[str] = mapped_column(String(64))
    max_tokens: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(24), default="preview", index=True)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    usage: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[dict] = mapped_column(JSON, default=dict)


class AssistantAdoption(Timestamp, Base):
    __tablename__ = "assistant_adoptions"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    request_id: Mapped[str] = mapped_column(ForeignKey("assistant_requests.id"), unique=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    payload_digest: Mapped[str] = mapped_column(String(64))
    target: Mapped[dict] = mapped_column(JSON)


class AgentAuthorization(Base):
    __tablename__ = "agent_authorizations"
    __table_args__ = (UniqueConstraint("workspace_id", "actor_id", "operation", "target",
                                       name="uq_agent_authorization_scope"),)
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    operation: Mapped[str] = mapped_column(String(32))
    target: Mapped[str] = mapped_column(String(40))
    mode: Mapped[str] = mapped_column(String(10))
    state: Mapped[str] = mapped_column(String(10))
    nonce: Mapped[str] = mapped_column(String(40))
    limit: Mapped[int] = mapped_column(Integer)
    target_revision: Mapped[int | None] = mapped_column(Integer)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentWorkflow(Timestamp, Revision, Base):
    __tablename__ = "agent_workflows"
    __table_args__ = (
        UniqueConstraint("workspace_id", "actor_id", "request_key", name="uq_agent_workflow_request"),
        Index("ix_agent_workflow_due", "state", "next_at"),
        Index("ix_agent_workflow_owner", "workspace_id", "actor_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    request_key: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(20))
    step: Mapped[str] = mapped_column(String(24))
    next_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    plan: Mapped[dict] = mapped_column(JSON)
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    approval: Mapped[dict] = mapped_column(JSON, default=dict)
    trace: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[dict] = mapped_column(JSON, default=dict)
    retries: Mapped[int] = mapped_column(Integer, default=0)


class AdaptiveAgentRun(Timestamp, Revision, Base):
    __tablename__ = "adaptive_agent_runs"
    __table_args__ = (
        UniqueConstraint("workspace_id", "actor_id", "request_key", name="uq_adaptive_agent_key"),
        Index("ix_adaptive_agent_owner", "workspace_id", "actor_id", "created_at"),
        Index("ix_adaptive_agent_due", "state", "next_at"),
    )
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    request_key: Mapped[str] = mapped_column(String(64))
    goal: Mapped[str] = mapped_column(String(800))
    connection_id: Mapped[str] = mapped_column(String(40))
    state: Mapped[str] = mapped_column(String(24))
    next_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    round_count: Mapped[int] = mapped_column(Integer, default=0)
    # Memory is private, and never forwarded wholesale to the model.
    memory: Mapped[dict] = mapped_column(JSON)
    pending: Mapped[dict] = mapped_column(JSON)
    trace: Mapped[list] = mapped_column(JSON)
    active_request_id: Mapped[str | None] = mapped_column(String(40))
    workflow_id: Mapped[str | None] = mapped_column(String(40))


class AgentConversationEntry(Base):
    __tablename__ = "agent_conversation_history"
    run_id: Mapped[str] = mapped_column(ForeignKey("adaptive_agent_runs.id", ondelete="CASCADE"), primary_key=True)
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(12))
    payload: Mapped[dict] = mapped_column(JSON)
