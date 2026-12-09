# SPDX-License-Identifier: AGPL-3.0-or-later
"""Websuche über eine SearXNG-Instanz (selbst gehostet, keine API-Kosten)."""

from dataclasses import dataclass
from datetime import datetime

import httpx


@dataclass
class SearchHit:
    url: str
    title: str
    content: str
    published: datetime | None = None


def _parse_date(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


class SearchClient:
    def __init__(self, base_url: str, timeout: float = 20, language: str = "de"):
        self.base_url, self.timeout, self.language = base_url.rstrip("/"), timeout, language

    def search(self, query: str, *, categories: str = "general", time_range: str | None = None,
               max_results: int = 10) -> list[SearchHit]:
        params = {"q": query, "format": "json", "categories": categories, "language": self.language}
        if time_range:
            params["time_range"] = time_range
        r = httpx.get(f"{self.base_url}/search", params=params, timeout=self.timeout)
        r.raise_for_status()
        hits = []
        for item in r.json().get("results", [])[:max_results]:
            if item.get("url"):
                hits.append(SearchHit(item["url"], item.get("title") or "", item.get("content") or "",
                                      _parse_date(item.get("publishedDate"))))
        return hits

    def ping(self, live: bool = False) -> tuple[bool, str]:
        try:
            r = httpx.get(f"{self.base_url}/search", params={"q": "test", "format": "json"}, timeout=10)
            r.raise_for_status()
            data = r.json()
            blocked = [f"{e[0]} ({e[1]})" for e in data.get("unresponsive_engines", []) if len(e) >= 2]
            if blocked:
                return True, ("Suche eingeschränkt – gesperrt/gestört: " + ", ".join(blocked)
                              + ". Treffer werden schlechter; später erneut oder andere Engines aktivieren.")
            return True, "Suche bereit"
        except (httpx.HTTPError, ValueError) as e:
            return False, f"Suche nicht erreichbar ({self.base_url}): {e}"


class _ApiClient:
    """Bezahlte Such-API. ping() kostet nichts (meldet den letzten Fehler); ping(live=True) für `doctor`."""

    label = "API"

    def __init__(self, api_key: str, timeout: float = 20, language: str = "de"):
        self.api_key, self.timeout, self.language = api_key, timeout, language
        self.last_error: str | None = None

    def _request(self, query: str, news: bool, max_results: int) -> list[SearchHit]:
        raise NotImplementedError

    def search(self, query: str, *, categories: str = "general", time_range: str | None = None,
               max_results: int = 10) -> list[SearchHit]:
        try:
            hits = self._request(query, categories == "news", max_results)
        except (httpx.HTTPError, ValueError) as e:
            self.last_error = f"{self.label}: {e}"
            raise
        self.last_error = None
        return hits[:max_results]

    def ping(self, live: bool = False) -> tuple[bool, str]:
        if live:
            try:
                self.search("Maschinenbau GmbH", max_results=1)
            except (httpx.HTTPError, ValueError):
                return False, self.last_error or f"{self.label}: Fehler"
            return True, f"{self.label} bereit"
        if self.last_error:
            return False, self.last_error
        return True, f"{self.label}: Schlüssel gesetzt"


class SerperClient(_ApiClient):
    """Google-Ergebnisse über serper.dev (Kontingent: siehe serper.dev)."""

    label = "Serper"
    BASE = "https://google.serper.dev"

    def _request(self, query, news, max_results):
        r = httpx.post(f"{self.BASE}/{'news' if news else 'search'}", timeout=self.timeout,
                       headers={"X-API-KEY": self.api_key, "Content-Type": "application/json"},
                       json={"q": query, "gl": self.language, "hl": self.language, "num": min(max_results, 20)})
        r.raise_for_status()
        items = r.json().get("news" if news else "organic", [])
        return [SearchHit(i["link"], i.get("title") or "", i.get("snippet") or "", _parse_date(i.get("date")))
                for i in items if i.get("link")]


class BraveClient(_ApiClient):
    """Eigener Index von Brave (api.search.brave.com)."""

    label = "Brave"
    BASE = "https://api.search.brave.com/res/v1"

    def _request(self, query, news, max_results):
        r = httpx.get(f"{self.BASE}/{'news' if news else 'web'}/search", timeout=self.timeout,
                      headers={"X-Subscription-Token": self.api_key, "Accept": "application/json"},
                      params={"q": query, "country": self.language.upper(), "search_lang": self.language,
                              "count": min(max_results, 20)})
        r.raise_for_status()
        data = r.json()
        items = data.get("results", []) if news else data.get("web", {}).get("results", [])
        return [SearchHit(i["url"], i.get("title") or "", i.get("description") or "",
                          _parse_date(i.get("page_age"))) for i in items if i.get("url")]


def make_search(settings, language: str = "de"):
    """Such-Backend aus den Einstellungen: searxng (kostenlos, lokal) | serper | brave."""
    backend = (settings.search or "searxng").lower()
    if backend == "searxng":
        return SearchClient(settings.searxng_url, language=language)
    if not settings.search_api_key:
        raise ValueError(f"SELLSPECHT_SEARCH={backend} braucht SELLSPECHT_SEARCH_API_KEY")
    if backend == "serper":
        return SerperClient(settings.search_api_key, language=language)
    if backend == "brave":
        return BraveClient(settings.search_api_key, language=language)
    raise ValueError(f"Unbekanntes Such-Backend: {backend} (searxng | serper | brave)")
