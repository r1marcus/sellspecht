# SPDX-License-Identifier: AGPL-3.0-or-later
"""Kanal-Protokoll. Jeder Versand läuft über einen Channel; in Tests über FakeChannel."""

from typing import Protocol


class ChannelError(RuntimeError):
    """Versand fehlgeschlagen (Status wird failed, nie erneut versucht)."""


class Checkpoint(ChannelError):
    """Plattform verlangt Sicherheitsprüfung/Captcha/Login – Kanal stoppt, Mensch muss selbst handeln."""


class Channel(Protocol):
    name: str
    max_per_day: int | None  # feste Obergrenze des Kanals, zusätzlich zum Profil-Limit

    def probe(self) -> tuple[bool, str]: ...

    def send(self, message: dict, person: dict) -> str:
        """Sendet genau einmal, gibt die externe ID zurück (E-Mail: Message-ID). Wirft bei Fehler."""
        ...


class FakeChannel:
    """Zeichnet Sendungen auf, statt zu senden."""

    def __init__(self, name: str = "email", ok: bool = True, reason: str = "fake bereit",
                 fail_with: Exception | None = None, max_per_day: int | None = None):
        self.name, self.ok, self.reason, self.fail_with, self.max_per_day = name, ok, reason, fail_with, max_per_day
        self.sent: list[tuple[dict, dict]] = []
        self.closed = False

    def probe(self) -> tuple[bool, str]:
        return self.ok, self.reason

    def send(self, message: dict, person: dict) -> str:
        if self.fail_with:
            raise self.fail_with
        self.sent.append((message, person))
        return f"<fake-{len(self.sent)}@{self.name}>"

    def close(self) -> None:
        self.closed = True
