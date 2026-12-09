# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stufe 6: Welche Signale und Fit-Zeilen hängen mit Erfolg zusammen? Nur ein Vorschlag, nie angewendet.

Erfolg (Ereignisse): Firma mit positiver Antwort oder Termin. Grundgesamtheit: Firmen, die kontaktiert
wurden (gesendete Nachricht oder Ereignis). Erfolg (Labels): menschliches Label >= LABEL_GOOD.
Lift = Rate mit Merkmal / Rate ohne Merkmal, jeweils Laplace-geglättet (+1 Erfolg, +2 Fälle).
Ein Merkmal zählt nur mit mindestens MIN_GROUP Firmen mit und ohne Merkmal.
"""

from dataclasses import dataclass, field

import yaml
from sqlalchemy import select

from sellspecht.db import schema as t
from sellspecht.db.store import Store
from sellspecht.profile.model import Profile

LABEL_GOOD = 70
MIN_GROUP = 5
LIFT_UP = 1.5
LIFT_DOWN = 1 / 1.5
SIGNAL_STEP = 0.1


@dataclass
class Case:
    company_id: str
    features: set[str]
    success: bool


@dataclass
class Proposal:
    path: str
    current: float
    proposed: float
    reason: str
    source: str  # events | labels
    n_with: int
    s_with: int
    n_without: int
    s_without: int
    lift: float


@dataclass
class LearnResult:
    status: str  # ok | zu_wenig_daten
    messages: list[str] = field(default_factory=list)
    proposals: list[Proposal] = field(default_factory=list)


def _features(store: Store, company_id: str) -> set[str]:
    feats = {f"signal:{o['signal_code']}" for o in store.observations_for(company_id)}
    score = store.latest_score(company_id)
    if score:
        for comp_id, entry in (score["breakdown"].get("fit") or {}).items():
            if isinstance(entry, dict) and entry.get("row"):
                feats.add(f"fit:{comp_id}:{entry['row']}")
    return feats


def event_cases(store: Store) -> tuple[list[Case], int]:
    """(Fälle, Anzahl Firmen mit Erfolg)"""
    with store.engine.connect() as c:
        sent = {r[0] for r in c.execute(
            select(t.people.c.company_id).join(t.messages, t.messages.c.person_id == t.people.c.person_id)
            .where(t.messages.c.workspace_id == store.ws, t.messages.c.status == "sent"))}
        evs = [r._mapping for r in c.execute(select(t.events).where(t.events.c.workspace_id == store.ws))]
    success = {e["company_id"] for e in evs if e["company_id"] and (
        e["kind"] == "meeting" or (e["kind"] == "reply" and e["sentiment"] == "positive"))}
    contacted = sent | {e["company_id"] for e in evs if e["company_id"] and e["kind"] != "auto_reply"} | success
    return [Case(cid, _features(store, cid), cid in success) for cid in sorted(contacted)], len(success)


def label_cases(store: Store) -> tuple[list[Case], int]:
    with store.engine.connect() as c:
        rows = c.execute(select(t.labels).where(t.labels.c.workspace_id == store.ws, t.labels.c.company_id.isnot(None))
                         .order_by(t.labels.c.created_at)).all()
    latest = {r._mapping["company_id"]: r._mapping["label"] for r in rows}  # jüngstes Label gewinnt
    cases = [Case(cid, _features(store, cid), lab >= LABEL_GOOD) for cid, lab in latest.items()]
    return cases, sum(c.success for c in cases)


def lift_table(cases: list[Case]) -> dict[str, dict]:
    out = {}
    all_feats = set().union(*(c.features for c in cases)) if cases else set()
    for f in sorted(all_feats):
        w = [c for c in cases if f in c.features]
        wo = [c for c in cases if f not in c.features]
        if len(w) < MIN_GROUP or len(wo) < MIN_GROUP:
            continue
        sw, swo = sum(c.success for c in w), sum(c.success for c in wo)
        lift = ((sw + 1) / (len(w) + 2)) / ((swo + 1) / (len(wo) + 2))
        out[f] = {"n_with": len(w), "s_with": sw, "n_without": len(wo), "s_without": swo, "lift": lift}
    return out


def _propose(profile: Profile, table: dict[str, dict], source: str) -> list[Proposal]:
    props: list[Proposal] = []
    for feat, row in table.items():
        lift = row["lift"]
        if LIFT_DOWN < lift < LIFT_UP:
            continue
        up = lift >= LIFT_UP
        kind, _, rest = feat.partition(":")
        if kind == "signal":
            spec = profile.signals.get(rest)
            if spec is None or spec.kind != "intent":
                continue
            new = round(min(1.0, spec.weight + SIGNAL_STEP) if up else max(0.0, spec.weight - SIGNAL_STEP), 2)
            path, cur = f"signals.{rest}.weight", spec.weight
        else:
            comp_id, _, row_id = rest.partition(":")
            comp = next((c for c in profile.fit.components if c.id == comp_id), None)
            r = comp.row(row_id) if comp else None
            if comp is None or r is None:
                continue
            step = max(1, round(0.1 * comp.max_points))
            new = r.points + step if up else max(0, r.points - step)
            path, cur = f"fit.components.{comp_id}.rows.{row_id}.points", r.points
        if new == cur:
            continue
        reason = (f"{row['s_with']} von {row['n_with']} Firmen mit Merkmal erfolgreich, "
                  f"{row['s_without']} von {row['n_without']} ohne (Lift {lift:.2f}, Laplace-geglättet)")
        props.append(Proposal(path, cur, new, reason, source, row["n_with"], row["s_with"], row["n_without"],
                              row["s_without"], round(lift, 2)))
    return props


def learn(store: Store, profile: Profile, min_events: int = 20) -> LearnResult:
    result = LearnResult("zu_wenig_daten")
    by_source: dict[str, list[Proposal]] = {}

    cases, successes = event_cases(store)
    if successes < min_events:
        result.messages.append(f"Ereignisse: zu wenig Daten ({successes} Firmen mit positiver Antwort oder Termin, "
                               f"mindestens {min_events} nötig; {len(cases)} kontaktierte Firmen)")
    else:
        by_source["events"] = _propose(profile, lift_table(cases), "events")

    lcases, good = label_cases(store)
    if len(lcases) < min_events or good < MIN_GROUP or len(lcases) - good < MIN_GROUP:
        result.messages.append(f"Labels: zu wenig Daten ({len(lcases)} bewertete Firmen, davon {good} mit Label ≥ "
                               f"{LABEL_GOOD}; mindestens {min_events} Firmen und je {MIN_GROUP} gute und schlechte)")
    else:
        by_source["labels"] = _propose(profile, lift_table(lcases), "labels")

    if not by_source:
        return result
    result.status = "ok"
    merged: dict[str, Proposal] = {}
    conflicts: set[str] = set()
    for source in ("events", "labels"):
        for p in by_source.get(source, []):
            if p.path in merged:
                other = merged[p.path]
                if (other.proposed > other.current) != (p.proposed > p.current):
                    conflicts.add(p.path)
                else:
                    other.reason += f"; zusätzlich {p.source}: {p.reason}"
                    other.source += f"+{p.source}"
            else:
                merged[p.path] = p
    for path in conflicts:
        del merged[path]
        result.messages.append(f"{path}: Ereignisse und Labels widersprechen sich – keine Änderung vorgeschlagen")
    result.proposals = sorted(merged.values(), key=lambda p: -abs(p.lift - 1))
    if not result.proposals:
        result.messages.append("Keine Merkmale mit klarem Zusammenhang (Lift ≥ 1,5 oder ≤ 0,67) gefunden")
    return result


def render_yaml(result: LearnResult, profile_version: str) -> str:
    head = (f"# VORSCHLAG zu Profil {profile_version} – wird nie automatisch angewendet.\n"
            "# Änderungen von Hand ins Profil übernehmen und danach neu bewerten. Zusammenhang ist keine Ursache.\n")
    if result.status != "ok":
        return head + yaml.safe_dump({"status": "zu wenig Daten", "hinweise": result.messages},
                                     allow_unicode=True, sort_keys=False)
    doc = {"status": "ok", "hinweise": result.messages,
           "aenderungen": [{"pfad": p.path, "von": p.current, "nach": p.proposed, "begruendung": p.reason,
                            "quelle": p.source, "lift": p.lift,
                            "stichprobe": {"mit": p.n_with, "erfolge_mit": p.s_with, "ohne": p.n_without,
                                           "erfolge_ohne": p.s_without}} for p in result.proposals]}
    return head + yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)
