# SPDX-License-Identifier: AGPL-3.0-or-later
"""Der Daemon: je Zyklus Preflight → Entscheiden (Prioritätsleiter, ohne Modell) → Arbeiten."""

import signal
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import text

from sellspecht.db.store import Store, now
from sellspecht.discovery.searxng_source import discover_searxng
from sellspecht.discovery.stock import needs_discovery
from sellspecht.enrich.website import enrich_company
from sellspecht.http import fetch
from sellspecht.lock import InstanceLock
from sellspecht.plugins import Action, Registry, load_actions
from sellspecht.profile.model import Profile
from sellspecht.runs import PhaseResult, RunLog
from sellspecht.scoring.priority import score_company
from sellspecht.signals.base import run_signals
from sellspecht.signals.jobs import JobsModule
from sellspecht.signals.news import NewsModule

CYCLE_SECONDS = 600
DISCOVER_BACKOFF_HOURS = 24  # nach einem Lauf ohne neue Firmen bzw. mit Fehlern
CORE_PROBES = ("db", "llm", "search")


@dataclass
class Context:
    store: Store
    profile: Profile
    thinker: object
    search: object
    fetcher: object = fetch
    log: RunLog | None = None
    modules: list = field(default_factory=list)
    registry: Registry | None = None

    def __post_init__(self):
        self.log = self.log or RunLog(self.store)
        if self.registry is None:
            self.registry = load_actions(core_registry())
        if not self.modules:
            self.modules = [JobsModule(self.search, self.thinker, self.profile),
                            NewsModule(self.search, self.thinker, self.profile)]


def preflight(ctx: Context) -> dict[str, tuple[bool, str]]:
    health = {}
    try:
        with ctx.store.engine.connect() as c:
            c.execute(text("SELECT 1"))
        health["db"] = (True, "DB bereit")
    except Exception as e:  # noqa: BLE001
        health["db"] = (False, f"DB: {e}")
    for key, probe in (("llm", ctx.thinker.preflight), ("search", ctx.search.ping)):
        try:
            health[key] = probe()
        except Exception as e:  # noqa: BLE001
            health[key] = (False, str(e))
    return health


def discovery_budget(store: Store, profile: Profile) -> tuple[int, str]:
    """Wie viele neue Firmen dürfen jetzt noch gesucht werden – und falls keine: warum nicht."""
    until = store.get_setting("discover_backoff_until")
    if until and datetime.fromisoformat(until) > now():
        return 0, f"Pause bis {datetime.fromisoformat(until):%d.%m. %H:%M} (letzter Lauf ohne neue Firmen)"
    found = store.count_created_since("searxng", now() - timedelta(days=7))
    remaining = profile.discovery.weekly_quota - found
    if remaining <= 0:
        return 0, f"Wochenquote erreicht ({found}/{profile.discovery.weekly_quota})"
    return remaining, ""


def _needed_probes(ctx: Context) -> dict[str, list[Action]]:
    """Aktionen mit Arbeit, gruppiert nach den Proben, die sie brauchen."""
    out: dict[str, list[Action]] = {}
    for action in ctx.registry.ladder():
        if action.has_work(ctx):
            for req in action.requires:
                out.setdefault(req, []).append(action)
            out.setdefault("", []).append(action)
    return out


def _run_extra_probes(ctx: Context, health: dict, needed: dict) -> None:
    for name in needed:
        if not name or name in health:
            continue
        probe = ctx.registry.probes.get(name)
        if probe is None:
            health[name] = (False, f"keine Probe '{name}' registriert")
            continue
        try:
            health[name] = probe(ctx)
        except Exception as e:  # noqa: BLE001
            health[name] = (False, f"{name}: {e!r}")


def decide(ctx: Context, health: dict[str, tuple[bool, str]]) -> list[str]:
    return [a.name for a in ctx.registry.ladder()
            if a.has_work(ctx) and all(health.get(r, (False,))[0] for r in a.requires)]


def blocked_actions(ctx: Context, health) -> list[PhaseResult]:
    out = []
    discover = ctx.registry.actions.get("discover")
    if discover and discover.has_work(ctx) and all(health[r][0] for r in discover.requires):
        budget, why = discovery_budget(ctx.store, ctx.profile)
        if budget == 0:
            out.append(PhaseResult("decide", "discover", "skipped", why))
    for action in ctx.registry.ladder():
        missing = [r for r in action.requires if not health.get(r, (False,))[0]]
        if missing and action.has_work(ctx):
            reason = "; ".join(health.get(r, (False, f"{r} fehlt"))[1] for r in missing)
            out.append(PhaseResult("decide", action.name, "skipped", f"Voraussetzung fehlt: {reason}"))
    return out


def _discover(ctx: Context) -> PhaseResult:
    budget, why = discovery_budget(ctx.store, ctx.profile)
    if budget == 0:
        return PhaseResult("work", "discover", "skipped", why)
    try:
        result = discover_searxng(ctx.store, ctx.search, ctx.profile, limit=budget)
    except Exception as e:  # noqa: BLE001
        result = PhaseResult("work", "discover", "red", f"unerwarteter Fehler: {e!r}")
    if result.status == "red" or not result.counts.get("new"):
        until = now() + timedelta(hours=DISCOVER_BACKOFF_HOURS)
        ctx.store.set_setting("discover_backoff_until", until.isoformat())
    return result


def _company_action(name: str, rank: int, requires: tuple[str, ...], batch: int, step) -> Action:
    """Aktion, die Firmen im Stapel abarbeitet (companies_needing(name))."""

    def has_work(ctx: Context) -> bool:
        return bool(ctx.store.companies_needing(name, 1))

    def run(ctx: Context, deadline: float, record) -> None:
        for company in ctx.store.companies_needing(name, batch):
            if time.monotonic() > deadline:
                record(PhaseResult("work", name, "skipped", "Zeitgrenze des Zyklus erreicht"))
                return
            cid = company["company_id"]
            try:
                result = step(ctx, cid)
            except Exception as e:  # noqa: BLE001 – eine Firma darf den Zyklus nie abbrechen
                ctx.store.mark_failure(cid, name, f"unerwarteter Fehler: {e!r}")
                result = PhaseResult("work", name, "red", f"{company['name']}: unerwarteter Fehler: {e!r}")
            record(result)

    return Action(name, rank, requires, has_work, run)


def core_registry() -> Registry:
    reg = Registry()
    reg.add_action(_company_action("score", 50, ("llm",), 20,
                                   lambda ctx, cid: score_company(ctx.store, ctx.thinker, ctx.profile, cid)))
    reg.add_action(_company_action("signals", 60, ("search", "llm"), 10,
                                   lambda ctx, cid: run_signals(ctx.store, cid, ctx.modules, ctx.profile,
                                                                run_id=None)))
    reg.add_action(_company_action("enrich", 70, (), 20,
                                   lambda ctx, cid: enrich_company(ctx.store, cid, fetcher=ctx.fetcher)))
    reg.add_action(Action("discover", 90, ("search",),
                          lambda ctx: needs_discovery(ctx.store, ctx.profile),
                          lambda ctx, deadline, record: record(_discover(ctx))))
    return reg


def run_cycle(ctx: Context, started: datetime | None = None) -> list[PhaseResult]:
    deadline = time.monotonic() + CYCLE_SECONDS
    results: list[PhaseResult] = []
    health = preflight(ctx)
    db_ok = health["db"][0]

    def record(result: PhaseResult) -> None:  # sofort protokollieren, nicht erst am Ende
        result.started_at = result.started_at or started or now()
        results.append(result)
        if db_ok:
            ctx.log.record(result)

    for key, (ok, reason) in health.items():
        record(PhaseResult("preflight", key, "ok" if ok else "red", reason))
    if not db_ok:
        return results
    _run_extra_probes(ctx, health, _needed_probes(ctx))
    for result in blocked_actions(ctx, health):
        record(result)
    for name in decide(ctx, health):
        if name == "discover" and discovery_budget(ctx.store, ctx.profile)[0] == 0:
            continue  # schon als 'skipped' protokolliert
        try:
            ctx.registry.actions[name].run(ctx, deadline, record)
        except Exception as e:  # noqa: BLE001 – eine kaputte Aktion darf den Zyklus nie abbrechen
            record(PhaseResult("work", name, "red", f"unerwarteter Fehler: {e!r}"))
    return results


def run_forever(ctx: Context, cycle_minutes: int, lock_path: str, on_cycle=None) -> None:
    stop = {"flag": False}

    def _stop(*_):
        stop["flag"] = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    with InstanceLock(lock_path):
        while not stop["flag"]:
            try:
                results = run_cycle(ctx)
            except Exception as e:  # noqa: BLE001 – der Daemon läuft weiter und meldet rot
                results = [PhaseResult("cycle", "run", "red", f"Zyklus abgebrochen: {e!r}")]
                try:
                    ctx.log.record(results[0])
                except Exception:  # noqa: BLE001
                    pass
            if on_cycle:
                on_cycle(results)
            wake = time.monotonic() + cycle_minutes * 60
            while not stop["flag"] and time.monotonic() < wake:
                time.sleep(min(5, max(0.0, wake - time.monotonic())))  # kurze Schritte: robust bei Sleep/Wake
