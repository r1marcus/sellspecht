# SPDX-License-Identifier: AGPL-3.0-or-later
"""Test-Modell mit vorgegebenen Antworten."""

from sellspecht.llm.base import ThinkError


class FakeThinker:
    def __init__(self, responses: list[dict | str] | None = None, default: dict | None = None):
        self.responses = list(responses or [])
        self.default = default
        self.prompts: list[str] = []

    def think(self, prompt: str, schema: dict) -> dict:
        self.prompts.append(prompt)
        if self.responses:
            value = self.responses.pop(0)
        elif self.default is not None:
            value = self.default
        else:
            raise ThinkError("FakeThinker: keine Antwort mehr")
        if callable(value):
            value = value(prompt)
        if not isinstance(value, dict):
            raise ThinkError(f"ungültige Antwort: {value!r}")
        return value

    def preflight(self) -> tuple[bool, str]:
        return True, "fake"
