# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import pytest
import yaml

from sellspecht.profile.loader import ProfileError, load_profile

BEISPIEL = Path(__file__).parent.parent / "profiles" / "beispiel.yaml"


def _raw():
    return yaml.safe_load(BEISPIEL.read_text())


def _write(tmp_path, data):
    p = tmp_path / "p.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True))
    return p


def test_beispiel_loads():
    p = load_profile(BEISPIEL)
    assert p.fit.max_total == 100
    assert "stellenabbau" in p.signals and p.signals["insolvenz"].kind == "exclude"


def test_duplicate_row_id(tmp_path):
    d = _raw()
    d["fit"]["components"][0]["rows"].append(dict(d["fit"]["components"][0]["rows"][0]))
    with pytest.raises(ProfileError):
        load_profile(_write(tmp_path, d))


def test_hard_rule_unknown_component(tmp_path):
    d = _raw()
    d["fit"]["hard_rules"][0]["when_component"] = "gibtsnicht"
    with pytest.raises(ProfileError):
        load_profile(_write(tmp_path, d))


def test_weight_out_of_range(tmp_path):
    d = _raw()
    d["signals"]["stelle_service"]["weight"] = 1.5
    with pytest.raises(ProfileError) as e:
        load_profile(_write(tmp_path, d))
    assert "weight" in str(e.value)
