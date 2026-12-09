# SPDX-License-Identifier: AGPL-3.0-or-later
"""Profilabschnitt `personas`: wen wir in einer Firma suchen und wie wichtig die Rolle ist."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

DecisionLevel = Literal["gf", "bereichsleitung", "fach", "unbekannt"]


class PersonaSpec(BaseModel):
    id: str
    label: str
    keywords: list[str]  # Titel-Stichwörter, Teilstring ohne Groß-/Kleinschreibung ("Head of", "Leiter Service")
    decision_level: DecisionLevel = "unbekannt"
    points: int = Field(ge=0, le=100)

    @field_validator("keywords")
    @classmethod
    def _keywords(cls, v):
        cleaned = [k.strip() for k in v if k and k.strip()]
        if not cleaned:
            raise ValueError("mindestens ein Titel-Stichwort nötig")
        return cleaned


class PersonasSpec(BaseModel):
    roles: list[PersonaSpec] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)  # z. B. Azubi, Werkstudent
    min_email_score: int = Field(default=40, ge=0, le=100)  # ab diesem Personen-Score wird die E-Mail geprüft
    recheck_days: int = Field(default=30, gt=0)  # so alt darf die Personensuche sein

    @model_validator(mode="after")
    def _check(self):
        ids = [r.id for r in self.roles]
        if len(ids) != len(set(ids)):
            raise ValueError("doppelte Persona-ID")
        return self
