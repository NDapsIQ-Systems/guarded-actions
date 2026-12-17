"""Command line. Two steps, so a person can approve later, from another process or machine.

    guarded-actions submit "refund 300 on order A200"     -> prints a thread id and waits
    guarded-actions decide <thread id> --approve --by Dana  -> finishes it

Exit codes: 0 done, 1 refused, 3 waiting for a person, 2 usage or input error.
"""
from __future__ import annotations

import argparse
import logging
import sys
import uuid
from pathlib import Path
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver

from .audit import JsonlAudit
from .graph import build_graph, resume
from .policy import load_policy
from .store import OrderSystem

MAX_REQUEST_CHARS = 1000


def _graph(args: argparse.Namespace, saver: Any) -> Any:
    state = Path(args.state_dir)
    state.mkdir(parents=True, exist_ok=True)
    return build_graph(
        OrderSystem(path=state / "orders.json"), saver,
        load_policy(Path(args.policy) if args.policy else None), JsonlAudit(state / "audit.jsonl"),
    )


def _finish(out: dict[str, Any], thread: str) -> int:
    if "__interrupt__" in out:
        ask = out["__interrupt__"][0].value
        print(f"WAITING for approval: {ask['why']}\n  action: {ask['action']}\n  thread: {thread}")
        print(f"  decide with: guarded-actions decide {thread} --approve --by <your name>")
        return 3
    print(out["result"])
    return 1 if out["result"].startswith("not done") else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="guarded-actions", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    ap.add_argument("--state-dir", default="state", help="orders, approvals and audit log live here (default ./state)")
    ap.add_argument("--policy", help="policy JSON file (default: built-in limits)")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit", help="submit a request")
    s.add_argument("request")
    d = sub.add_parser("decide", help="approve or reject a waiting request")
    d.add_argument("thread")
    group = d.add_mutually_exclusive_group(required=True)
    group.add_argument("--approve", action="store_true")
    group.add_argument("--reject", action="store_true")
    d.add_argument("--by", required=True, help="the approver's name, recorded in the audit log")
    args = ap.parse_args(argv)
    level = logging.INFO if args.verbose else logging.WARNING
    logging.basicConfig(level=level, format="%(levelname)s %(message)s")

    Path(args.state_dir).mkdir(parents=True, exist_ok=True)
    with SqliteSaver.from_conn_string(str(Path(args.state_dir) / "approvals.sqlite")) as saver:
        graph = _graph(args, saver)
        if args.cmd == "submit":
            if not args.request.strip() or len(args.request) > MAX_REQUEST_CHARS:
                print(f"error: request must be 1 to {MAX_REQUEST_CHARS} characters", file=sys.stderr)
                return 2
            thread = uuid.uuid4().hex[:12]
            cfg: RunnableConfig = {"configurable": {"thread_id": thread}}
            return _finish(graph.invoke({"request": args.request}, cfg), thread)
        cfg = {"configurable": {"thread_id": args.thread}}
        if "approval" not in graph.get_state(cfg).next:
            print(f"error: nothing is waiting for approval on thread {args.thread}", file=sys.stderr)
            return 2
        return _finish(resume(graph, args.thread, approve=args.approve, by=args.by), args.thread)
