# SPDX-License-Identifier: AGPL-3.0-or-later
"""Schnittstelle für eine spätere Registerquelle (bewusst ohne eingebaute Umsetzung).

Warum keine eingebaute Abfrage von handelsregister.de: Die Nutzungsordnung des gemeinsamen
Registerportals erlaubt höchstens 60 Abrufe pro Stunde und untersagt systematische Abrufe zum Aufbau
paralleler Register; es gibt keine offizielle Programmierschnittstelle. Details: docs/stages/1b.md.

Wer eine Quelle anbindet (lizenzierter Datenanbieter, eigener Zugang mit Erlaubnis), implementiert
`RegisterSource` und hält sich an:
- `min_interval_seconds` wird über `Throttle` eingehalten (für das Registerportal mindestens 60 s).
- Captchas, Sperren und Abrufgrenzen werden **nie** umgangen: `RegisterSourceError` werfen, fertig.
- Kein Massenabruf: nur Firmen nachschlagen, die ohnehin bewertet werden.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


class RegisterSourceError(RuntimeError):
    """Quelle nicht nutzbar (nicht erreichbar, Captcha, Sperre, Grenze erreicht). Nie umgehen."""


@dataclass(frozen=True)
class RegisterRecord:
    name: str
    legal_form: str | None
    court: str | None
    number: str | None
    status: str = "aktiv"  # aktiv | geloescht | insolvenz | unbekannt
    source_url: str | None = None


class RegisterSource(Protocol):
    name: str
    min_interval_seconds: float

    def lookup(self, court: str, number: str, name: str) -> RegisterRecord | None:
        """Eintrag zu Gericht + Nummer, None wenn nicht gefunden. Fehler → RegisterSourceError."""
        ...


class Throttle:
    """Mindestabstand zwischen zwei Abrufen (prozesslokal)."""

    def __init__(self, min_interval_seconds: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.interval, self.clock, self.sleep = min_interval_seconds, clock, sleep
        self._last: float | None = None

    def wait(self) -> None:
        if self._last is not None:
            remaining = self.interval - (self.clock() - self._last)
            if remaining > 0:
                self.sleep(remaining)
        self._last = self.clock()
