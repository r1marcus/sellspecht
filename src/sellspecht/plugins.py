# SPDX-License-Identifier: AGPL-3.0-or-later
"""Erweiterungspunkte. Jedes Teilpaket `sellspecht/<paket>/register.py` kann anbieten:

- `register_actions(reg: Registry)`: Daemon-Aktionen und Health-Proben anmelden
- `register_cli(app: typer.Typer)`: eigene Befehle anhängen

So bauen Stufen parallel, ohne daemon.py oder cli.py anzufassen. Schwere Abhängigkeiten
(Playwright, FastAPI, MCP …) nur innerhalb der Funktionen importieren, nie auf Modulebene.
"""

import importlib
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass, field

import sellspecht


@dataclass(frozen=True)
class Action:
    """Eine Sprosse der Prioritätsleiter.

    rank: kleiner = näher am Ergebnis = kommt zuerst. Belegte Ränge (Lücken frei lassen):
      5 check_replies · 10 send · 20 qc · 25 write · 40 find_people · 45 verify_email ·
      50 score · 60 signals · 70 enrich · 90 discover
    requires: Namen von Health-Proben, die ok sein müssen (z. B. "llm", "search", "linkedin").
    has_work(ctx) -> bool: ohne Modell, billig (eine DB-Abfrage).
    run(ctx, deadline: float, record: Callable[[PhaseResult], None]) -> None:
      arbeitet einen Stapel ab, ruft record() pro Ergebnis, respektiert deadline (time.monotonic()),
      darf nie eine Ausnahme nach außen werfen, die den Zyklus abbricht (pro Element abfangen).
    """

    name: str
    rank: int
    requires: tuple[str, ...]
    has_work: Callable
    run: Callable


@dataclass
class Registry:
    actions: dict[str, Action] = field(default_factory=dict)
    probes: dict[str, Callable] = field(default_factory=dict)  # name -> fn(ctx) -> (ok, reason)

    def add_action(self, action: Action) -> None:
        if action.name in self.actions:
            raise ValueError(f"Aktion doppelt registriert: {action.name}")
        self.actions[action.name] = action

    def add_probe(self, name: str, fn: Callable) -> None:
        self.probes[name] = fn

    def ladder(self) -> list[Action]:
        return sorted(self.actions.values(), key=lambda a: (a.rank, a.name))


def _register_modules():
    for info in pkgutil.iter_modules(sellspecht.__path__):
        if not info.ispkg:
            continue
        try:
            yield importlib.import_module(f"sellspecht.{info.name}.register")
        except ModuleNotFoundError as e:
            if e.name != f"sellspecht.{info.name}.register":
                raise


def load_actions(reg: Registry) -> Registry:
    for mod in _register_modules():
        fn = getattr(mod, "register_actions", None)
        if fn:
            fn(reg)
    return reg


def load_cli(app) -> None:
    for mod in _register_modules():
        fn = getattr(mod, "register_cli", None)
        if fn:
            fn(app)
