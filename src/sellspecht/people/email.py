# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aktion verify_email: E-Mail-Adresse einer Person bestimmen und die Domain prüfen.

Reihenfolge:
  1. `found`   – die Adresse steht wörtlich auf der Website (bei der Person oder mit passendem Namen).
  2. `pattern` – aus Adressen anderer Personen derselben Domain abgeleitet (vorname.nachname, v.nachname …).
  3. MX-Prüfung der Domain (optional, Extra `email` = dnspython): `no_mx`, sonst bleibt der Status.
  Kein Treffer: `unknown`. Unlesbare Adresse: `invalid`.

Es gibt bewusst KEIN SMTP-RCPT-Probing: unzuverlässig (Catch-all, Greylisting) und es schadet dem Ruf der
eigenen IP. `pattern` ist eine begründete Vermutung, kein Beleg – Stufe 4 entscheidet, ob sie genutzt wird.
"""

from collections import Counter
from typing import Protocol

from sqlalchemy.exc import IntegrityError

from sellspecht.db.store import Store, now
from sellspecht.normalize import normalize_email
from sellspecht.people import repo
from sellspecht.people.names import PATTERNS, local_candidates
from sellspecht.profile.model import Profile
from sellspecht.runs import PhaseResult

RETRY_HOURS = 6
MX_MISSING_NOTE = "MX-Prüfung übersprungen (dnspython fehlt: uv sync --extra email)"


class MxTemporary(RuntimeError):
    """DNS-Fehler, der vorübergehend sein kann (Timeout, Resolver nicht erreichbar)."""


class MxChecker(Protocol):
    def has_mx(self, domain: str) -> bool: ...


class DnsMx:
    """MX-Abfrage über dnspython. True/False sind Ergebnisse, MxTemporary heißt „später erneut versuchen“."""

    def __init__(self, resolver=None, timeout: float = 5.0):
        if resolver is None:
            import dns.resolver
            resolver = dns.resolver.Resolver()
            resolver.lifetime = timeout
        self.resolver = resolver

    def has_mx(self, domain: str) -> bool:
        import dns.exception
        import dns.resolver
        try:
            records = list(self.resolver.resolve(domain, "MX"))
            hosts = [str(r.exchange).rstrip(".") for r in records]
            return any(hosts)  # Null-MX ("0 .") bedeutet ausdrücklich: nimmt keine Mails an
        except dns.resolver.NXDOMAIN:
            return False
        except dns.resolver.NoAnswer:
            pass
        except dns.exception.DNSException as e:
            raise MxTemporary(f"{domain}: {type(e).__name__}") from e
        for rtype in ("A", "AAAA"):  # ohne MX-Eintrag gilt laut RFC 5321 der Rechner selbst
            try:
                if list(self.resolver.resolve(domain, rtype)):
                    return True
            except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
                continue
            except dns.exception.DNSException as e:
                raise MxTemporary(f"{domain}: {type(e).__name__}") from e
        return False


def get_mx_checker() -> MxChecker | None:
    """None, wenn dnspython nicht installiert ist (Extra `email`)."""
    try:
        return DnsMx()
    except ImportError:
        return None


def _addresses(store: Store, company_id: str):
    evidence = [e for e in repo.evidence_for(store, company_id) if e["kind"] == "email"]
    return evidence


def _matches(person: dict, email: str) -> str | None:
    """Name des Musters, nach dem der Lokalteil der Adresse zum Namen der Person passt."""
    cands = local_candidates(person.get("first_name") or "", person.get("last_name") or "")
    local = email.split("@", 1)[0]
    return next((pat for pat in PATTERNS if cands.get(pat) == local), None)


def _known_examples(people: list[dict], evidence: list[dict]) -> list[tuple[str, str]]:
    """(Muster, Adresse) für Personen, deren Adresse wörtlich belegt ist."""
    out = []
    for p in people:
        for e in evidence:
            email = normalize_email(e["quote"])
            if not email:
                continue
            if e["person_id"] == p["person_id"] or (e["person_id"] is None and _matches(p, email)):
                pat = _matches(p, email)
                if pat and pat not in ("nachname", "vorname"):
                    out.append((pat, email))
                break
    return out


def _decide(person: dict, people: list[dict], evidence: list[dict]) -> tuple[str | None, str]:
    """(Adresse, Status) vor MX-Prüfung und Sperrliste."""
    own = [e for e in evidence if e["person_id"] == person["person_id"]]
    valid = [normalize_email(e["quote"]) for e in own if normalize_email(e["quote"])]
    if valid:
        return valid[0], "found"
    if own:
        return None, "invalid"
    named = [(pat, e) for e in evidence if e["person_id"] is None
             and normalize_email(e["quote"]) and (pat := _matches(person, normalize_email(e["quote"])))]
    if named:
        named.sort(key=lambda x: PATTERNS.index(x[0]))
        return normalize_email(named[0][1]["quote"]), "found"
    examples = _known_examples([p for p in people if p["person_id"] != person["person_id"]], evidence)
    cands = local_candidates(person.get("first_name") or "", person.get("last_name") or "")
    if examples and cands:
        counts = Counter(pat for pat, _ in examples)
        best = sorted(counts, key=lambda pat: (-counts[pat], PATTERNS.index(pat)))[0]
        domain = next(addr.split("@", 1)[1] for pat, addr in examples if pat == best)
        return normalize_email(f"{cands[best]}@{domain}"), "pattern"
    return None, "unknown"


def verify_person(store: Store, profile: Profile, person_id: str, mx: MxChecker | None) -> PhaseResult:
    company_id = repo.get_person(store, person_id)["company_id"]
    people = store.people_for(company_id)
    person = next(p for p in people if p["person_id"] == person_id)
    name = person["full_name"]
    counts = {"suppressed": 0, "mx_skipped": 0}
    email, status = _decide(person, people, _addresses(store, company_id))

    if email and store.is_suppressed(email=email):
        counts["suppressed"] = 1
        email, status = None, "unknown"  # gesperrte Adresse nie speichern
    if email and status in ("found", "pattern"):
        if mx is None:
            counts["mx_skipped"] = 1
        else:
            try:
                if not mx.has_mx(email.split("@", 1)[1]):
                    status = "no_mx"
            except MxTemporary as e:
                repo.set_email_retry(store, person_id, RETRY_HOURS)
                return PhaseResult("work", "verify_email", "red", f"{name}: DNS vorübergehend nicht erreichbar ({e})",
                                   counts)
    fields = {"email_status": status, "email_checked_at": now()}
    try:
        repo.update_person(store, person_id, email=email, **fields)
    except IntegrityError:  # Adresse gehört schon einer anderen Person (z. B. Sammeladresse)
        repo.update_person(store, person_id, email=None, **{**fields, "email_status": "unknown"})
        status = "unknown"
    reason = f"{name}: {status}"
    if counts["mx_skipped"]:
        reason += f" – {MX_MISSING_NOTE}"
    return PhaseResult("work", "verify_email", "ok", reason, {**counts, status: 1})
