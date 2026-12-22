"""LangGraph execution for one locked, durable platform checkpoint at a time.

The platform transaction is the checkpointer: never serialize a Session, actor,
credential, or pending approval into a second datastore. Model/tool/wait state
outlives each graph invocation, so a new process can reconstruct the next hop.
"""
from dataclasses import dataclass
from functools import lru_cache
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context
from sqlalchemy.orm import Session

from ..adaptive_schemas import AgentChoice, PlannerChoice
from ..assistant_models import AdaptiveAgentRun
from ..config import Settings
from ..errors import Problem
from ..models import User
from . import adaptive_agent as control, direct_agent_tools


@dataclass(frozen=True)
class Checkpoint:
    db: Session
    actor: User
    run: AdaptiveAgentRun
    settings: Settings


class Step(TypedDict, total=False):
    state: str
    choice: AgentChoice


def _set_request(_, runtime: Runtime[Checkpoint]):
    frame = runtime.context
    control._prepare(frame.db, frame.actor, frame.run, frame.settings)
    return {}


def _consume_model(_, runtime: Runtime[Checkpoint]):
    frame = runtime.context
    control._model_result(frame.db, frame.actor, frame.run)
    return {}


def _decode_tool(_, runtime: Runtime[Checkpoint]):
    return {"choice": PlannerChoice.validate_python(runtime.context.run.pending["choice"])}


def _choose_operation(state: Step):
    name = state["choice"].tool
    if name in direct_agent_tools.WRITE:
        return "platform_write"
    if name in direct_agent_tools.ACTIONS:
        return "platform_observe"
    if name in control.TOOL_PRIVILEGES or name == "platform_info":
        return "registered_read"
    return {"propose_experiment": "legacy_proposal", "ask": "clarify", "navigate": "navigation",
            "finish": "finish"}[name]


def _platform_tool(state: Step, runtime: Runtime[Checkpoint]):
    frame = runtime.context
    direct_agent_tools.execute(frame.db, frame.settings, frame.actor, frame.run, state["choice"], control._alias)
    return {}


def _registered_read(state: Step, runtime: Runtime[Checkpoint]):
    frame = runtime.context
    control._registered_read(frame.db, frame.settings, frame.actor, frame.run, state["choice"])
    return {}


def _legacy_proposal(state: Step, runtime: Runtime[Checkpoint]):
    frame = runtime.context
    control._legacy_proposal(frame.db, frame.actor, frame.run, state["choice"])
    return {}


def _clarify(state: Step, runtime: Runtime[Checkpoint]):
    frame = runtime.context
    control._clarify(frame.db, frame.run, state["choice"])
    return {}


def _navigation(state: Step, runtime: Runtime[Checkpoint]):
    frame = runtime.context
    control._navigate(frame.db, frame.actor, frame.run, state["choice"])
    return {}


def _finish(state: Step, runtime: Runtime[Checkpoint]):
    frame = runtime.context
    control._finish_reply(frame.db, frame.run, state["choice"])
    return {}


def _wait_tool(_, runtime: Runtime[Checkpoint]):
    frame = runtime.context
    choice = PlannerChoice.validate_python(frame.run.pending["choice"])
    direct_agent_tools.execute(frame.db, frame.settings, frame.actor, frame.run, choice, control._alias, continuing=True)
    return {}


def _wait_legacy(_, runtime: Runtime[Checkpoint]):
    frame = runtime.context
    control._wait_experiment(frame.db, frame.actor, frame.run)
    return {}


def _expired_approval(_, runtime: Runtime[Checkpoint]):
    # This node is reached only when the database's due time has elapsed.
    raise Problem(409, "AGENT_STALE_APPROVAL", "工具批准已过期，没有执行")


@lru_cache(maxsize=1)
def workflow():
    graph = StateGraph(Step, context_schema=Checkpoint)
    handler = {
        "prepare_model": _set_request, "consume_model": _consume_model, "decode_tool": _decode_tool,
        "registered_read": _registered_read, "platform_write": _platform_tool, "platform_observe": _platform_tool,
        "legacy_proposal": _legacy_proposal, "clarify": _clarify, "navigation": _navigation, "finish": _finish,
        "wait_tool": _wait_tool, "wait_legacy": _wait_legacy, "expired_approval": _expired_approval,
    }
    for name, node in handler.items():
        graph.add_node(name, node)
        if name != "decode_tool":
            graph.add_edge(name, END)
    graph.add_conditional_edges(START, lambda step: step["state"],
        {"planning": "prepare_model", "model": "consume_model", "tool": "decode_tool",
         "waiting_tool": "wait_tool", "waiting_experiment": "wait_legacy", "tool_approval": "expired_approval"})
    graph.add_conditional_edges("decode_tool", _choose_operation,
        ["registered_read", "platform_write", "platform_observe", "legacy_proposal", "clarify", "navigation", "finish"])
    return graph.compile()


def tick(db, actor, run, settings):
    # Every invoke is a single scheduling tick. With no process-local mutable
    # execution state, an approved or queued run safely resumes after restart.
    with tracing_context(enabled=False):
        workflow().invoke({"state": run.state}, context=Checkpoint(db, actor, run, settings))
