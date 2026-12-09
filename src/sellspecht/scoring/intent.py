# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anlass-Wert: aktuelle, belegte Signale mit Zeitverfall."""

import math
from datetime import UTC, datetime

from sellspecht.profile.model import Profile


def _aware(ts: datetime) -> datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def compute_intent(profile: Profile, observations: list[dict], now: datetime) -> tuple[int, list[dict]]:
    latest: dict[str, dict] = {}
    for obs in observations:
        code = obs["signal_code"]
        if code not in profile.signals or profile.signals[code].kind != "intent":
            continue
        if code not in latest or _aware(obs["observed_at"]) > _aware(latest[code]["observed_at"]):
            latest[code] = obs
    contributions = []
    total = 0.0
    for code, obs in latest.items():
        spec = profile.signals[code]
        age_days = max(0.0, (now - _aware(obs["observed_at"])).total_seconds() / 86400)
        value = spec.weight * obs["confidence"] * 0.5 ** (age_days / spec.half_life_days)
        total += value
        contributions.append({"code": code, "contribution": round(value, 6), "age_days": round(age_days, 1),
                              "evidence_url": obs.get("evidence_url"), "value": obs.get("value")})
    contributions.sort(key=lambda c: -c["contribution"])
    score = 0 if total <= 0 else min(100, round(100 * (1 - math.exp(-total))))
    return score, contributions
