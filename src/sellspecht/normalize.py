# SPDX-License-Identifier: AGPL-3.0-or-later
"""Normalisierung von Domains, LinkedIn-URLs und E-Mail-Adressen (Grundlage für Dubletten-Schutz)."""

import re
from urllib.parse import urlparse

_HOST_RE = re.compile(r"^[a-z0-9äöüß-]+(\.[a-z0-9äöüß-]+)+$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$")


def normalize_domain(url_or_domain: str | None) -> str | None:
    if not url_or_domain:
        return None
    raw = url_or_domain.strip().lower()
    if raw.startswith("mailto:") or "@" in raw:
        return None
    if "://" not in raw:
        raw = "http://" + raw
    try:
        host = urlparse(raw).hostname or ""
    except ValueError:
        return None
    host = host.rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host if _HOST_RE.match(host) else None


def normalize_linkedin(url: str | None) -> str | None:
    if not url:
        return None
    raw = url.strip()
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return None
    if not (host == "linkedin.com" or host.endswith(".linkedin.com")):
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2 or parts[0] not in {"company", "in", "school", "showcase"}:
        return None
    return f"linkedin.com/{parts[0]}/{parts[1].lower()}"


def normalize_email(email: str | None) -> str | None:
    if not email:
        return None
    value = email.strip().lower()
    return value if _EMAIL_RE.match(value) else None
