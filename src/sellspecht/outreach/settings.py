# SPDX-License-Identifier: AGPL-3.0-or-later
"""Kanal-Einstellungen über Umgebung (.env). SMTP: siehe outreach/email.py (SELLSPECHT_SMTP_*)."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class LinkedInSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SELLSPECHT_LINKEDIN_", env_file=".env", extra="ignore")

    profile_dir: str = "data/linkedin-profile"
    headless: bool = True
