# SPDX-License-Identifier: AGPL-3.0-or-later
"""Profilabschnitt `outreach`: Absender, Ton, Kanäle, Abstände, Limits und Freigabe-Politik.

Harte Regel (hier im Loader erzwungen und in `outreach.approval` nochmals geprüft):
QC darf höchstens Follow-ups freigeben. Erstnachrichten, Vernetzungsanfragen und jede E-Mail
gibt immer ein Mensch frei.
"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

CHANNELS = ("email", "linkedin")
STEPS = ("connect", "first", "fu1", "fu2")
FOLLOWUP_STEPS = ("fu1", "fu2")
Channel = Literal["email", "linkedin"]
Step = Literal["connect", "first", "fu1", "fu2"]

DEFAULT_MAX_LENGTH: dict[str, dict[str, int]] = {
    "email": {"first": 1500, "fu1": 900, "fu2": 700},
    "linkedin": {"connect": 0, "first": 800, "fu1": 500, "fu2": 400},
}


def qc_may_ever_approve(channel: str, step: str) -> bool:
    """Die feste Grenze, unabhängig vom Profil: nur Follow-ups, nie E-Mail."""
    return channel != "email" and step in FOLLOWUP_STEPS


class Sender(BaseModel):
    name: str = ""
    company: str = ""
    signature: str = ""  # vollständiger Signaturblock für E-Mails


class Tone(BaseModel):
    form: Literal["sie"] = "sie"
    salutation_herr: str = "Sehr geehrter Herr {last_name}"
    salutation_frau: str = "Sehr geehrte Frau {last_name}"
    salutation_unknown: str = "Guten Tag {first_name} {last_name}"
    closing: str = "Mit freundlichen Grüßen"
    style: str = "sachlich, freundlich, konkret, ohne Floskeln und ohne Übertreibung"


class SendWindow(BaseModel):
    weekdays: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])  # 0 = Montag
    start: str = "08:30"
    end: str = "17:30"
    timezone: str = "Europe/Berlin"

    @field_validator("start", "end")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        h, _, m = v.partition(":")
        if not (h.isdigit() and m.isdigit() and 0 <= int(h) < 24 and 0 <= int(m) < 60):
            raise ValueError(f"Uhrzeit als HH:MM angeben, nicht {v!r}")
        return f"{int(h):02d}:{int(m):02d}"

    @field_validator("weekdays")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("Wochentage 0 (Montag) bis 6 (Sonntag)")
        return v

    @model_validator(mode="after")
    def _order(self):
        if self.start >= self.end:
            raise ValueError("Versandfenster: start muss vor end liegen")
        return self


class OutreachSpec(BaseModel):
    sender: Sender = Field(default_factory=Sender)
    tone: Tone = Field(default_factory=Tone)
    value_proposition: str = ""
    cta: str = ""
    forbidden_words: list[str] = Field(default_factory=list)
    allowed_links: list[str] = Field(default_factory=list)  # Domains, z. B. "musterwerk.de"
    max_length: dict[Channel, dict[Step, int]] = Field(default_factory=dict)

    channels: list[Channel] = Field(default_factory=list)  # Reihenfolge = Vorrang
    min_person_score: int = 50
    require_hook: bool = True  # ohne belegtes Signal kein Entwurf
    followup_days: list[int] = Field(default_factory=lambda: [7, 14])  # Abstand zur jeweils vorigen Nachricht
    daily_limits: dict[str, int] = Field(default_factory=lambda: {"email": 20, "linkedin": 20,
                                                                  "linkedin_connect": 15})
    send_window: SendWindow = Field(default_factory=SendWindow)
    approval: dict[Channel, dict[Step, Literal["human", "qc"]]] = Field(default_factory=dict)
    qc_llm_critique: bool = False

    email_footer: str = ""  # Pflichtangaben (Firma, Anschrift, Register, Geschäftsführung)
    unsubscribe_note: str = ("Wenn Sie keine weiteren Nachrichten von uns wünschen, antworten Sie bitte "
                             "kurz mit „Abmelden“.")

    @field_validator("followup_days")
    @classmethod
    def _positive(cls, v: list[int]) -> list[int]:
        if len(v) > 2 or any(d <= 0 for d in v):
            raise ValueError("followup_days: höchstens zwei positive Abstände (fu1, fu2)")
        return v

    @model_validator(mode="after")
    def _approval_policy(self):
        for channel, steps in self.approval.items():
            for step, who in steps.items():
                if who == "qc" and not qc_may_ever_approve(channel, step):
                    raise ValueError(f"approval.{channel}.{step}: Erstnachrichten, Vernetzungsanfragen und "
                                     "E-Mails gibt immer ein Mensch frei (nur 'human' erlaubt)")
        if len(set(self.channels)) != len(self.channels):
            raise ValueError("channels: Kanal doppelt")
        return self

    def approval_for(self, channel: str, step: str) -> str:
        who = self.approval.get(channel, {}).get(step, "human")
        return who if who == "human" or qc_may_ever_approve(channel, step) else "human"

    def max_length_for(self, channel: str, step: str) -> int:
        return self.max_length.get(channel, {}).get(step, DEFAULT_MAX_LENGTH.get(channel, {}).get(step, 1000))

    def limit_key(self, channel: str, step: str) -> str:
        return "linkedin_connect" if channel == "linkedin" and step == "connect" else channel
