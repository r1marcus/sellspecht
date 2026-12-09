# SPDX-License-Identifier: AGPL-3.0-or-later
from sellspecht.normalize import normalize_domain, normalize_email, normalize_linkedin


def test_domain_variants():
    assert normalize_domain("https://WWW.Firma-Beispiel.de/impressum?x=1") == "firma-beispiel.de"
    assert normalize_domain("firma-beispiel.de") == "firma-beispiel.de"
    assert normalize_domain("http://firma-beispiel.de:8080/") == "firma-beispiel.de"


def test_domain_invalid():
    assert normalize_domain("") is None
    assert normalize_domain(None) is None
    assert normalize_domain("mailto:a@b.de") is None
    assert normalize_domain("keine domain") is None


def test_linkedin():
    assert normalize_linkedin("https://de.linkedin.com/company/musterwerk/about/") == "linkedin.com/company/musterwerk"
    assert normalize_linkedin("https://www.linkedin.com/in/max-muster-123/") == "linkedin.com/in/max-muster-123"
    assert normalize_linkedin("https://example.com/in/x") is None


def test_email():
    assert normalize_email(" Max.Muster@Firma.DE ") == "max.muster@firma.de"
    assert normalize_email("kein-at") is None
    assert normalize_email("a@b") is None
