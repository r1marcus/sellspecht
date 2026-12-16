# SPDX-License-Identifier: AGPL-3.0-or-later
"""Kommandozeile."""

import typer

from pathlib import Path

from sellspecht import __version__
from sellspecht.config import Settings
from sellspecht.db.store import Store, make_engine
from sellspecht.profile.loader import ProfileError
from sellspecht.profile.loader import load_profile as _load_profile

app = typer.Typer(no_args_is_help=True, help="Sellspecht – Firmen finden, bewerten, ansprechen.")


@app.command()
def version() -> None:
    """Version anzeigen."""
    typer.echo(f"sellspecht {__version__}")


@app.callback()
def main() -> None:
    """Sellspecht."""


def load_profile(path: str):
    try:
        return _load_profile(path)
    except ProfileError as e:
        typer.echo(f"✗ Profil ungültig oder nicht gefunden – {e}\n  Pfad über SELLSPECHT_PROFILE_PATH setzen.")
        raise typer.Exit(1) from None


def _store(settings: Settings) -> Store:
    if settings.db_url.startswith("sqlite:///"):
        Path(settings.db_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    return Store(make_engine(settings.db_url), settings.workspace)


@app.command()
def init() -> None:
    """Datenbank anlegen bzw. aktualisieren."""
    settings = Settings()
    store = _store(settings)
    store.init_schema()
    profile = load_profile(settings.profile_path)
    store.register_signal_codes({code: spec.description for code, spec in profile.signals.items()})
    typer.echo(f"Profil {profile.name} ({profile.version}): {len(profile.signals)} Signale registriert")
    typer.echo(f"Datenbank bereit: {settings.db_url} (Workspace {settings.workspace})")


def _report(result) -> None:
    mark = {"ok": "✓", "skipped": "–", "red": "✗"}[result.status]
    typer.echo(f"{mark} {result.action}: {result.reason} {result.counts or ''}".rstrip())


@app.command("import-csv")
def import_csv_cmd(path: Path) -> None:
    """Firmenliste aus CSV importieren (Spalten werden erkannt: Firma, Website, PLZ, Ort)."""
    from sellspecht.discovery.csv_import import import_csv
    from sellspecht.runs import RunLog

    store = _store(Settings())
    result = import_csv(store, path)
    RunLog(store).record(result)
    _report(result)


@app.command()
def discover(limit: int = typer.Option(50, help="max. neue Firmen")) -> None:
    """Neue Firmen über die Websuche (SearXNG) finden – Suchanfragen aus dem Profil."""
    from sellspecht.discovery.searxng_source import discover_searxng
    from sellspecht.runs import RunLog

    settings = Settings()
    store = _store(settings)
    search = _search(settings, load_profile(settings.profile_path).language)
    ok, reason = search.ping()
    if not ok:
        typer.echo(f"✗ {reason}")
        raise typer.Exit(1)
    result = discover_searxng(store, search, load_profile(settings.profile_path), limit=limit)
    RunLog(store).record(result)
    _report(result)


def _search(settings: Settings, language: str = "de"):
    from sellspecht.signals.search import make_search
    try:
        return make_search(settings, language)
    except ValueError as e:
        typer.echo(f"✗ {e}")
        raise typer.Exit(1) from None


def _context(settings: Settings):
    from sellspecht.daemon import Context
    from sellspecht.llm.base import make_thinker

    store = _store(settings)
    store.init_schema()
    profile = load_profile(settings.profile_path)
    store.register_signal_codes({code: spec.description for code, spec in profile.signals.items()})
    return Context(store=store, profile=profile, thinker=make_thinker(settings),
                   search=_search(settings, profile.language))


@app.command()
def run(once: bool = typer.Option(False, "--once", help="nur einen Zyklus ausführen")) -> None:
    """Daemon starten: findet, liest, sammelt Signale und bewertet – Zyklus für Zyklus."""
    from sellspecht.daemon import run_cycle, run_forever
    from sellspecht.lock import AlreadyRunning

    settings = Settings()
    ctx = _context(settings)

    def show(results):
        for r in results:
            _report(r)

    if once:
        show(run_cycle(ctx))
        return
    try:
        run_forever(ctx, settings.cycle_minutes, settings.lock_path, on_cycle=show)
    except AlreadyRunning as e:
        typer.echo(f"✗ {e}")
        raise typer.Exit(1)


@app.command()
def status() -> None:
    """Letzte Läufe (ok / übersprungen / rot), Firmen je Status, Vorrat."""
    from collections import Counter

    from sellspecht.discovery.stock import stock_days
    from sellspecht.runs import RunLog

    settings = Settings()
    store = _store(settings)
    profile = load_profile(settings.profile_path)
    counts = Counter(c["status"] for c in store.list_companies())
    typer.echo("Firmen: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "keine"))
    typer.echo(f"Vorrat: {stock_days(store, profile):.1f} Tage (Ziel ≥ {profile.discovery.min_stock_days:g})")
    typer.echo("Letzte Läufe:")
    for r in RunLog(store).last(15):
        mark = {"ok": "✓", "skipped": "–", "red": "✗"}[r["status"]]
        typer.echo(f"  {mark} {r['finished_at']:%d.%m. %H:%M} {r['phase']}/{r['action']}: {r['reason']}")


@app.command("export")
def export_cmd(path: Path, as_json: bool = typer.Option(False, "--json"),
               min_priority: float = typer.Option(0, "--min-priority")) -> None:
    """Bewertete Firmen nach Priorität exportieren (CSV mit ; für Excel, oder JSON)."""
    from sellspecht.export import export

    n = export(_store(Settings()), path, "json" if as_json else "csv", min_priority)
    typer.echo(f"✓ {n} Firmen nach {path} exportiert")


ENV_TEMPLATE = """# Sellspecht – lokale Einstellungen (von `sellspecht setup` erzeugt)
SELLSPECHT_PROFILE_PATH=profiles/mein-profil.yaml
SELLSPECHT_DB_URL=sqlite:///data/sellspecht.db
# Websuche: serper (Google-Ergebnisse, empfohlen) | brave | searxng (kostenlos, lokal, aber oft gesperrt)
SELLSPECHT_SEARCH=searxng
# SELLSPECHT_SEARCH_API_KEY=
SELLSPECHT_SEARXNG_URL=http://127.0.0.1:8888
# claude_cli = dein Claude-Abo über die Claude Code CLI; openai = OpenAI-kompatibler Endpunkt (z. B. Ollama)
SELLSPECHT_LLM=claude_cli
# Geheimnis für die lokale Suchmaschine (docker compose liest es aus dieser Datei)
SEARXNG_SECRET={secret}
"""


@app.command()
def setup() -> None:
    """Einfachmodus: .env und eigenes Profil anlegen (überschreibt nie etwas)."""
    import secrets
    import shutil

    env = Path(".env")
    if env.exists():
        typer.echo("– .env existiert bereits und bleibt unverändert")
    else:
        env.write_text(ENV_TEMPLATE.format(secret=secrets.token_hex(32)), encoding="utf-8")
        typer.echo("✓ .env angelegt")
    mine, example = Path("profiles/mein-profil.yaml"), Path("profiles/beispiel.yaml")
    if mine.exists():
        typer.echo(f"– {mine} existiert bereits und bleibt unverändert")
    else:
        if not example.exists():  # außerhalb des Repos (pip/uvx): Vorlage aus dem Paket
            from importlib.resources import files

            example.parent.mkdir(parents=True, exist_ok=True)
            example.write_text(files("sellspecht.profile").joinpath("beispiel.yaml").read_text("utf-8"),
                               encoding="utf-8")
        shutil.copyfile(example, mine)
        typer.echo(f"✓ {mine} aus dem Beispiel angelegt – jetzt an Ihr Angebot anpassen")
    typer.echo("Weiter: docker compose up -d  →  uv run sellspecht doctor")


@app.command()
def doctor(as_json: bool = typer.Option(False, "--json", help="maschinenlesbar für Agenten")) -> None:
    """Einrichtung prüfen: Profil, Datenbank, Suche, Sprachmodell. Exit 1, wenn etwas rot ist."""
    from sellspecht.llm.base import make_thinker
    from sellspecht.signals.search import make_search

    settings = Settings()
    checks: list[tuple[str, bool, str, str]] = []

    profile = None
    try:
        profile = _load_profile(settings.profile_path)
        checks.append(("Profil", True, f"{profile.name} ({settings.profile_path})", ""))
    except ProfileError as e:
        checks.append(("Profil", False, str(e), "Profil-YAML korrigieren (Vorlage: profiles/beispiel.yaml)"))

    try:
        _store(settings).init_schema()
        checks.append(("Datenbank", True, settings.db_url, ""))
    except Exception as e:  # noqa: BLE001 – Diagnose soll jeden Fehler zeigen
        checks.append(("Datenbank", False, f"{type(e).__name__}: {e}", "SELLSPECHT_DB_URL prüfen"))

    try:
        ok, reason = make_search(settings).ping(live=True)
    except ValueError as e:
        ok, reason = False, str(e)
    fix = ("Lokale Suche starten: docker compose up -d (Docker Desktop muss laufen)" if settings.search == "searxng"
           else "SELLSPECHT_SEARCH_API_KEY prüfen (Schlüssel gültig? Guthaben?)")
    checks.append(("Suche", ok, f"{settings.search}: {reason}", "" if ok else fix))

    try:
        ok, reason = make_thinker(settings).preflight()
    except Exception as e:  # noqa: BLE001
        ok, reason = False, f"{type(e).__name__}: {e}"
    checks.append(("Sprachmodell", ok, f"{settings.llm}: {reason}",
                   "" if ok else "Claude Code installieren und anmelden (claude) oder SELLSPECHT_LLM=openai setzen"))

    if as_json:
        _doctor_json(settings, profile, checks)
        return
    for name, ok, detail, fix in checks:
        typer.echo(f"{'✓' if ok else '✗'} {name}: {detail}")
        if fix:
            typer.echo(f"    → {fix}")
    if not all(c[1] for c in checks):
        raise typer.Exit(1)
    typer.echo("Alles bereit. Start: uv run sellspecht run --once")


def _counts(settings: Settings) -> dict:
    from sqlalchemy import func, select

    from sellspecht.db import schema as t
    try:
        store = _store(settings)
        with store.engine.connect() as c:
            def n(table, *where):
                return c.execute(select(func.count()).select_from(table).where(
                    table.c.workspace_id == store.ws, *where)).scalar() or 0
            return {"firmen": n(t.companies), "bewertet": n(t.companies, t.companies.c.status == "scored"),
                    "personen": n(t.people), "zur_freigabe": n(t.messages, t.messages.c.status == "pending_review")}
    except Exception:  # noqa: BLE001
        return {"firmen": 0, "bewertet": 0, "personen": 0, "zur_freigabe": 0}


def _doctor_json(settings: Settings, profile, checks) -> None:
    import json
    from pathlib import Path as _P

    data = {
        "ready": all(c[1] for c in checks),
        "checks": {name.lower(): {"ok": ok, "detail": detail, "fix": fix} for name, ok, detail, fix in checks},
        "env_file": _P(".env").exists(),
        "profile_path": settings.profile_path,
        "profile_is_example": bool(profile and profile.name == "Musterwerk Software GmbH"),
        "search_backend": settings.search,
        "llm": settings.llm,
        "counts": _counts(settings),
    }
    c = data["checks"]
    if not data["env_file"]:
        step = "sellspecht setup ausführen"
    elif not c["profil"]["ok"] or data["profile_is_example"]:
        step = "Profil mit der Person erarbeiten (AGENTS.md Schritt 3)"
    elif not c["suche"]["ok"]:
        step = "Websuche einrichten (AGENTS.md Schritt 2b): " + (c["suche"]["fix"] or "")
    elif not c["sprachmodell"]["ok"]:
        step = c["sprachmodell"]["fix"]
    elif data["counts"]["firmen"] == 0:
        step = "Erste Firmen holen: sellspecht discover --limit 10 oder sellspecht import-csv liste.csv"
    elif data["counts"]["zur_freigabe"]:
        step = f"{data['counts']['zur_freigabe']} Entwürfe warten auf Freigabe: sellspecht review"
    else:
        step = "Läuft: sellspecht run --once bzw. sellspecht run; Ergebnisse: sellspecht export firmen.csv"
    data["next_step"] = step
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2))
    if not data["ready"]:
        raise typer.Exit(1)


def _load_plugins() -> None:
    from sellspecht.plugins import load_cli
    load_cli(app)


_load_plugins()
