"""LangGraph workflow: supervisor -> agent <-> tools / human approval -> finalize."""

import json
import logging
import time
from collections.abc import Callable
from typing import Annotated, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt

from app.agents.profiles import PROFILES
from app.agents.router import Router
from app.agents.tools import SupportTool, ToolOutput
from app.core.exceptions import AppError, InvalidInputError
from app.core.security import Principal, Role
from app.llm.factory import call_model, message_text
from app.rag.context import add_sources, format_sources, resolve_citations
from app.services.approvals import ApprovalService

logger = logging.getLogger(__name__)

STEP_LIMIT_REPLY = (
    "I could not finish this request within the allowed number of steps. "
    "Please split it into smaller requests, or ask me to open a ticket."
)
EMPTY_REPLY = "I cannot help with that request. Please rephrase it, or ask me to open a ticket."


class AgentState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]  # Kept for the whole conversation.
    user: dict  # {"user_id", "role"}
    thread_id: str
    agent: str
    # The fields below are reset by the supervisor on every turn.
    steps: int
    sources: list[dict]
    citations: list[dict]
    trace: list[dict]


def split_turns(messages: list[BaseMessage]) -> list[list[BaseMessage]]:
    turns: list[list[BaseMessage]] = []
    for message in messages:
        if isinstance(message, HumanMessage):
            turns.append([])
        if turns:
            turns[-1].append(message)
    return turns


def final_reply(turn: list[BaseMessage]) -> AIMessage | None:
    last = turn[-1]
    return last if isinstance(last, AIMessage) and not last.tool_calls else None


def build_history(messages: list[BaseMessage], max_turns: int) -> list[BaseMessage]:
    """Conversation memory for the model.

    Finished turns are reduced to the question and the final answer. That saves tokens, keeps
    old citation numbers away from new ones, and lets agents with different tools share one
    conversation. The current turn is kept exactly as it is, which tool calling requires.
    """
    *finished, current = split_turns(messages)
    history: list[BaseMessage] = []
    for turn in finished[-max_turns:] if max_turns else []:
        if reply := final_reply(turn):
            history += [HumanMessage(turn[0].content), AIMessage(message_text(reply))]
    return history + current


def open_tool_calls(messages: list[BaseMessage]) -> list[dict]:
    """Tool calls of the latest model message that have no result yet."""
    answered: set[str] = set()
    for message in reversed(messages):
        if isinstance(message, ToolMessage):
            answered.add(message.tool_call_id)
        elif isinstance(message, AIMessage):
            return [c for c in message.tool_calls if c["id"] not in answered]
        else:
            break
    return []


def _principal(state: AgentState) -> Principal:
    return Principal(state["user"]["user_id"], Role(state["user"]["role"]))


class SupportGraph:
    """Holds the dependencies of the graph nodes and compiles the graph."""

    def __init__(
        self,
        *,
        llm: BaseChatModel,
        router: Router,
        tools: dict[str, SupportTool],
        approvals: ApprovalService,
        max_steps: int,
        history_turns: int,
    ) -> None:
        self._router = router
        self._tools = tools
        self._approvals = approvals
        self._max_steps = max_steps
        self._history_turns = history_turns
        self._models = {
            name: llm.bind_tools([tools[t].schema() for t in profile.tools])
            for name, profile in PROFILES.items()
        }

    # --- Nodes ---------------------------------------------------------------------------
    def _supervisor(self, state: AgentState) -> dict:
        started = time.perf_counter()
        turns = split_turns(state["messages"])
        text = str(turns[-1][0].content)
        previous_text = str(turns[-2][0].content) if len(turns) > 1 else ""
        agent, reason = self._router.route(text, state.get("agent"), previous_text)
        logger.info("Message routed", extra={"agent": agent, "reason": reason})
        return {
            "agent": agent,
            "steps": 0,
            "sources": [],
            "citations": [],
            "trace": [_step("supervisor", f"{agent}: {reason}", started)],
        }

    def _agent_node(self, name: str) -> Callable[[AgentState], dict]:
        profile = PROFILES[name]

        def run(state: AgentState) -> dict:
            started = time.perf_counter()
            steps = state["steps"] + 1
            if steps > self._max_steps:
                reply = AIMessage(STEP_LIMIT_REPLY)
            else:
                user = state["user"]
                system = (
                    f"{profile.system_prompt}\n\n"
                    f"Current user: {user['user_id']} (role: {user['role']})"
                )
                history = build_history(state["messages"], self._history_turns)
                reply = call_model(self._models[name], [SystemMessage(system), *history])
                if not reply.tool_calls and not message_text(reply):
                    # For example a safety refusal, which arrives without any text.
                    reply = AIMessage(EMPTY_REPLY)
            called = ", ".join(c["name"] for c in reply.tool_calls)
            detail = f"calls {called}" if called else "answers"
            trace = [*state["trace"], _step(f"{name}_agent", detail, started)]
            return {"messages": [reply], "steps": steps, "trace": trace}

        return run

    def _tools_node(self, state: AgentState) -> dict:
        """Run every open call that does not need approval."""
        sources, trace, results = state["sources"], list(state["trace"]), []
        for call in open_tool_calls(state["messages"]):
            if self._is_sensitive(call):
                continue
            started = time.perf_counter()
            try:
                tool = self._allowed_tool(state["agent"], call["name"])
                output = tool.run(_principal(state), tool.parse(call["args"]))
                content, sources = self._render(output, sources)
                results.append(_result(call, content))
                trace.append(_step("tools", f"{call['name']}: ok", started))
            except AppError as exc:
                results.append(_result(call, exc.message, error=True))
                trace.append(_step("tools", f"{call['name']}: {exc.code}", started))
            except Exception:
                logger.exception("Tool failed", extra={"tool": call["name"]})
                message = f"The tool {call['name']} failed because of an internal error."
                results.append(_result(call, message, error=True))
                trace.append(_step("tools", f"{call['name']}: internal_error", started))
        return {"messages": results, "sources": sources, "trace": trace}

    def _approval_node(self, state: AgentState) -> dict:
        """Pause for a human, then run or skip ONE sensitive call.

        LangGraph replays this node from the top when it resumes. Everything before
        ``interrupt`` is therefore safe to repeat, and the action itself comes after it.
        """
        started = time.perf_counter()
        call = next(c for c in open_tool_calls(state["messages"]) if self._is_sensitive(c))
        principal = _principal(state)

        def done(content: str, outcome: str, error: bool = False) -> dict:
            step = _step("human_approval", f"{call['name']}: {outcome}", started)
            return {"messages": [_result(call, content, error)], "trace": [*state["trace"], step]}

        try:
            tool = self._allowed_tool(state["agent"], call["name"])
            args = tool.parse(call["args"])
            # Impossible or forbidden requests are refused before they reach an approver.
            summary = tool.describe(principal, args)
        except AppError as exc:
            self._approvals.finish(call["id"], succeeded=False)
            return done(exc.message, exc.code, error=True)

        request = self._approvals.request(
            tool_call_id=call["id"],
            thread_id=state["thread_id"],
            requested_by=principal.user_id,
            tool_name=tool.name,
            arguments=args.model_dump(),
            summary=summary,
        )
        decision = interrupt({"approval_id": request.id})

        if not decision["approved"]:
            note = f" Reason: {decision['note']}" if decision["note"] else ""
            message = f"An approver rejected this action, so nothing was changed.{note}"
            return done(message, "rejected", error=True)
        try:
            output = tool.run(principal, args)
        except AppError as exc:
            self._approvals.finish(call["id"], succeeded=False)
            return done(exc.message, exc.code, error=True)
        except Exception:
            logger.exception("Approved tool failed", extra={"tool": tool.name})
            self._approvals.finish(call["id"], succeeded=False)
            return done("The action failed because of an internal error.", "failed", error=True)
        self._approvals.finish(call["id"], succeeded=True)
        logger.info(
            "Sensitive action executed",
            extra={"tool": tool.name, "user": principal.user_id, "approver": decision["by"]},
        )
        return done(json.dumps(output.data), "executed")

    def _finalize(self, state: AgentState) -> dict:
        """Validate the citations and store the clean answer in the conversation."""
        last = state["messages"][-1]
        answer, citations = resolve_citations(message_text(last), state["sources"])
        return {
            "messages": [AIMessage(content=answer, id=last.id)],  # Same id: replaces the message.
            "citations": [c.model_dump() for c in citations],
        }

    # --- Routing between nodes -----------------------------------------------------------
    def _next_step(self, state: AgentState) -> str:
        calls = open_tool_calls(state["messages"])
        if any(not self._is_sensitive(c) for c in calls):
            return "tools"
        if calls:
            return "human_approval"
        if isinstance(state["messages"][-1], ToolMessage):
            return f"{state['agent']}_agent"
        return "finalize"

    # --- Helpers -------------------------------------------------------------------------
    def _is_sensitive(self, call: dict) -> bool:
        tool = self._tools.get(call["name"])
        return tool is not None and tool.sensitive

    def _allowed_tool(self, agent: str, name: str) -> SupportTool:
        if name not in PROFILES[agent].tools:
            raise InvalidInputError(f"The tool {name!r} is not available to this agent")
        return self._tools[name]

    @staticmethod
    def _render(output: ToolOutput, sources: list[dict]) -> tuple[str, list[dict]]:
        if output.hits is None:
            return json.dumps(output.data), sources
        sources, selected = add_sources(sources, output.hits)
        return format_sources(selected), sources

    def compile(self, checkpointer: BaseCheckpointSaver):
        graph = StateGraph(AgentState)
        agents = [f"{name}_agent" for name in PROFILES]
        steps = ["tools", "human_approval", "finalize", *agents]

        graph.add_node("supervisor", self._supervisor)
        for name in PROFILES:
            graph.add_node(f"{name}_agent", self._agent_node(name))
        graph.add_node("tools", self._tools_node)
        graph.add_node("human_approval", self._approval_node)
        graph.add_node("finalize", self._finalize)

        graph.add_edge(START, "supervisor")
        graph.add_conditional_edges("supervisor", lambda s: f"{s['agent']}_agent", agents)
        for node in [*agents, "tools", "human_approval"]:
            graph.add_conditional_edges(node, self._next_step, steps)
        graph.add_edge("finalize", END)
        return graph.compile(checkpointer=checkpointer)


def _step(node: str, detail: str, started: float) -> dict:
    elapsed = round((time.perf_counter() - started) * 1000, 2)
    return {"node": node, "detail": detail, "duration_ms": elapsed}


def _result(call: dict, content: str, error: bool = False) -> ToolMessage:
    return ToolMessage(
        content=content,
        name=call["name"],
        tool_call_id=call["id"],
        status="error" if error else "success",
    )
