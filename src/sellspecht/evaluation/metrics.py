# SPDX-License-Identifier: AGPL-3.0-or-later
"""Kennzahlen für die Abnahme – ohne numpy/scipy."""

import math
from collections.abc import Sequence


def average_ranks(values: Sequence[float]) -> list[float]:
    """Ränge ab 1; gleiche Werte bekommen den Durchschnittsrang (Ties)."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def spearman(x: Sequence[float], y: Sequence[float]) -> float | None:
    """Spearman-Rangkorrelation als Pearson-Korrelation der Durchschnittsränge (korrekt bei Ties).
    None, wenn weniger als 3 Paare oder eine Seite keine Streuung hat."""
    if len(x) != len(y):
        raise ValueError("x und y müssen gleich lang sein")
    if len(x) < 3:
        return None
    rx, ry = average_ranks(x), average_ranks(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if sxx == 0 or syy == 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def precision_at_k(good_by_rank: Sequence[bool], k: int) -> float | None:
    """Anteil „gut“ unter den ersten k (Liste ist schon nach Score absteigend sortiert)."""
    if k <= 0 or len(good_by_rank) < k:
        return None
    return sum(good_by_rank[:k]) / k


def tercile_hit_rates(good_by_rank: Sequence[bool]) -> list[float]:
    """Anteil „gut“ im oberen, mittleren und unteren Drittel (nach Score sortiert). Leer bei < 3."""
    n = len(good_by_rank)
    if n < 3:
        return []
    cuts = [0, round(n / 3), round(2 * n / 3), n]
    return [sum(good_by_rank[a:b]) / (b - a) for a, b in zip(cuts, cuts[1:])]
