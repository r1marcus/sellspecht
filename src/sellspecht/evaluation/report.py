# SPDX-License-Identifier: AGPL-3.0-or-later
"""Urteil gegen aktuellen Score: Rangkorrelation, Precision@k, Drittel, Ausreißer, Hinweise aufs Profil.

Nur Auswertung – am Profil wird nichts automatisch geändert.
"""

from dataclasses import dataclass, field

from sellspecht.db.store import Store
from sellspecht.evaluation.labels import labels_for
from sellspecht.evaluation.metrics import average_ranks, precision_at_k, spearman, tercile_hit_rates
from sellspecht.export import _reason

KS = (10, 20)
MIN_GROUP = 3        # erst ab so vielen beurteilten Firmen je Profilzeile ein Hinweis
HINT_THRESHOLD = 0.25  # mittlere Abweichung der Rang-Perzentile (0–1)


@dataclass
class Report:
    source: str | None
    good_threshold: int
    n: int = 0
    without_score: int = 0
    spearman: float | None = None
    precision: dict[int, float | None] = field(default_factory=dict)
    terciles: list[float] = field(default_factory=list)
    deviations: list[dict] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)


def _groups(breakdown: dict) -> list[str]:
    keys = []
    for comp, entry in (breakdown.get("fit") or {}).items():
        if isinstance(entry, dict) and entry.get("row"):
            keys.append(f"{comp}/{entry['row']}")
    keys += [f"abzug {d['id']}" for d in (breakdown.get("fit") or {}).get("deductions", []) if d.get("id")]
    keys += [f"signal {c['code']}" for c in breakdown.get("intent_contributions", []) if c.get("code")]
    return keys


def _pct(ranks: list[float]) -> list[float]:
    n = len(ranks)
    return [(r - 1) / (n - 1) if n > 1 else 0.5 for r in ranks]


def evaluate(store: Store, source: str | None = None, good_threshold: int = 60) -> Report:
    rep = Report(source=source, good_threshold=good_threshold)
    pairs = []
    for lbl in labels_for(store, source):
        score = store.latest_score(lbl["company_id"]) if lbl["company_id"] else None
        if not score:
            rep.without_score += 1
            continue
        company = store.get_company(lbl["company_id"])
        pairs.append({"domain": lbl["domain"], "name": company["name"], "label": lbl["label"],
                      "priority": score["priority"], "breakdown": score["breakdown"] or {}})
    rep.n = len(pairs)
    if not pairs:
        return rep
    labels, prios = [p["label"] for p in pairs], [p["priority"] for p in pairs]
    rep.spearman = spearman(prios, labels)
    by_score = sorted(pairs, key=lambda p: -p["priority"])
    good = [p["label"] >= good_threshold for p in by_score]
    rep.precision = {k: precision_at_k(good, k) for k in KS}
    rep.terciles = tercile_hit_rates(good)

    for p, pl, pp in zip(pairs, _pct(average_ranks(labels)), _pct(average_ranks(prios))):
        p["diff"] = pl - pp  # > 0: Mensch findet die Firma besser als der Score
    for p in sorted(pairs, key=lambda p: -abs(p["diff"]))[:10]:
        rep.deviations.append({"name": p["name"], "domain": p["domain"], "label": p["label"],
                               "priority": p["priority"], "diff": round(p["diff"], 2),
                               "reason": _reason(p["breakdown"]) or "kein Breakdown"})

    groups: dict[str, list[float]] = {}
    for p in pairs:
        for key in _groups(p["breakdown"]):
            groups.setdefault(key, []).append(p["diff"])
    flagged = []
    for key, diffs in groups.items():
        mean = sum(diffs) / len(diffs)
        if len(diffs) >= MIN_GROUP and abs(mean) >= HINT_THRESHOLD:
            flagged.append((abs(mean), key, mean, len(diffs)))
    for _, key, mean, n in sorted(flagged, reverse=True):
        direction = ("unter dem Score – Punkte bzw. Gewicht evtl. zu hoch" if mean < 0
                     else "über dem Score – Punkte bzw. Gewicht evtl. zu niedrig")
        rep.hints.append(f"{key} (n={n}): Urteil im Schnitt deutlich {direction}")
    return rep


def _fmt(value: float | None, pct: bool = False) -> str:
    if value is None:
        return "– (zu wenige Daten)"
    return f"{value:.0%}" if pct else f"{value:+.2f}"


def format_report(rep: Report) -> str:
    head = f"Quelle: {rep.source or 'alle'} · gut = Urteil ≥ {rep.good_threshold}"
    if rep.n == 0:
        extra = f" ({rep.without_score} Urteile ohne bewertete Firma)" if rep.without_score else ""
        return f"{head}\nKeine Urteile mit aktuellem Score gefunden{extra}."
    lines = [head, f"Firmen mit Urteil und Score: {rep.n}"
             + (f" (ohne Score übersprungen: {rep.without_score})" if rep.without_score else ""),
             f"Spearman: {_fmt(rep.spearman)}  (1 = gleiche Reihenfolge, 0 = kein Zusammenhang)"]
    lines += [f"Precision@{k}: {_fmt(v, pct=True)}" for k, v in rep.precision.items()]
    if rep.terciles:
        lines.append("Trefferquote „gut“ je Drittel (oben/mitte/unten): "
                     + " / ".join(f"{v:.0%}" for v in rep.terciles))
    lines.append("")
    lines.append("Größte Abweichungen (Urteil vs. Score):")
    for d in rep.deviations:
        arrow = "Mensch höher" if d["diff"] > 0 else "Mensch niedriger"
        lines.append(f"  {d['name']} ({d['domain']}): Urteil {d['label']}, Priorität {d['priority']:g} "
                     f"– {arrow}; Score-Begründung: {d['reason']}")
    lines.append("")
    lines.append("Auffällige Profilzeilen (nur Hinweise, nichts wird automatisch geändert):")
    lines += [f"  {h}" for h in rep.hints] or ["  keine"]
    return "\n".join(lines)
