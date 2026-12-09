# SPDX-License-Identifier: AGPL-3.0-or-later
"""CLI: sellspecht mcp [--token NAME] – MCP-Server über stdio (optionales Extra `mcp`)."""

import sys

import typer


def register_actions(reg) -> None:
    pass


def register_cli(app: typer.Typer) -> None:
    @app.command("mcp")
    def mcp_cmd(token: str = typer.Option(None, "--token", envvar="SELLSPECHT_MCP_TOKEN",
                                          help="Name des Agent-Tokens aus der MCP-Konfiguration"),
                config: str = typer.Option(None, "--config", envvar="SELLSPECHT_MCP_CONFIG",
                                           help="YAML mit tokens → tools (Allowlist)")) -> None:
        """MCP-Server (stdio) starten. Standard: nur lesende Werkzeuge. Braucht: uv sync --extra mcp"""
        try:
            import mcp  # noqa: F401
        except ImportError:
            print("✗ MCP-Extra fehlt. Installieren: uv sync --extra mcp", file=sys.stderr)  # stdout bleibt Protokoll
            raise typer.Exit(1) from None
        from sellspecht.cli import _store
        from sellspecht.config import Settings
        from sellspecht.mcp_server.server import serve
        from sellspecht.mcp_server.tools import ConfigError, resolve_allowlist

        try:
            allowed = resolve_allowlist(config, token)
        except ConfigError as e:
            print(f"✗ {e}", file=sys.stderr)
            raise typer.Exit(1) from None
        store = _store(Settings())
        store.init_schema()
        print(f"sellspecht mcp: Werkzeuge {', '.join(allowed)}", file=sys.stderr)
        serve(store, allowed)
