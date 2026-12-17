"""Stand-in for the system of record, with optional file persistence so the CLI works across runs.

Replace this class with your real API client. The rest of the graph only calls `execute`
and reads `orders`, so nothing else changes.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel


class Action(BaseModel):
    kind: Literal["refund", "cancel_order", "none"]
    order_id: str = ""
    amount: float = 0.0


DEFAULT_ORDERS: dict[str, dict[str, Any]] = {
    "A100": {"paid": 80.0, "status": "shipped"},
    "A200": {"paid": 450.0, "status": "shipped"},
    "A300": {"paid": 1200.0, "status": "shipped"},
    "A400": {"paid": 60.0, "status": "processing"},
}


class OrderSystem:
    def __init__(self, orders: dict[str, dict[str, Any]] | None = None, path: Path | None = None):
        self.path = path
        self.done: dict[str, str] = {}  # idempotency key -> result
        if path is not None and path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.orders, self.done = saved["orders"], saved.get("done", {})
        else:
            self.orders = orders if orders is not None else json.loads(json.dumps(DEFAULT_ORDERS))

    def _save(self) -> None:
        if self.path is None:
            return
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"orders": self.orders, "done": self.done}, fh, indent=2)
        os.replace(tmp, self.path)  # a crash can never leave a half-written file

    def execute(self, action: Action) -> str:
        key = hashlib.sha256(f"{action.kind}|{action.order_id}|{action.amount}".encode()).hexdigest()[:16]
        if key in self.done:  # the same request twice must not act twice
            return self.done[key] + " (already done, not repeated)"
        order = self.orders[action.order_id]
        if action.kind == "refund":
            order["paid"] = round(order["paid"] - action.amount, 2)
            result = f"refunded {action.amount:.2f} on {action.order_id}"
        else:
            order["status"] = "cancelled"
            result = f"cancelled {action.order_id}"
        self.done[key] = result
        self._save()
        return result
