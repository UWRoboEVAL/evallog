"""Test for decision rules (STA-6) in evallog.stats.decision.

decide_step(lower, upper, delta) looks at one interval for the
difference (new policy minus baseline, on the -1 to 1 scale) and returns the
first rule that holds, or ``None`` when no rule holds yet.

Rules, checked in this order, all with strict inequalities:

1. "no meaningful difference": -delta < lower and upper < delta
2. "new policy is better":     lower > 0
3. "baseline is better":       upper < 0

It refuses an interval with lower above upper, or with a NaN bound, by
raising ``ValueError`` (spec, Failure behavior).
"""

import math

import pytest

from evallog.replay import (
    DECISION_BASELINE_BETTER,
    DECISION_NEW_BETTER,
    DECISION_NO_DIFF,
)
from evallog.stats.decision import decide_step

DELTA = 0.10
VALID_RESULTS = (
    DECISION_NO_DIFF,
    DECISION_NEW_BETTER,
    DECISION_BASELINE_BETTER,
    None
)

# Every interval [lower, upper] with both ends on a 0.05 grid from -1 to 1.
GRID = [k / 20 for k in range(-20, 21)]
INTERVALS = [(lower, upper) for lower in GRID for upper in GRID if lower <= upper]


# ----- smoke -----

def test_runs():
    """
    author: Kevinma0215
    reviewer: 15abhishek
    category: smoke test

    A typical interval from the middle of a study.
    Expected: no exception, and one of the four allowed results.
    """
    assert decide_step(-0.05, 0.05, DELTA) in VALID_RESULTS



# ----- one-shot -----

@pytest.mark.parametrize(
    ("lower", "upper", "expected"),
    [
        # The three STA-6 rows of the Checks table in the component spec.
        (0.02, 0.08, DECISION_NO_DIFF),
        (0.04, 0.21, DECISION_NEW_BETTER),
        (-0.30, -0.05, DECISION_BASELINE_BETTER),
        # Mirror of the first row: rule 1 also wins over rule 3 (upper < 0).
        (-0.08, -0.02, DECISION_NO_DIFF),
        # Contains 0 and is wider than +/-delta, so no rule holds yet.
        (-0.05, 0.20, None),
    ],
)
def test_known_intervals(lower, upper, expected):
    """
    author: Kevinma0215
    reviewer: 15abhishek
    category: one-shot test

    Expected: the result written in each row.
    """
    assert decide_step(lower, upper, DELTA) == expected


    
# ----- edge -----

def test_inverted_interval():
    """
    author: Kevinma0215
    reviewer: 15abhishek
    category: edge test

    Expected: ValueError, because lower is above upper.
    """
    with pytest.raises(ValueError, match="greater than upper"):
        decide_step(0.30, 0.10, DELTA)


@pytest.mark.parametrize(
    ("lower", "upper"),
    [
        (math.nan, 0.10),
        (-0.10, math.nan),
        (math.nan, math.nan),
    ],
)
def test_nan(lower, upper):
    """
    author: Kevinma0215
    reviewer: 15abhishek
    category: edge test

    Expected: ValueError, because a bound is NaN.
    """
    with pytest.raises(ValueError, match="NaN"):
        decide_step(lower, upper, DELTA)



# ----- pattern tests -----

# The rules split all intervals into four regions. Each test takes every grid
# interval in one region and checks the result. The grid includes intervals
# that end exactly at 0 and at +/-delta, so the strict inequalities are
# checked too. Two deltas show the result follows the delta passed in.


@pytest.mark.parametrize("delta", [0.10, 0.25])
def test_no_difference(delta):
    """
    author: Kevinma0215
    reviewer: 15abhishek
    category: pattern test

    Region: -delta < lower and upper < delta.
    Expected: "no meaningful difference".
    """
    region = [(lo, hi) for lo, hi in INTERVALS if -delta < lo and hi < delta]
    for lower, upper in region:
        assert decide_step(lower, upper, delta) == DECISION_NO_DIFF, (lower, upper)


@pytest.mark.parametrize("delta", [0.10, 0.25])
def test_new_better(delta):
    """
    author: Kevinma0215
    reviewer: 15abhishek
    category: pattern test

    Region: lower > 0 and upper >= delta.
    Expected: "new policy is better".
    """
    region = [(lo, hi) for lo, hi in INTERVALS if lo > 0 and hi >= delta]
    for lower, upper in region:
        assert decide_step(lower, upper, delta) == DECISION_NEW_BETTER, (lower, upper)


@pytest.mark.parametrize("delta", [0.10, 0.25])
def test_baseline_better(delta):
    """
    author: Kevinma0215
    reviewer: 15abhishek
    category: pattern test

    Region: upper < 0 and lower <= -delta.
    Expected: "baseline is better".
    """
    region = [(lo, hi) for lo, hi in INTERVALS if hi < 0 and lo <= -delta]
    for lower, upper in region:
        assert decide_step(lower, upper, delta) == DECISION_BASELINE_BETTER, (
            lower,
            upper,
        )


@pytest.mark.parametrize("delta", [0.10, 0.25])
def test_none(delta):
    """
    author: Kevinma0215
    reviewer: 15abhishek
    category: pattern test

    Region: lower <= 0 <= upper, and lower <= -delta or upper >= delta.
    Expected: None (no rule holds yet).
    """
    region = [
        (lo, hi)
        for lo, hi in INTERVALS
        if lo <= 0 <= hi and (lo <= -delta or hi >= delta)
    ]
    for lower, upper in region:
        assert decide_step(lower, upper, delta) is None, (lower, upper)