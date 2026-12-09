# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from sellspecht.evaluation.metrics import average_ranks, precision_at_k, spearman, tercile_hit_rates


def test_average_ranks_with_ties():
    assert average_ranks([10, 20, 20, 30]) == [1.0, 2.5, 2.5, 4.0]


def test_spearman_perfect_and_inverse():
    assert spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert spearman([1, 2, 3, 4], [40, 30, 20, 10]) == pytest.approx(-1.0)


def test_spearman_with_ties_is_pearson_on_average_ranks():
    # Ränge x: 1 2.5 2.5 4 5 6, y: 2 1 3.5 3.5 6 5 → Σdxdy = 13.75, Σdx² = Σdy² = 17
    x = [1, 2, 2, 3, 4, 5]
    y = [2, 1, 3, 3, 5, 4]
    assert spearman(x, y) == pytest.approx(13.75 / 17, abs=1e-12)


def test_spearman_undefined_cases():
    assert spearman([1, 2], [1, 2]) is None          # zu wenige Paare
    assert spearman([1, 1, 1], [1, 2, 3]) is None    # keine Streuung


def test_precision_at_k():
    good = [True, False, True, True, False]
    assert precision_at_k(good, 2) == 0.5
    assert precision_at_k(good, 10) is None  # k größer als Stichprobe


def test_tercile_hit_rates():
    good = [True, True, False, True, False, False, False, False, True]
    assert tercile_hit_rates(good) == [pytest.approx(2 / 3), pytest.approx(1 / 3), pytest.approx(1 / 3)]
    assert tercile_hit_rates([True, False]) == []
