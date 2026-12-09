# SPDX-License-Identifier: AGPL-3.0-or-later
"""Modell-Schnittstelle: ein Aufruf rein, JSON raus. Keine Werkzeuge, keine Seiteneffekte."""

import json
import re
from typing import Protocol


class ThinkError(RuntimeError):
    """Modell nicht erreichbar oder Antwort unbrauchbar."""


class Thinker(Protocol):
    def think(self, prompt: str, schema: dict) -> dict: ...

    def preflight(self) -> tuple[bool, str]: ...


_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def parse_json_answer(text: str) -> dict:
    candidates = [text.strip()]
    m = _FENCE.search(text)
    if m:
        candidates.insert(0, m.group(1))
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start:end + 1])
    for cand in candidates:
        try:
            value = json.loads(cand)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(value, dict):
            return value
    raise ThinkError(f"Antwort ist kein JSON-Objekt: {text[:200]!r}")


def build_prompt(task: str, schema: dict) -> str:
    return (f"{task}\n\nAntworte ausschließlich mit einem JSON-Objekt nach diesem JSON-Schema, "
            f"ohne weiteren Text:\n{json.dumps(schema, ensure_ascii=False)}")


def make_thinker(settings) -> "Thinker":
    if settings.llm == "claude_cli":
        from sellspecht.llm.claude_cli import ClaudeCliThinker
        return ClaudeCliThinker(model=settings.llm_model)
    if settings.llm == "openai":
        from sellspecht.llm.openai_compat import OpenAICompatThinker
        if not settings.openai_base_url or not settings.llm_model:
            raise ValueError("SELLSPECHT_OPENAI_BASE_URL und SELLSPECHT_LLM_MODEL setzen")
        return OpenAICompatThinker(settings.openai_base_url, settings.llm_model, settings.openai_api_key)
    if settings.llm == "fake":
        from sellspecht.llm.fake import FakeThinker
        return FakeThinker(default={})
    raise ValueError(f"Unbekanntes Modell-Backend: {settings.llm}")
