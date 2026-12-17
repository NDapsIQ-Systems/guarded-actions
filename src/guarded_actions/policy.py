"""The rules, as data. Change a limit by editing a file, not code; invalid rules refuse to load."""
from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field, model_validator


class Policy(BaseModel):
    auto_refund_limit: float = Field(100.0, gt=0)     # up to this: no person needed
    human_refund_limit: float = Field(500.0, gt=0)    # up to this: a person approves; above: refused
    cancellable_statuses: list[str] = Field(default_factory=lambda: ["processing"])

    @model_validator(mode="after")
    def _limits_make_sense(self) -> Policy:
        if self.auto_refund_limit > self.human_refund_limit:
            raise ValueError("auto_refund_limit cannot be higher than human_refund_limit")
        return self


def load_policy(path: Path | None) -> Policy:
    return Policy() if path is None else Policy(**json.loads(path.read_text(encoding="utf-8")))
