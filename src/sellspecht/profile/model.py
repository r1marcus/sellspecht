# SPDX-License-Identifier: AGPL-3.0-or-later
"""ICP-Profil: wer passt (Fit), welche Anlässe zählen (Signale), wie gesucht wird."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from sellspecht.profile.personas import PersonasSpec
from sellspecht.profile.outreach import OutreachSpec


class Row(BaseModel):
    id: str
    label: str
    points: int
    hint: str = ""
    min: int | None = None  # employees
    max: int | None = None  # employees
    countries: list[str] = Field(default_factory=list)  # region
    postal_prefixes: list[str] = Field(default_factory=list)  # region


class Component(BaseModel):
    id: str
    label: str
    kind: Literal["llm_choice", "employees", "region"]
    rows: list[Row]
    default_row: str | None = None

    @model_validator(mode="after")
    def _check(self):
        ids = [r.id for r in self.rows]
        if len(ids) != len(set(ids)):
            raise ValueError(f"doppelte Row-ID in Komponente {self.id}")
        if self.default_row and self.default_row not in ids:
            raise ValueError(f"default_row {self.default_row} fehlt in Komponente {self.id}")
        return self

    @property
    def max_points(self) -> int:
        return max(r.points for r in self.rows)

    def row(self, row_id: str) -> Row | None:
        return next((r for r in self.rows if r.id == row_id), None)


class HardRule(BaseModel):
    id: str
    when_component: str
    max_points: int
    unless_signal: str | None = None
    note: str


class Deduction(BaseModel):
    id: str
    label: str
    points: int
    hint: str = ""

    @field_validator("points")
    @classmethod
    def _negative(cls, v):
        if v >= 0:
            raise ValueError("Abzüge müssen negativ sein")
        return v


class FitSpec(BaseModel):
    components: list[Component]
    hard_rules: list[HardRule] = Field(default_factory=list)
    deductions: list[Deduction] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self):
        ids = {c.id for c in self.components}
        if len(ids) != len(self.components):
            raise ValueError("doppelte Komponenten-ID")
        for rule in self.hard_rules:
            if rule.when_component not in ids:
                raise ValueError(f"hard_rule {rule.id}: unbekannte Komponente {rule.when_component}")
        return self

    @property
    def max_total(self) -> int:
        return sum(c.max_points for c in self.components)

    def component(self, cid: str) -> Component:
        return next(c for c in self.components if c.id == cid)


class SignalSpec(BaseModel):
    description: str
    weight: float = Field(ge=-1, le=1)
    half_life_days: int = Field(default=60, gt=0)
    kind: Literal["intent", "exclude"] = "intent"


class DiscoverySpec(BaseModel):
    queries: list[str]
    weekly_quota: int = Field(gt=0)
    min_stock_days: float = 5


class PrioritySpec(BaseModel):
    intent_floor: float = Field(default=0.5, ge=0, le=1)
    min_fit_for_stock: int = 50


class Profile(BaseModel):
    version: str
    name: str
    offer: str
    language: str = "de"
    fit: FitSpec
    signals: dict[str, SignalSpec]
    discovery: DiscoverySpec
    priority: PrioritySpec = Field(default_factory=PrioritySpec)
    personas: PersonasSpec = Field(default_factory=PersonasSpec)  # Stufe 2: wen suchen wir in der Firma
    outreach: OutreachSpec = Field(default_factory=OutreachSpec)  # Stufe 3/4

    @model_validator(mode="after")
    def _check(self):
        for rule in self.fit.hard_rules:
            if rule.unless_signal and rule.unless_signal not in self.signals:
                raise ValueError(f"hard_rule {rule.id}: unbekanntes Signal {rule.unless_signal}")
        return self
