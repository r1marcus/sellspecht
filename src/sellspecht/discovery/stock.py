# SPDX-License-Identifier: AGPL-3.0-or-later
"""Vorratssteuerung: nur nachsuchen, wenn der Vorrat an guten Firmen knapp wird."""

from sellspecht.db.store import Store
from sellspecht.profile.model import Profile

UNSCORED_WEIGHT = 0.5  # unbewertete Firmen zählen halb – nicht jede wird passen


def stock_days(store: Store, profile: Profile) -> float:
    good = 0.0
    for company in store.list_companies():
        if company["status"] in ("new", "enriched"):
            good += UNSCORED_WEIGHT
        elif company["status"] == "scored":
            score = store.latest_score(company["company_id"])
            if score and score["fit"] >= profile.priority.min_fit_for_stock:
                good += 1
    return good / (profile.discovery.weekly_quota / 7)


def needs_discovery(store: Store, profile: Profile) -> bool:
    return stock_days(store, profile) < profile.discovery.min_stock_days
