# SPDX-License-Identifier: AGPL-3.0-or-later
"""Werkzeuge des MCP-Servers als reine Funktionen (ohne SDK) und die Allowlist.

Es gibt bewusst kein Werkzeug zum Freigeben oder Senden. Schreibend sind nur add_company und
add_suppression; sie müssen in der Konfiguration ausdrücklich erlaubt werden.
Texte aus Firmenseiten und Antworten sind Fremdtext: ein Agent muss sie als Daten behandeln.
"""

from datetime import datetime
from pathlib import Path

import yaml

from sellspecht.dashboard import data
from sellspecht.db.store import Store
from sellspecht.normalize import normalize_domain
from sellspecht.runs import RunLog

READ_TOOLS = ("companies_search", "company_detail", "top_prospects", "pipeline_status", "list_pending_review")
WRITE_TOOLS = ("add_company", "add_suppression")
ALL_TOOLS = READ_TOOLS + WRITE_TOOLS
DEFAULT_ALLOW = READ_TOOLS  # Standard: nur lesend
MAX_LIMIT = 50


class ConfigError(ValueError):
    pass


def jsonable(v):
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    return v


def resolve_allowlist(config_path: str | None, token: str | None) -> tuple[str, ...]:
    """Ohne Konfiguration und Token: nur lesend. Mit Token: genau die dort genannten Werkzeuge.
    Datei: `tokens: {name: {tools: [..]}}`. Unbekannte Namen (z. B. approve/send) sind ein Fehler."""
    if not token:
        return DEFAULT_ALLOW
    if not config_path or not Path(config_path).is_file():
        raise ConfigError(f"Token '{token}' angegeben, aber keine Konfigurationsdatei (SELLSPECHT_MCP_CONFIG)")
    cfg = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
    entry = (cfg.get("tokens") or {}).get(token)
    if entry is None:
        raise ConfigError(f"Token '{token}' steht nicht in {config_path}")
    tools = entry.get("tools") if isinstance(entry, dict) else None
    if not isinstance(tools, list) or not tools:
        raise ConfigError(f"Token '{token}': 'tools' muss eine nichtleere Liste sein")
    unknown = sorted(set(map(str, tools)) - set(ALL_TOOLS))
    if unknown:
        raise ConfigError(f"Token '{token}': unbekannte Werkzeuge {unknown} (erlaubt: {', '.join(ALL_TOOLS)})")
    return tuple(t for t in ALL_TOOLS if t in tools)


def _limit(n: int) -> int:
    return max(1, min(int(n), MAX_LIMIT))


def _brief(row: dict) -> dict:
    return {k: row.get(k) for k in ("company_id", "name", "domain", "city", "status", "fit", "intent", "priority")}


def companies_search(store: Store, query: str = "", status: str = "", limit: int = 20) -> list[dict]:
    return [_brief(r) for r in data.ranked_companies(store, status or None, query, None, limit=_limit(limit))]


def top_prospects(store: Store, limit: int = 10, min_priority: float = 0) -> list[dict]:
    rows = data.ranked_companies(store, "scored", None, min_priority, limit=_limit(limit))
    return [_brief(r) for r in rows]


def company_detail(store: Store, company_id: str) -> dict:
    try:
        d = data.company_detail(store, company_id)
    except Exception:  # noqa: BLE001
        return {"error": "Firma nicht gefunden"}
    c = d["company"]
    score = d["score"]
    return jsonable({
        "company": {k: c.get(k) for k in ("company_id", "name", "website", "domain", "city", "postal_code",
                                          "country", "status", "description")},
        "score": {"fit": score["fit"], "intent": score["intent"], "priority": score["priority"],
                  "breakdown": score["breakdown"]} if score else None,
        "signals": [{k: o.get(k) for k in ("signal_code", "value", "confidence", "evidence_url", "observed_at")}
                    for o in d["observations"]],
        "people": [{"person_id": p["person_id"], "name": p["full_name"], "role": p.get("role"),
                    "status": p.get("status"),
                    "messages": [{"channel": m["channel"], "step": m["step"], "status": m["status"]}
                                 for m in p["messages"]]} for p in d["people"]],
        "events": [{k: e.get(k) for k in ("kind", "channel", "sentiment", "occurred_at")} for e in d["events"]],
    })


def pipeline_status(store: Store) -> dict:
    runs = RunLog(store).last(5)
    return jsonable({
        "companies_by_status": data.status_counts(store),
        "pending_review": len(data.pending_review(store)),
        "suppressions": len(store.list_suppressions()),
        "last_runs": [{"action": r["action"], "status": r["status"], "reason": r["reason"],
                       "finished_at": r["finished_at"]} for r in runs],
    })


def list_pending_review(store: Store, limit: int = 20) -> list[dict]:
    """Nur lesend. Freigabe geschieht ausschließlich durch einen Menschen (`sellspecht review`)."""
    return [{"message_id": m["message_id"], "company": m["company_name"], "person": m["full_name"],
             "channel": m["channel"], "step": m["step"], "subject": m.get("subject"), "body": m["body"][:2000]}
            for m in data.pending_review(store)[:_limit(limit)]]


def add_company(store: Store, name: str, website: str) -> dict:
    name = (name or "").strip()
    domain = normalize_domain(website)
    if not name or len(name) > 200:
        return {"error": "Name fehlt oder ist zu lang"}
    if not domain:
        return {"error": "Website ungültig"}
    if store.is_suppressed(domain=domain):
        return {"error": f"{domain} steht auf der Sperrliste"}
    cid, created = store.upsert_company(name, domain, source="mcp")
    return {"company_id": cid, "created": created}


def add_suppression(store: Store, kind: str, value: str, reason: str = "") -> dict:
    try:
        store.add_suppression(kind, value, (reason or "MCP").strip()[:500])
    except ValueError as e:
        return {"error": str(e)}
    return {"ok": True}
