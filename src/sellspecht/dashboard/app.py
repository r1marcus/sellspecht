# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lokales Dashboard: serverseitig gerendert, ohne Frontend-Build, ohne CDN. Nur Lesen – bis auf die
Sperrliste (POST mit CSRF-Token). Freigeben und Senden gibt es hier nicht.

Sicherheit: Jinja-Autoescape für alles; Links aus Fremddaten nur mit http(s); CSP ohne Skripte;
Host-Prüfung gegen DNS-Rebinding; CSRF per Double-Submit-Cookie.
"""

import hmac
import secrets
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from sellspecht.dashboard import data
from sellspecht.db.store import Store

TEMPLATES = Path(__file__).parent / "templates"
CSP = ("default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; "
       "frame-ancestors 'none'")


def safe_url(value) -> str:
    """Nur http/https-Links ausgeben (kein javascript:, data: …)."""
    try:
        u = urlparse(str(value or "").strip())
    except ValueError:
        return ""
    return str(value).strip() if u.scheme in ("http", "https") and u.netloc else ""


def _fmt_dt(v) -> str:
    return v.strftime("%d.%m.%Y %H:%M") if isinstance(v, datetime) else ""


def create_app(store: Store, profile=None, port: int = 8787, allowed_hosts: tuple[str, ...] | None = None):
    from fastapi import FastAPI, Form, HTTPException, Request
    from fastapi.responses import HTMLResponse, RedirectResponse
    from jinja2 import Environment, FileSystemLoader, select_autoescape

    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(default=True,
                      default_for_string=True), trim_blocks=True, lstrip_blocks=True)
    env.filters["url"] = safe_url
    env.filters["dt"] = _fmt_dt
    hosts = set(allowed_hosts or (f"127.0.0.1:{port}", f"localhost:{port}", "127.0.0.1", "localhost"))
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if (request.headers.get("host") or "") not in hosts:
            return HTMLResponse("Ungültiger Host", status_code=400)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    def render(request: Request, name: str, status_code: int = 200, **ctx):
        token = request.cookies.get("csrf") or secrets.token_urlsafe(32)
        html = env.get_template(name).render(csrf=token, **ctx)
        resp = HTMLResponse(html, status_code=status_code)
        if request.cookies.get("csrf") != token:
            resp.set_cookie("csrf", token, httponly=True, samesite="strict")
        return resp

    @app.get("/", response_class=HTMLResponse)
    def overview(request: Request):
        from sellspecht.runs import RunLog
        stock = None
        if profile is not None:
            from sellspecht.discovery.stock import stock_days
            stock = (stock_days(store, profile), profile.discovery.min_stock_days)
        return render(request, "overview.html", counts=data.status_counts(store), stock=stock,
                      runs=RunLog(store).last(20), events=data.recent_events(store),
                      pending=len(data.pending_review(store)))

    @app.get("/companies", response_class=HTMLResponse)
    def companies(request: Request, status: str = "", q: str = "", min_priority: str = ""):
        try:
            minp = float(min_priority.replace(",", ".")) if min_priority.strip() else None
        except ValueError:
            minp = None
        rows = data.ranked_companies(store, status or None, q, minp, limit=500)
        return render(request, "companies.html", rows=rows, status=status, q=q, min_priority=min_priority,
                      statuses=list(data.status_counts(store)))

    @app.get("/companies/{company_id}", response_class=HTMLResponse)
    def company(request: Request, company_id: str):
        try:
            detail = data.company_detail(store, company_id)
        except Exception:  # noqa: BLE001 – unbekannte ID
            raise HTTPException(404, "Firma nicht gefunden") from None
        return render(request, "company.html", **detail)

    @app.get("/review", response_class=HTMLResponse)
    def review(request: Request):
        return render(request, "review.html", rows=data.pending_review(store))

    @app.get("/suppressions", response_class=HTMLResponse)
    def suppressions(request: Request, error: str = ""):
        return render(request, "suppressions.html", rows=store.list_suppressions(),
                      error=error[:200] if error in ("ungültiger Wert", "unbekannte Art") else "")

    @app.post("/suppressions")
    def add_suppression(request: Request, kind: str = Form(""), value: str = Form(""),
                        reason: str = Form(""), csrf: str = Form("")):
        cookie = request.cookies.get("csrf") or ""
        if not cookie or not hmac.compare_digest(cookie, csrf):
            raise HTTPException(403, "CSRF-Token ungültig")
        if kind not in ("domain", "email", "linkedin"):
            return RedirectResponse("/suppressions?error=unbekannte+Art", status_code=303)
        try:
            store.add_suppression(kind, value.strip(), (reason.strip() or "Dashboard")[:500])
        except ValueError:
            return RedirectResponse("/suppressions?error=ung%C3%BCltiger+Wert", status_code=303)
        return RedirectResponse("/suppressions", status_code=303)

    return app


def serve(store: Store, profile, port: int) -> None:
    import uvicorn

    uvicorn.run(create_app(store, profile, port), host="127.0.0.1", port=port, log_level="warning")
