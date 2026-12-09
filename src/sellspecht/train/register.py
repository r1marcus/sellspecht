# SPDX-License-Identifier: AGPL-3.0-or-later
"""CLI: sellspecht train <url> – Profil-Entwurf aus der eigenen Website."""

import re
from pathlib import Path
from urllib.parse import urlparse

import typer


def _thinker():
    from sellspecht.config import Settings
    from sellspecht.llm.base import make_thinker

    return make_thinker(Settings())


def default_out(url: str) -> Path:
    host = urlparse(url if "://" in url else f"https://{url}").hostname or "profil"
    slug = re.sub(r"[^a-z0-9]+", "-", host.removeprefix("www.").lower()).strip("-") or "profil"
    return Path("profiles") / f"{slug}.yaml"


def register_cli(app: typer.Typer) -> None:
    @app.command("train")
    def train(url: str,
              out: Path | None = typer.Option(None, "--out", help="Zieldatei (Standard: profiles/<domain>.yaml)")) -> None:
        """Profil-Entwurf aus der Website des Anbieters erzeugen (überschreibt nie eine Datei)."""
        from sellspecht.http import fetch
        from sellspecht.train.draft import TrainError, draft_profile, summarize
        from sellspecht.train.site import read_site

        target = out or default_out(url)
        if target.exists():
            typer.echo(f"✗ {target} existiert bereits – wird nicht überschrieben. Anderen Pfad mit --out wählen.")
            raise typer.Exit(1)
        try:
            pages = read_site(url, fetcher=fetch)
            typer.echo(f"Gelesen: {', '.join(u for u, _ in pages)}")
            profile, text = draft_profile(_thinker(), pages, pages[0][0])
        except (TrainError, ValueError) as e:
            typer.echo(f"✗ {e}")
            raise typer.Exit(1) from None
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("x", encoding="utf-8") as f:  # "x": nie überschreiben, auch nicht bei Wettlauf
                f.write(text)
        except FileExistsError:
            typer.echo(f"✗ {target} ist inzwischen entstanden – wird nicht überschrieben")
            raise typer.Exit(1) from None
        typer.echo(f"✓ Entwurf gespeichert: {target}\n")
        typer.echo(summarize(profile))
        typer.echo(f"\nBitte prüfen. Zum Verwenden: SELLSPECHT_PROFILE_PATH={target} setzen, dann sellspecht doctor.")
