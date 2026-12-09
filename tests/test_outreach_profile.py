# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import pytest
import yaml

from sellspecht.profile.loader import ProfileError, load_profile
from sellspecht.profile.outreach import OutreachSpec

EXAMPLE = Path(__file__).parent.parent / "profiles" / "beispiel.yaml"


def _write(tmp_path, outreach: dict) -> Path:
    data = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    data["outreach"] = outreach
    p = tmp_path / "p.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return p


def test_default_is_empty_and_safe():
    spec = OutreachSpec()
    assert spec.channels == []
    assert spec.approval_for("linkedin", "fu1") == "human"
    assert spec.approval_for("email", "first") == "human"
    assert spec.followup_days == [7, 14]


def test_existing_profile_without_outreach_still_loads(tmp_path):
    data = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    data.pop("outreach", None)
    p = tmp_path / "p.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    assert load_profile(p).outreach.channels == []


def test_example_profile_has_outreach_section():
    spec = load_profile(EXAMPLE).outreach
    assert spec.channels  # Beispiel zeigt Kanäle
    assert spec.sender.name


def test_qc_allowed_for_linkedin_followups(tmp_path):
    p = _write(tmp_path, {"channels": ["linkedin"], "approval": {"linkedin": {"fu1": "qc", "fu2": "qc"}}})
    spec = load_profile(p).outreach
    assert spec.approval_for("linkedin", "fu1") == "qc"
    assert spec.approval_for("linkedin", "first") == "human"


@pytest.mark.parametrize("channel,step", [("linkedin", "first"), ("linkedin", "connect"),
                                          ("email", "first"), ("email", "fu1"), ("email", "fu2")])
def test_loader_rejects_qc_for_first_messages_and_email(tmp_path, channel, step):
    p = _write(tmp_path, {"channels": [channel], "approval": {channel: {step: "qc"}}})
    with pytest.raises(ProfileError, match="Mensch"):
        load_profile(p)


def test_unknown_approval_value_rejected(tmp_path):
    p = _write(tmp_path, {"channels": ["linkedin"], "approval": {"linkedin": {"fu1": "llm"}}})
    with pytest.raises(ProfileError):
        load_profile(p)


def test_max_length_defaults_and_override():
    spec = OutreachSpec(max_length={"linkedin": {"first": 500}})
    assert spec.max_length_for("linkedin", "first") == 500
    assert spec.max_length_for("email", "first") > 500


def test_send_window_validation():
    with pytest.raises(ValueError):
        OutreachSpec(send_window={"start": "18:00", "end": "08:00"})
