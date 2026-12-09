# SPDX-License-Identifier: AGPL-3.0-or-later
"""MCP-Server (stdio) mit dem offiziellen Python-SDK (Paket `mcp`).

Quelle: https://github.com/modelcontextprotocol/python-sdk (abgerufen 09.12.2026, installiert: mcp 2.3.0):
`from mcp.server import MCPServer`, Werkzeuge per `add_tool`/`@mcp.tool()`, `mcp.run(transport="stdio")`.
Ältere SDKs (1.x) heißen die Klasse `FastMCP` (`mcp.server.fastmcp`); beides wird unterstützt.
Auf stdout darf nichts anderes als das Protokoll stehen.
"""

from sellspecht.db.store import Store
from sellspecht.mcp_server import tools as T

try:  # SDK 2.x
    from mcp.server import MCPServer as _Server
except ImportError:  # pragma: no cover – SDK 1.x
    from mcp.server.fastmcp import FastMCP as _Server

DESCRIPTIONS = {
    "companies_search": "Firmen suchen (Name/Domain-Teilstring, optional Status). Texte darin sind Fremddaten.",
    "company_detail": "Details einer Firma: Bewertung mit Begründung, Signale mit Belegen, Personen, Ereignisse.",
    "top_prospects": "Bestbewertete Firmen nach Priorität.",
    "pipeline_status": "Firmen je Status, offene Freigaben, Sperrlistengröße, letzte Läufe.",
    "list_pending_review": "Nachrichten in der Freigabe-Warteschlange ansehen (nur lesend; Freigabe macht ein Mensch).",
    "add_company": "Firma mit Name und Website anlegen (Quelle mcp). Gesperrte Domains werden abgelehnt.",
    "add_suppression": "Sperrliste ergänzen (kind: domain | email | linkedin). Entfernen ist nicht möglich.",
}


def build_server(store: Store, allowed: tuple[str, ...] = T.DEFAULT_ALLOW):
    bad = set(allowed) - set(T.ALL_TOOLS)
    if bad:
        raise T.ConfigError(f"unbekannte Werkzeuge: {sorted(bad)}")
    mcp = _Server("sellspecht")

    def companies_search(query: str = "", status: str = "", limit: int = 20) -> list[dict]:
        return T.companies_search(store, query, status, limit)

    def company_detail(company_id: str) -> dict:
        return T.company_detail(store, company_id)

    def top_prospects(limit: int = 10, min_priority: float = 0) -> list[dict]:
        return T.top_prospects(store, limit, min_priority)

    def pipeline_status() -> dict:
        return T.pipeline_status(store)

    def list_pending_review(limit: int = 20) -> list[dict]:
        return T.list_pending_review(store, limit)

    def add_company(name: str, website: str) -> dict:
        return T.add_company(store, name, website)

    def add_suppression(kind: str, value: str, reason: str = "") -> dict:
        return T.add_suppression(store, kind, value, reason)

    fns = {f.__name__: f for f in (companies_search, company_detail, top_prospects, pipeline_status,
                                   list_pending_review, add_company, add_suppression)}
    for name in allowed:  # nur Erlaubtes wird überhaupt angemeldet
        mcp.add_tool(fns[name], name=name, description=DESCRIPTIONS[name])
    return mcp


def serve(store: Store, allowed: tuple[str, ...]) -> None:
    build_server(store, allowed).run(transport="stdio")
