# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio

import pytest

from sellspecht.mcp_server import tools as T

mcp_mod = pytest.importorskip("mcp")


@pytest.fixture
def seeded(store):
    cid, _ = store.upsert_company("Alpha GmbH", "alpha.de", source="t")
    store.update_company(cid, status="scored")
    store.save_score(cid, 70, 40, 55.0, {"fit": {}, "intent_contributions": []}, "v1")
    pid = store.add_person(cid, "Max", "t")
    mid = store.create_message(pid, "email", "first", "Hallo")
    store.set_message_status(mid, "pending_review")
    return cid


def names(server):
    from sellspecht.mcp_server.server import build_server  # noqa: F401
    return sorted(t.name for t in asyncio.run(server.list_tools()))


def test_default_is_read_only(store):
    from sellspecht.mcp_server.server import build_server
    assert names(build_server(store)) == sorted(T.READ_TOOLS)


def test_no_approve_or_send_tool_exists():
    assert not any(w in n for n in T.ALL_TOOLS for w in ("approve", "send", "freigeb", "senden"))


def test_write_tools_only_when_allowed(store):
    from sellspecht.mcp_server.server import build_server
    srv = build_server(store, T.READ_TOOLS + ("add_company",))
    assert "add_company" in names(srv) and "add_suppression" not in names(srv)


def test_unknown_tool_in_allowlist_rejected(store):
    from sellspecht.mcp_server.server import build_server
    with pytest.raises(T.ConfigError):
        build_server(store, ("approve_message",))


def test_call_through_sdk(store, seeded):
    from sellspecht.mcp_server.server import build_server
    srv = build_server(store)
    res = asyncio.run(srv.call_tool("top_prospects", {"limit": 5}))
    assert "Alpha GmbH" in str(res)


def test_disallowed_tool_not_callable(store):
    from sellspecht.mcp_server.server import build_server
    srv = build_server(store)
    res = None
    try:
        res = asyncio.run(srv.call_tool("add_company", {"name": "X", "website": "x.de"}))
    except Exception:  # noqa: BLE001 – SDK darf auch werfen
        pass
    assert res is None or getattr(res, "isError", getattr(res, "is_error", True))
    assert store.list_companies() == []


def test_allowlist_config(tmp_path):
    cfg = tmp_path / "mcp.yaml"
    cfg.write_text("tokens:\n  lese: {tools: [pipeline_status]}\n  schreib: {tools: [companies_search, add_company]}\n"
                   "  boese: {tools: [send_message]}\n")
    assert T.resolve_allowlist(None, None) == T.READ_TOOLS
    assert T.resolve_allowlist(str(cfg), "lese") == ("pipeline_status",)
    assert T.resolve_allowlist(str(cfg), "schreib") == ("companies_search", "add_company")
    for bad in ("boese", "fehlt"):
        with pytest.raises(T.ConfigError):
            T.resolve_allowlist(str(cfg), bad)
    with pytest.raises(T.ConfigError):
        T.resolve_allowlist(None, "lese")


def test_tools_behaviour(store, seeded):
    assert T.companies_search(store, "alp")[0]["name"] == "Alpha GmbH"
    assert T.companies_search(store, "zzz") == []
    assert T.top_prospects(store, 5, 60) == []
    d = T.company_detail(store, seeded)
    assert d["score"]["priority"] == 55.0 and d["people"][0]["messages"][0]["status"] == "pending_review"
    assert T.company_detail(store, "nix") == {"error": "Firma nicht gefunden"}
    st = T.pipeline_status(store)
    assert st["pending_review"] == 1 and st["companies_by_status"] == {"scored": 1}
    assert T.list_pending_review(store)[0]["body"] == "Hallo"
    assert len(T.companies_search(store, limit=10**6)) <= T.MAX_LIMIT


def test_add_company_and_suppression(store):
    r = T.add_company(store, "Neu GmbH", "https://www.neu.de/x")
    assert r["created"] and T.add_company(store, "Neu GmbH", "neu.de")["created"] is False
    assert "error" in T.add_company(store, "", "neu.de") and "error" in T.add_company(store, "X", "kein domain")
    assert T.add_suppression(store, "domain", "gesperrt.de", "Wunsch") == {"ok": True}
    assert "Sperrliste" in T.add_company(store, "G", "gesperrt.de")["error"]
    assert "error" in T.add_suppression(store, "email", "kaputt")
    assert "error" in T.add_suppression(store, "unbekannt", "x")
