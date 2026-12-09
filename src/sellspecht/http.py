# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sicherer Abruf fremder Websites: nur http(s), keine internen Ziele, Größenlimit, saubere Zeichensätze."""

import ipaddress
import re
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx

USER_AGENT = "Mozilla/5.0 (compatible; Sellspecht/0.1)"
_META_CHARSET = re.compile(rb"""<meta[^>]+charset=["']?([\w\-]+)""", re.IGNORECASE)


class FetchError(RuntimeError):
    """Abruf fehlgeschlagen."""


class FetchBlocked(FetchError):
    """Ziel ist nicht erlaubt (Schema, interne Adresse)."""


@dataclass
class FetchResult:
    url: str
    status: int
    text: str
    content_type: str


def _resolve(host: str) -> list[str]:
    try:
        return list({info[4][0] for info in socket.getaddrinfo(host, None)})
    except socket.gaierror as e:
        raise FetchError(f"DNS: {host} nicht auflösbar") from e


def _check_target(url: str) -> tuple[str, str]:
    """Prüft das Ziel und liefert (Hostname, geprüfte IP). Verbunden wird nur mit dieser IP (kein DNS-Rebinding)."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname
    except ValueError as e:
        raise FetchBlocked(f"ungültige URL: {url}") from e
    if parsed.scheme not in ("http", "https") or not host:
        raise FetchBlocked(f"nicht erlaubtes Ziel: {url}")
    try:
        addrs = _resolve(host)
    except UnicodeError as e:
        raise FetchError(f"ungültiger Hostname: {host}") from e
    if not addrs:
        raise FetchError(f"DNS: {host} ohne Adresse")
    for addr in addrs:
        if not ipaddress.ip_address(addr).is_global:  # deckt privat, Loopback, Link-Local, CGNAT/Tailscale ab
            raise FetchBlocked(f"nicht-öffentliche Adresse für {host}: {addr}")
    return host, addrs[0]


def _pinned(url: str, ip: str) -> str:
    parsed = urlparse(url)
    netloc = f"[{ip}]" if ":" in ip else ip
    if parsed.port:
        netloc += f":{parsed.port}"
    return parsed._replace(netloc=netloc).geturl()


def _decode(content: bytes, header_charset: str | None) -> str:
    for charset in (header_charset, None):
        if charset is None:
            m = _META_CHARSET.search(content[:4096])
            charset = m.group(1).decode("ascii", "ignore") if m else None
        if charset:
            try:
                return content.decode(charset)
            except (LookupError, UnicodeDecodeError):
                continue
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def fetch(url: str, *, timeout: float = 15, max_bytes: int = 2_000_000, max_redirects: int = 5) -> FetchResult:
    current = url
    with httpx.Client(timeout=timeout, follow_redirects=False, headers={"User-Agent": USER_AGENT},
                      trust_env=False) as client:
        for _ in range(max_redirects + 1):
            host, ip = _check_target(current)
            try:
                request = client.build_request("GET", _pinned(current, ip), headers={"Host": host},
                                               extensions={"sni_hostname": host})
                r = client.send(request, stream=True)
                try:
                    if r.is_redirect and "location" in r.headers:
                        current = urljoin(current, r.headers["location"])
                        continue
                    chunks, size = [], 0
                    for chunk in r.iter_bytes():
                        size += len(chunk)
                        if size > max_bytes:
                            break
                        chunks.append(chunk)
                    content = b"".join(chunks)
                    ctype = r.headers.get("content-type", "")
                    m = re.search(r"charset=([\w\-]+)", ctype)
                    return FetchResult(current, r.status_code, _decode(content, m.group(1) if m else None), ctype)
                finally:
                    r.close()
            except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError) as e:
                raise FetchError(f"{current}: {e}") from e
    raise FetchError(f"zu viele Weiterleitungen: {url}")
