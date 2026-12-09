# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import yaml
from pydantic import ValidationError

from sellspecht.profile.model import Profile


class ProfileError(ValueError):
    """Profil-Datei ist ungültig."""


def load_profile(path: str | Path) -> Profile:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise ProfileError(f"{path}: {e}") from e
    try:
        profile = Profile.model_validate(data)
    except ValidationError as e:
        details = "; ".join(f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors())
        raise ProfileError(f"{path}: {details}") from e
    _add_core_deductions(profile)
    return profile


CORE_DEDUCTIONS = (
    ("kein_unternehmen", "Keine Firma als Zielkunde: Medien/Nachrichten, Portal, Verzeichnis, Behörde, Verband, "
                         "Forschungsinstitut, Forum, Spiele- oder Shop-Plattform", -100),
)


def _add_core_deductions(profile: Profile) -> None:
    """Abzüge, die jedes Profil braucht – Suchtreffer sind oft keine Firmen."""
    from sellspecht.profile.model import Deduction
    have = {d.id for d in profile.fit.deductions}
    for did, label, points in CORE_DEDUCTIONS:
        if did not in have:
            profile.fit.deductions.append(Deduction(id=did, label=label, points=points))
