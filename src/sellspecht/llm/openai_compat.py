# SPDX-License-Identifier: AGPL-3.0-or-later
"""Beliebiger OpenAI-kompatibler Endpunkt (LiteLLM, Ollama, vLLM, OpenAI, OpenRouter …)."""

import httpx

from sellspecht.llm.base import ThinkError, build_prompt, parse_json_answer


class OpenAICompatThinker:
    def __init__(self, base_url: str, model: str, api_key: str | None = None, timeout: int = 300):
        self.base_url, self.model, self.timeout = base_url.rstrip("/"), model, timeout
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    def think(self, prompt: str, schema: dict) -> dict:
        body = {"model": self.model, "messages": [{"role": "user", "content": build_prompt(prompt, schema)}],
                "response_format": {"type": "json_object"}, "temperature": 0}
        try:
            r = httpx.post(f"{self.base_url}/chat/completions", json=body, headers=self.headers, timeout=self.timeout)
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
            raise ThinkError(f"Modell-Endpunkt: {e}") from e
        return parse_json_answer(content or "")

    def preflight(self) -> tuple[bool, str]:
        try:
            r = httpx.get(f"{self.base_url}/models", headers=self.headers, timeout=10)
            return (r.status_code < 500, f"Endpunkt antwortet ({r.status_code})")
        except httpx.HTTPError as e:
            return False, f"Endpunkt nicht erreichbar: {e}"
