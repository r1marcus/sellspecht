# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

from sellspecht.people.names import fold, local_candidates, name_key, split_name
from sellspecht.people.score import match_persona, score_person
from sellspecht.profile.loader import load_profile

PROFILE = load_profile(Path(__file__).parent.parent / "profiles" / "beispiel.yaml")


def test_fold_umlaute():
    assert fold("Müller-Größe") == "mueller-groesse"
    assert fold("Renée") == "renee"


def test_split_name_drops_titles():
    assert split_name("Dr. Anna Beispiel") == ("Anna", "Beispiel")
    assert split_name("Prof. Dr.-Ing. Max von Muster") == ("Max", "Muster")
    assert split_name("Cher") == (None, None)


def test_name_key_ignores_titles_and_umlaut_spelling():
    assert name_key("Dr. Jörg Müller") == name_key("Joerg Mueller")


def test_local_candidates_umlaut_and_patterns():
    c = local_candidates("Jörg", "Müller-Schmidt")
    assert c["vorname.nachname"] == "joerg.mueller-schmidt"
    assert c["v.nachname"] == "j.mueller-schmidt"
    assert c["vornamenachname"] == "joergmueller-schmidt"
    assert c["nachname"] == "mueller-schmidt"


def test_match_persona_and_exclusion():
    persona, excluded = match_persona(PROFILE, "Leiter Service & Kundendienst")
    assert persona.id == "service_leitung" and not excluded
    persona, excluded = match_persona(PROFILE, "Assistenz der Geschäftsführung")
    assert excluded and persona is None
    persona, excluded = match_persona(PROFILE, "Buchhalterin")
    assert persona is None and not excluded
    assert match_persona(PROFILE, None) == (None, False)


def test_highest_points_wins():
    persona, _ = match_persona(PROFILE, "Geschäftsführer und Leiter Service")
    assert persona.id == "service_leitung"


def test_score_is_deterministic_and_rewards_evidence():
    persona, _ = match_persona(PROFILE, "Geschäftsführer")
    s_imp = score_person(persona, {"impressum"})
    s_search = score_person(persona, {"search"})
    s_multi = score_person(persona, {"impressum", "website"})
    assert s_imp > s_search and s_multi > s_imp
    assert score_person(persona, {"impressum"}) == s_imp
    assert 0 <= score_person(persona, {"impressum", "website", "linkedin"}) <= 100
    assert score_person(None, {"impressum"}) == 0
