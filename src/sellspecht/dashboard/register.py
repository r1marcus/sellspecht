# SPDX-License-Identifier: AGPL-3.0-or-later
"""CLI: sellspecht dashboard [--port 8787] (nur 127.0.0.1, optionales Extra `dashboard`)."""

import typer


def register_actions(reg) -> None:
    pass


def register_cli(app: typer.Typer) -> None:
    @app.command("dashboard")
    def dashboard(port: int = typer.Option(8787, help="Port auf 127.0.0.1")) -> None:
        """Lokales Dashboard starten (nur Ansicht, Sperrliste ergänzbar). Braucht: uv sync --extra dashboard"""
        try:
            import fastapi  # noqa: F401
            import jinja2  # noqa: F401
            import uvicorn  # noqa: F401
        except ImportError:
            typer.echo("✗ Dashboard-Extra fehlt. Installieren: uv sync --extra dashboard")
            raise typer.Exit(1) from None
        from sellspecht.cli import _store, load_profile
        from sellspecht.config import Settings
        from sellspecht.dashboard.app import serve

        settings = Settings()
        store = _store(settings)
        store.init_schema()
        typer.echo(f"Dashboard: http://127.0.0.1:{port}  (Strg+C beendet)")
        serve(store, load_profile(settings.profile_path), port)
