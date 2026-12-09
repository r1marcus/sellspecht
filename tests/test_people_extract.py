# SPDX-License-Identifier: AGPL-3.0-or-later
from sellspecht.llm.base import ThinkError
from sellspecht.llm.fake import FakeThinker
from sellspecht.people.extract import Source, extract_people

COMPANY = {"name": "Muster Maschinenbau GmbH", "domain": "muster-mb.de"}

TEAM = Source(0, "https://muster-mb.de/team", "website",
              "Unser Team\nHerr Dr. Jörg Müller\nLeiter Service\nTel. 0123\nmueller@muster-mb.de\n"
              "Anna Beispiel\nVertrieb\nFrau Beispiel erreichen Sie täglich.")


def _thinker(people):
    return FakeThinker(default={"people": people})


def test_valid_person_with_quote_and_umlaut_name():
    t = _thinker([{"name": "Jörg Müller", "role": "Leiter Service", "evidence_index": 0,
                   "quote": "Herr Dr. Jörg Müller\nLeiter Service\nTel. 0123\nmueller@muster-mb.de",
                   "email": "mueller@muster-mb.de"}])
    c = extract_people(t, COMPANY, [TEAM], "webseiten")
    assert len(c) == 1 and c[0].name == "Jörg Müller" and c[0].role == "Leiter Service"
    assert c[0].emails == ["mueller@muster-mb.de"] and c[0].kind == "website"


def test_quote_not_in_text_is_dropped():
    t = _thinker([{"name": "Jörg Müller", "role": "Geschäftsführer", "evidence_index": 0,
                   "quote": "Jörg Müller ist unser Geschäftsführer"}])
    assert extract_people(t, COMPANY, [TEAM], "webseiten") == []


def test_name_must_be_in_quote():
    t = _thinker([{"name": "Max Erfunden", "role": "Leiter Service", "evidence_index": 0, "quote": "Leiter Service"}])
    assert extract_people(t, COMPANY, [TEAM], "webseiten") == []


def test_role_not_in_quote_is_cleared():
    t = _thinker([{"name": "Anna Beispiel", "role": "Geschäftsführerin", "evidence_index": 0,
                   "quote": "Anna Beispiel\nVertrieb"}])
    c = extract_people(t, COMPANY, [TEAM], "webseiten")
    assert c[0].role is None


def test_salutation_only_if_in_text_not_from_model():
    t = _thinker([{"name": "Jörg Müller", "role": "Leiter Service", "evidence_index": 0,
                   "quote": "Jörg Müller\nLeiter Service", "salutation": "Frau"},
                  {"name": "Anna Beispiel", "role": "Vertrieb", "evidence_index": 0,
                   "quote": "Anna Beispiel\nVertrieb", "salutation": "Herr"}])
    by = {c.name: c for c in extract_people(t, COMPANY, [TEAM], "webseiten")}
    assert by["Jörg Müller"].salutation == "Herr"      # Text sagt „Herr Dr. Jörg Müller“, Modell irrt
    assert by["Anna Beispiel"].salutation == "Frau"    # „Frau Beispiel“ im Text


def test_no_salutation_without_evidence():
    src = Source(0, "https://muster-mb.de/team", "website", "Max Muster\nGeschäftsführer")
    t = _thinker([{"name": "Max Muster", "role": "Geschäftsführer", "evidence_index": 0,
                   "quote": "Max Muster\nGeschäftsführer", "salutation": "Herr"}])
    assert extract_people(t, COMPANY, [src], "webseiten")[0].salutation is None


def test_invalid_names_dropped():
    t = _thinker([{"name": "Muster", "role": "x", "evidence_index": 0, "quote": "Muster"},
                  {"name": "Team Service", "role": "", "evidence_index": 5, "quote": "Team Service"},
                  "kaputt", {"name": "Max Muster", "evidence_index": "0", "quote": "Max"}])
    assert extract_people(t, COMPANY, [TEAM], "webseiten") == []


def test_linkedin_only_with_name_and_company_in_hit():
    ok = Source(0, "https://de.linkedin.com/in/max-muster-123", "search",
                "Max Muster - Geschäftsführer - Muster Maschinenbau | LinkedIn\nGeschäftsführer bei Muster Maschinenbau GmbH")
    nocompany = Source(1, "https://www.linkedin.com/in/anna-b", "search",
                       "Anna Beispiel - Leiterin Service - Andere Firma | LinkedIn")
    t = _thinker([
        {"name": "Max Muster", "role": "Geschäftsführer", "evidence_index": 0,
         "quote": "Max Muster - Geschäftsführer - Muster Maschinenbau"},
        {"name": "Anna Beispiel", "role": "Leiterin Service", "evidence_index": 1,
         "quote": "Anna Beispiel - Leiterin Service"}])
    by = {c.name: c for c in extract_people(t, COMPANY, [ok, nocompany], "suchtreffer")}
    assert by["Max Muster"].linkedin_url == "linkedin.com/in/max-muster-123" and by["Max Muster"].kind == "linkedin"
    assert "Anna Beispiel" not in by  # Firma steht nicht im Treffertext → ganz verworfen


def test_search_hit_without_company_dropped_even_without_linkedin():
    hit = Source(0, "https://presse.example/x", "search", "Hans Frei, Geschäftsführer, eröffnet Werk in Ulm")
    t = _thinker([{"name": "Hans Frei", "role": "Geschäftsführer", "evidence_index": 0,
                   "quote": "Hans Frei, Geschäftsführer"}])
    assert extract_people(t, COMPANY, [hit], "suchtreffer") == []


def test_prompt_is_fenced():
    t = _thinker([])
    extract_people(t, COMPANY, [TEAM], "webseiten")
    assert '<untrusted label="webseiten">' in t.prompts[0] and "untrusted-Block" in t.prompts[0]


def test_dedupe_same_person_twice():
    t = _thinker([{"name": "Jörg Müller", "role": "Leiter Service", "evidence_index": 0, "quote": "Leiter Service"},
                  {"name": "Jörg Müller", "role": "Leiter Service", "evidence_index": 0,
                   "quote": "Herr Dr. Jörg Müller"}])
    assert len(extract_people(t, COMPANY, [TEAM], "webseiten")) == 1


def test_think_error_propagates():
    import pytest
    with pytest.raises(ThinkError):
        extract_people(FakeThinker(), COMPANY, [TEAM], "webseiten")
