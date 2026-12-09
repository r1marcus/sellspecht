# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import pytest
from pydantic import ValidationError

from sellspecht.profile.loader import load_profile
from sellspecht.profile.model import Profile
from sellspecht.profile.personas import PersonaSpec, PersonasSpec

BEISPIEL = Path(__file__).parent.parent / "profiles" / "beispiel.yaml"


def test_profile_without_personas_stays_valid():
    data = load_profile(BEISPIEL).model_dump()
    data.pop("personas")
    p = Profile.model_validate(data)
    assert p.personas.roles == [] and p.personas.exclude_keywords == []


def test_beispiel_has_personas():
    p = load_profile(BEISPIEL)
    ids = [r.id for r in p.personas.roles]
    assert "geschaeftsfuehrung" in ids and len(ids) >= 3
    assert "azubi" in [k.lower() for k in p.personas.exclude_keywords]


def test_persona_validation():
    with pytest.raises(ValidationError):
        PersonaSpec(id="a", label="A", keywords=[], decision_level="gf", points=50)
    with pytest.raises(ValidationError):
        PersonaSpec(id="a", label="A", keywords=["x"], decision_level="gf", points=150)
    with pytest.raises(ValidationError):
        r = PersonaSpec(id="a", label="A", keywords=["x"], decision_level="gf", points=50)
        PersonasSpec(roles=[r, r])
    with pytest.raises(ValidationError):
        PersonaSpec(id="a", label="A", keywords=["x"], decision_level="kaiser", points=50)
