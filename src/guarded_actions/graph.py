"""Guarded actions: an AI proposes a change to a business system; fixed rules decide what happens next.

The model never touches the order system. It only proposes an `Action`. Plain code checks the
proposal against policy, a person approves the risky ones, and only then is anything executed.
Every finished request is written to an audit log.
"""
from __future__ import annotations

import operator
import re
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt

from .audit import AuditSink
from .llm import ask_json
from .policy import Policy
from .store import Action, OrderSystem

__all__ = ["Action", "OrderSystem", "Policy", "build_graph", "resume"]


class State(TypedDict, total=False):
    request: str
    action: dict[str, Any]  # plain dict so checkpoints stay portable
    verdict: Literal["auto", "ask_human", "deny"]
    reason: str
    approved: bool
    approver: str
    result: str
    audit: Annotated[list[str], operator.add]


def propose(state: State) -> dict[str, Any]:
    """Read the request. A model may help; its output is checked against the Action schema."""
    text = state["request"]
    order = re.search(r"\b([A-Z]\d{3})\b", text)
    money = re.search(r"\$?\s?(\d+(?:\.\d{1,2})?)", text.replace(order.group(1), "") if order else text)
    if re.search(r"\brefund", text, re.I) and order and money:
        fallback = Action(kind="refund", order_id=order.group(1), amount=float(money.group(1)))
    elif re.search(r"\bcancel", text, re.I) and order:
        fallback = Action(kind="cancel_order", order_id=order.group(1))
    else:
        fallback = Action(kind="none")
    action = ask_json(
        "Extract one action from a customer-service request. "
        'Return {"kind":"refund|cancel_order|none","order_id":"","amount":0}.',
        text, Action, fallback,
    )
    return {"action": action.model_dump(), "audit": [f"proposed: {action.model_dump_json()}"]}


def make_guard(system: OrderSystem, policy: Policy) -> Any:
    def guard(state: State) -> dict[str, Any]:
        """Policy in code. This is the only place that decides what is allowed."""
        a = Action(**state["action"])

        def out(verdict: str, reason: str) -> dict[str, Any]:
            return {"verdict": verdict, "reason": reason, "audit": [f"guard: {verdict} ({reason})"]}

        if a.kind == "none":
            return out("deny", "no clear action found in the request")
        order = system.orders.get(a.order_id)
        if order is None:
            return out("deny", f"order {a.order_id} does not exist")
        if a.kind == "cancel_order":
            if order["status"] not in policy.cancellable_statuses:
                return out("deny", f"order is {order['status']}, cannot cancel")
            return out("ask_human", "cancellations always need a person")
        if a.amount <= 0 or a.amount > order["paid"]:
            return out("deny", f"refund must be between 0 and {order['paid']:.2f}")
        if a.amount <= policy.auto_refund_limit:
            return out("auto", f"within the {policy.auto_refund_limit:.0f} automatic limit")
        if a.amount <= policy.human_refund_limit:
            return out("ask_human", f"above {policy.auto_refund_limit:.0f}, needs approval")
        return out("deny", f"above the {policy.human_refund_limit:.0f} limit for this flow")
    return guard


def approval(state: State) -> dict[str, Any]:
    """Pause the graph and wait for a named person. Nothing before this point had a side effect."""
    answer = interrupt({"question": "Approve this action?", "action": state["action"], "why": state["reason"]})
    who = str(answer.get("by", "")).strip() if isinstance(answer, dict) else ""
    ok = bool(isinstance(answer, dict) and answer.get("approve") and who)  # no name, no approval
    note = f"human {who or '(unnamed)'}: {'approved' if ok else 'rejected'}"
    return {"approved": ok, "approver": who, "audit": [note]}


def make_execute(system: OrderSystem) -> Any:
    def execute(state: State) -> dict[str, Any]:
        result = system.execute(Action(**state["action"]))
        return {"result": result, "audit": [f"executed: {result}"]}
    return execute


def refuse(state: State) -> dict[str, Any]:
    why = state.get("reason") if state.get("verdict") == "deny" else "a person rejected it"
    return {"result": f"not done: {why}", "audit": [f"refused: {why}"]}


def make_record(sink: AuditSink | None) -> Any:
    def record(state: State, config: RunnableConfig) -> dict[str, Any]:
        if sink is not None:
            sink({
                "thread_id": config.get("configurable", {}).get("thread_id", ""),
                "request": state["request"], "action": state["action"],
                "verdict": state["verdict"], "reason": state["reason"],
                "approver": state.get("approver", ""), "result": state["result"],
            })
        return {}
    return record


def after_guard(state: State) -> str:
    return {"auto": "execute", "ask_human": "approval", "deny": "refuse"}[state["verdict"]]


def after_approval(state: State) -> str:
    return "execute" if state["approved"] else "refuse"


def build_graph(
    system: OrderSystem | None = None,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    policy: Policy | None = None,
    audit: AuditSink | None = None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    system = system or OrderSystem()
    g = StateGraph(State)
    g.add_node("propose", propose)
    g.add_node("guard", make_guard(system, policy or Policy()))
    g.add_node("approval", approval)
    g.add_node("execute", make_execute(system))
    g.add_node("refuse", refuse)
    g.add_node("record", make_record(audit))
    g.add_edge(START, "propose")
    g.add_edge("propose", "guard")
    g.add_conditional_edges("guard", after_guard, ["execute", "approval", "refuse"])
    g.add_conditional_edges("approval", after_approval, ["execute", "refuse"])
    g.add_edge("execute", "record")
    g.add_edge("refuse", "record")
    g.add_edge("record", END)
    # A checkpointer is required for pause and resume. Use SqliteSaver or Postgres in production.
    return g.compile(checkpointer=checkpointer or InMemorySaver())


def resume(graph: CompiledStateGraph[Any, Any, Any, Any], thread_id: str, approve: bool, by: str) -> dict[str, Any]:
    cfg: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    return dict(graph.invoke(Command(resume={"approve": approve, "by": by}), cfg))
