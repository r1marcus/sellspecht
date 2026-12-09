# SPDX-License-Identifier: AGPL-3.0-or-later
"""Einstellungen über Umgebungsvariablen mit Präfix SELLSPECHT_."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SELLSPECHT_", env_file=".env", extra="ignore")

    db_url: str = "sqlite:///data/sellspecht.db"
    workspace: str = "default"
    searxng_url: str = "http://127.0.0.1:8888"
    search: str = "searxng"  # searxng (kostenlos) | serper | brave
    search_api_key: str | None = None
    profile_path: str = "profiles/beispiel.yaml"
    llm: str = "claude_cli"  # claude_cli | openai | fake
    llm_model: str | None = None
    openai_base_url: str | None = None
    openai_api_key: str | None = None
    cycle_minutes: int = 15
    lock_path: str = "data/sellspecht.lock"
