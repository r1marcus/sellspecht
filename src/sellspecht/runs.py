# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ehrlicher Phasenstatus: ok, skipped oder red – nie ein stilles „ok“ bei Fehlschlag."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import insert, select

from sellspecht.db import schema as t
from sellspecht.db.store import Store, _row, now

STATUSES = ("ok", "skipped", "red")


@dataclass
class PhaseResult:
    phase: str
    action: str
    status: str
    reason: str = ""
    counts: dict = field(default_factory=dict)
    started_at: datetime | None = None

    def __post_init__(self):
        if self.status not in STATUSES:
            raise ValueError(f"Status muss einer von {STATUSES} sein, nicht {self.status!r}")


class RunLog:
    def __init__(self, store: Store):
        self.store = store

    def record(self, result: PhaseResult) -> str:
        rid = str(uuid.uuid4())
        with self.store.engine.begin() as c:
            c.execute(insert(t.runs).values(
                run_id=rid, workspace_id=self.store.ws, phase=result.phase, action=result.action,
                status=result.status, reason=result.reason, counts=result.counts,
                started_at=result.started_at or now(), finished_at=now()))
        return rid

    def last(self, n: int = 20) -> list[dict]:
        with self.store.engine.connect() as c:
            return [_row(r) for r in c.execute(
                select(t.runs).where(t.runs.c.workspace_id == self.store.ws)
                .order_by(t.runs.c.finished_at.desc(), t.runs.c.created_at.desc()).limit(n))]
