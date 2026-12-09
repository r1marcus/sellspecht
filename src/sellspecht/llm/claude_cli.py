# SPDX-License-Identifier: AGPL-3.0-or-later
"""Claude Code CLI als isoliertes, werkzeugloses Denkwerkzeug (läuft über das Claude-Abo)."""

import json
import os
import subprocess
import tempfile

from sellspecht.llm.base import ThinkError, build_prompt, parse_json_answer

REQUIRED_FLAGS = ("--output-format", "--tools", "--strict-mcp-config", "--safe-mode", "--setting-sources",
                  "--disable-slash-commands", "--no-session-persistence")
_ENV_DROP = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_ENTRYPOINT", "CLAUDECODE")


class ClaudeCliThinker:
    def __init__(self, model: str | None = None, timeout: int = 300, binary: str = "claude"):
        self.model, self.timeout, self.binary = model, timeout, binary

    def _args(self) -> list[str]:
        args = [self.binary, "-p", "--output-format", "json", "--tools", "", "--strict-mcp-config", "--safe-mode",
                "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence"]
        if self.model:
            args += ["--model", self.model]
        return args

    def think(self, prompt: str, schema: dict) -> dict:
        env = {k: v for k, v in os.environ.items() if k not in _ENV_DROP}
        with tempfile.TemporaryDirectory(prefix="sellspecht-llm-") as tmp:
            try:
                proc = subprocess.run(self._args(), input=build_prompt(prompt, schema), capture_output=True,
                                      text=True, timeout=self.timeout, cwd=tmp, env=env)
            except (OSError, subprocess.TimeoutExpired) as e:
                raise ThinkError(f"claude-Aufruf fehlgeschlagen: {e}") from e
        if proc.returncode != 0:
            raise ThinkError(f"claude Exit {proc.returncode}: {proc.stderr[-300:]}")
        try:
            envelope = json.loads(proc.stdout)
        except json.JSONDecodeError as e:
            raise ThinkError(f"claude-Ausgabe kein JSON: {proc.stdout[:200]!r}") from e
        if not isinstance(envelope, dict):
            raise ThinkError(f"claude-Ausgabe unerwartet: {proc.stdout[:200]!r}")
        if envelope.get("is_error"):
            raise ThinkError(f"claude meldet Fehler: {str(envelope.get('result'))[:300]}")
        return parse_json_answer(str(envelope.get("result", "")))

    def preflight(self) -> tuple[bool, str]:
        try:
            proc = subprocess.run([self.binary, "--help"], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            return False, f"claude nicht aufrufbar: {e}"
        missing = [f for f in REQUIRED_FLAGS if f not in proc.stdout]
        if missing:
            return False, f"Flag fehlt: {', '.join(missing)} – Isolation nicht möglich, Lauf pausiert"
        return True, "claude bereit"
