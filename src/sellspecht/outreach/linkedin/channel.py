# SPDX-License-Identifier: AGPL-3.0-or-later
"""LinkedIn-Kanal (experimentell). Playwright ist optional: `uv sync --extra linkedin` und
`uv run playwright install chromium`. Der Browser nutzt ein festes Profil unter
data/linkedin-profile/; anmelden muss sich die Person selbst (`sellspecht linkedin login`).

Bei Checkpoint, Captcha oder Login-Seite wird sofort abgebrochen (Checkpoint → rot). Es wird
nie versucht, eine Sicherheitsprüfung zu umgehen.
"""

import importlib.util
import random
import re
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

from sellspecht.db.store import now
from sellspecht.normalize import normalize_linkedin
from sellspecht.outreach.channels import ChannelError, Checkpoint
from sellspecht.outreach.linkedin import selectors as S

LOGIN_MARKER = ".sellspecht-login-ok"
CHECKPOINT_KEY = "linkedin_checkpoint_at"


def slug_of(url: str | None) -> str | None:
    if not url:
        return None
    path = urlparse(url if "://" in url else f"https://{url}").path
    m = re.search(r"/in/([^/?#]+)", path)
    return unquote(m.group(1)) if m else None


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _probe(body: str) -> str:
    """Erkennungsstück ohne Anrede (die ist bei Erstnachricht und Follow-up gleich)."""
    parts = [p for p in (body or "").split("\n\n") if p.strip()]
    return _norm(parts[1] if len(parts) > 1 else body)[:40]


class ReplyDetected(ChannelError):
    """Kontakt hat im Verlauf geschrieben – nicht senden; Nachricht wird gestrichen, Person 'replied'."""


class PageOps:
    """Dünne Schicht über einer Playwright-Seite. Tests ersetzen sie durch eine Fake-Seite."""

    def __init__(self, page):
        self.page = page

    @property
    def url(self) -> str:
        return self.page.url

    def goto(self, url: str) -> None:
        self.page.goto(url, wait_until="domcontentloaded", timeout=45_000)

    def wait(self, ms: int) -> None:
        self.page.wait_for_timeout(ms)

    def count(self, selector: str) -> int:
        return self.page.locator(selector).count()

    def text(self, selector: str) -> str:
        loc = self.page.locator(selector)
        return loc.first.inner_text(timeout=10_000) if loc.count() else ""

    def attr(self, selector: str, name: str) -> str | None:
        loc = self.page.locator(selector)
        return loc.first.get_attribute(name) if loc.count() else None

    def texts(self, selector: str) -> list[str]:
        return self.page.locator(selector).all_inner_texts()

    def attrs(self, selector: str, name: str) -> list[str]:
        return [a for a in self.page.locator(selector).evaluate_all(
            f"els => els.map(e => e.getAttribute({name!r}))") if a]

    def click(self, selector: str) -> None:
        self.page.locator(selector).first.click(timeout=10_000)

    def click_button(self, name: re.Pattern) -> None:
        self.page.get_by_role("button", name=name).first.click(timeout=10_000)

    def fill(self, selector: str, text: str) -> None:
        box = self.page.locator(selector).first
        box.click(timeout=10_000)
        self.page.keyboard.press("Meta+A")
        self.page.keyboard.press("Backspace")
        box.fill(text)

    def scroll(self) -> None:
        self.page.mouse.wheel(0, 4000)


def human_pause(lo: float = 3.0, hi: float = 9.0) -> None:
    time.sleep(random.uniform(lo, hi))


class LinkedInChannel:
    name = "linkedin"
    max_per_day: int | None = 25  # feste Obergrenze, unabhängig vom Profil

    def __init__(self, profile_dir: str | Path = "data/linkedin-profile", store=None, headless: bool = True,
                 page_factory: Callable[[], PageOps] | None = None, pause: Callable[[], None] = human_pause):
        self.profile_dir = Path(profile_dir)
        self.store, self.headless, self.page_factory, self.pause = store, headless, page_factory, pause
        self._ops: PageOps | None = None
        self._pw = self._ctx = None

    # --- Sitzung ---------------------------------------------------------------
    def probe(self) -> tuple[bool, str]:
        if self.store is not None and self.store.get_setting(CHECKPOINT_KEY):
            return False, ("LinkedIn verlangte eine Sicherheitsprüfung – bitte selbst lösen: "
                           "uv run sellspecht linkedin login")
        if self.page_factory is None and importlib.util.find_spec("playwright") is None:
            return False, "LinkedIn nicht eingerichtet (uv sync --extra linkedin; playwright install chromium)"
        if not (self.profile_dir / LOGIN_MARKER).exists():
            return False, "LinkedIn nicht eingerichtet (zuerst: uv run sellspecht linkedin login)"
        return True, "LinkedIn-Profil vorhanden (Sitzung wird beim ersten Aufruf geprüft)"

    def _page(self) -> PageOps:
        if self._ops is None:
            if self.page_factory is not None:
                self._ops = self.page_factory()
            else:
                from playwright.sync_api import sync_playwright  # optionales Extra

                self._pw = sync_playwright().start()
                self._ctx = self._pw.chromium.launch_persistent_context(
                    str(self.profile_dir), headless=self.headless, viewport={"width": 1400, "height": 1200},
                    locale="de-DE")
                page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
                self._ops = PageOps(page)
        return self._ops

    def close(self) -> None:
        try:
            if self._ctx is not None:
                self._ctx.close()
            if self._pw is not None:
                self._pw.stop()
        finally:
            self._ops = self._ctx = self._pw = None

    def _guard(self, ops: PageOps) -> None:
        url = (ops.url or "").lower()
        if any(part in url for part in S.CHECKPOINT_URL_PARTS) or ops.count(S.CAPTCHA):
            raise Checkpoint(f"LinkedIn zeigt Login/Checkpoint/Captcha ({url[:80]})")

    # --- Aktionen --------------------------------------------------------------
    def send(self, message: dict, person: dict) -> str:
        if message["step"] == "connect":
            return self.connect(person)
        return self.message(person, message["body"])

    def connect(self, person: dict) -> str:
        """Verbindungsanfrage ohne Notiz über die Preload-URL, namensgebunden, mit Prüfung nach Neuladen."""
        slug = slug_of(person.get("linkedin_url"))
        name = _norm(person.get("full_name", ""))
        if not slug or not name:
            raise ChannelError("kein LinkedIn-Profil oder Name")
        ops = self._page()
        ops.goto(S.PRELOAD_INVITE_URL.format(slug=quote(slug, safe="")))
        ops.wait(2500)
        self._guard(ops)
        if ops.count(S.INVITE_EMAIL_GATE):
            raise ChannelError("email_gate: LinkedIn verlangt die E-Mail-Adresse – übersprungen")
        if name.lower() not in _norm(ops.text(S.INVITE_DIALOG_NAME)).lower():
            raise ChannelError("dialog_name_mismatch: Dialog gehört nicht zur Zielperson – nichts geklickt")
        self.pause()
        ops.click_button(S.SEND_WITHOUT_NOTE)
        self.pause()
        ops.goto(S.PROFILE_URL.format(slug=quote(slug, safe="")))
        ops.wait(3000)
        self._guard(ops)
        top = ops.text(S.TOP_CARD)
        if name.split()[-1].lower() not in top.lower() or not S.PENDING.search(top):
            raise ChannelError("click_not_verified: Anfrage nicht als ausstehend sichtbar – Profil von Hand prüfen")
        return f"li-invite:{slug}:{now():%Y%m%dT%H%M%S}"

    def message(self, person: dict, body: str) -> str:
        """Nachricht an einen verbundenen Kontakt über den Nachricht-Link des Profils."""
        slug = slug_of(person.get("linkedin_url"))
        if not slug or not body.strip():
            raise ChannelError("kein LinkedIn-Profil oder leerer Text")
        ops = self._page()
        ops.goto(S.PROFILE_URL.format(slug=quote(slug, safe="")))
        ops.wait(2500)
        self._guard(ops)
        href = ops.attr(S.COMPOSE_LINK, "href")
        if not href:
            raise ChannelError("not_connected: kein Nachricht-Link im Profil")
        self.pause()
        ops.goto(href if href.startswith("http") else S.BASE + href)
        ops.wait(3000)
        self._guard(ops)
        if not ops.count(S.MSG_FORM):
            raise ChannelError("not_connected: kein Nachrichtenfeld (Kontakt nicht verbunden)")
        self._reply_check(ops, person)
        probe = _probe(body)
        if probe and probe in _norm(ops.text(S.PAGE_TEXT)):
            raise ChannelError("duplicate: dieser Text steht schon im Verlauf – nicht erneut gesendet")
        ops.fill(S.MSG_TEXTBOX, body)
        if _norm(ops.text(S.MSG_TEXTBOX)) != _norm(body):
            raise ChannelError("text_mismatch: Textfeld enthält nicht genau den Entwurf – nicht gesendet")
        self.pause()
        ops.click(S.MSG_SEND_BUTTON)
        ops.wait(3000)
        if _norm(ops.text(S.MSG_TEXTBOX)) or probe not in _norm(ops.text(S.PAGE_TEXT)):
            raise ChannelError("send_not_verified: Versand nicht bestätigt – Verlauf von Hand prüfen")
        return f"li-msg:{slug}:{now():%Y%m%dT%H%M%S}"

    @staticmethod
    def _reply_check(ops, person: dict) -> None:
        """Steht ein Beitrag der Zielperson im Verlauf, wird nie getippt oder gesendet."""
        name = _norm(person.get("full_name", "")).lower()
        last = name.split()[-1] if name else ""
        for sender in ops.texts(S.MSG_SENDER_NAMES):
            s = _norm(sender).lower()
            if name and (s == name or (last and last in s.split() and s.split()[0] == name.split()[0])):
                raise ReplyDetected("Kontakt hat im Verlauf geantwortet – nicht gesendet")

    def sync_connections(self, store, scrolls: int = 5) -> int:
        """Verbindungsseite lesen und angefragte Personen auf `connected` setzen (nur lesend auf LinkedIn)."""
        from sellspecht.outreach import repo

        ops = self._page()
        ops.goto(S.CONNECTIONS_URL)
        ops.wait(3000)
        self._guard(ops)
        for _ in range(scrolls):
            ops.scroll()
            ops.wait(1500)
        connected = {normalize_linkedin(S.BASE + h if h.startswith("/") else h) for h in ops.attrs(
            S.CONNECTION_LINKS, "href")}
        connected.discard(None)
        n = 0
        for status in ("requested", "none"):
            for p in repo.people_with_linkedin_status(store, status):
                if normalize_linkedin(p["linkedin_url"]) in connected:
                    repo.update_person(store, p["person_id"], linkedin_status="connected", connected_at=now())
                    n += 1
        return n


def login_interactive(profile_dir: str | Path, wait_for_user: Callable[[], None], store=None) -> tuple[bool, str]:
    """Browser sichtbar öffnen; die Person meldet sich selbst an. Wir lesen nur die URL danach."""
    from playwright.sync_api import sync_playwright  # optionales Extra

    profile_dir = Path(profile_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(profile_dir), headless=False, locale="de-DE",
                                                    viewport={"width": 1400, "height": 1200})
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(S.LOGIN_URL)
        wait_for_user()
        page.goto(S.FEED_URL, wait_until="domcontentloaded")
        url = page.url.lower()
        ctx.close()
    if any(part in url for part in S.CHECKPOINT_URL_PARTS):
        return False, "noch nicht angemeldet bzw. Sicherheitsprüfung offen"
    (profile_dir / LOGIN_MARKER).write_text(f"{now().isoformat()}\n", encoding="utf-8")
    if store is not None:
        store.set_setting(CHECKPOINT_KEY, "")
    return True, "angemeldet – Profil gespeichert"
