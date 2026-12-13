"""Tests for the betting confidence sequence (STA-5) in ``evallog.stats.cs``.

What ``betting_cs`` does
------------------------
``betting_cs(z, alpha)`` takes values that are already on the 0 to 1 scale
and returns the interval (``lower``, ``upper``) for their true mean after
each value. The chance that any interval misses the true mean is at most
``alpha``. Details: the docstrings in ``evallog/stats/cs.py``.

Words used in this file
-----------------------
- step: step i is "after the first i values". Steps count from 1.
- interval: ``lower`` and ``upper`` at one step.
- a step's own interval: the interval from the data up to that step alone.
- shared part: the part of a step's own interval that also lies in every
  earlier interval (the "running intersection").
- empty shared part: no value lies in all intervals so far. This happens
  when the mean of the data changes. The docstring of ``betting_cs`` says
  what it returns then.

What this file tests
--------------------
The requirements are in ``design/component_spec.md``, section "Statistics
engine" (Parts, Failure behavior and Checks).

- ``test_runs`` (smoke, 1 case): it runs and returns one lower and one upper
  limit per value.
- ``test_matches_confseq`` (one-shot, 7 cases): the numbers equal confseq
  within 1e-6 (Checks, STA-5). The "drift" case also checks that an empty
  shared part gives the step's own interval (Failure behavior).
- ``test_widens_after_drift`` (one-shot, 1 case): the interval widens at the
  step where the shared part first becomes empty.
- ``test_no_values`` (one-shot, 1 case): no values give two empty arrays.
- ``test_value_out_of_range`` (edge, 3 cases): a value outside 0 to 1, or
  NaN, raises ``ValueError``.
- ``test_bad_alpha`` (edge, 5 cases): an ``alpha`` that is not above 0 and
  below 1 raises ``ValueError``.
- ``test_limits_in_order`` (pattern, 66 cases): 0 <= lower <= upper <= 1 at
  every step (Checks, STA-8).
- ``test_never_widens`` (pattern, 66 cases): the interval never widens
  (Checks, STA-8).

150 cases in total. The four categories follow the course definitions:
smoke (it runs), one-shot (known input, known output), edge (input that
must raise; the type and the message are checked) and pattern (a property
that follows from the calculation, checked over the whole range of inputs).

Not tested here
---------------
- "The error rate is at most alpha" (STA-9). That is a statement about
  chance, so it needs many simulated runs: the simulation tests.
- ``alpha`` divided by the number of comparisons, and the mapping between
  differences (-1 to 1) and values (0 to 1): the tests of
  ``evaluate_sequence``.
- A step where every candidate mean is ruled out. It was seen only for
  ``alpha`` near 0.9 or above; evallog allows at most 0.20.

Reference values
----------------
``fixtures/confseq_betting_cs.json`` holds the inputs and the expected
results of ``test_matches_confseq``. They come from confseq 0.0.11, the
package by the authors of the method:
``betting_cs(x, alpha=alpha, running_intersection=True)``, all other
arguments at their defaults. ``fixtures/make_confseq_fixtures.py`` wrote the
file. pytest never runs that script, and confseq is not a dependency of
evallog.

The tolerance is 1e-6 because the limits lie on a grid with step 0.001: a
real error is at least 0.001, and 1e-6 only absorbs rounding (the file
stores six decimals).

Run with ``pytest tests/stats/test_cs.py``.
"""

import json
from pathlib import Path

import numpy as np
import pytest

from evallog.stats.cs import betting_cs

FIXTURE_FILE = Path(__file__).parent / "fixtures" / "confseq_betting_cs.json"
# One dict per reference case: name, alpha, x (the input), lower, upper.
CASES = json.loads(FIXTURE_FILE.read_text(encoding="utf-8"))["cases"]

# Inputs for the pattern tests: 3 kinds x 11 means x 2 alphas = 66 inputs.
# The kinds are the values evallog really sees (see ``draws``).
KINDS = ["0 or 1", "0, 0.5 or 1", "any value"]
# Means across the whole range, including both ends.
MEANS = [k / 10 for k in range(11)]
# 0.05 is the usual alpha; 0.0025 is 0.05 shared by 20 comparisons.
ALPHAS = [0.05, 0.0025]


def draws(kind, mean):
    """Return 150 values of one kind whose true mean is ``mean``.

    The seed is fixed, so every run of the tests uses the same values.
    With mean 0 every value is 0, and with mean 1 every value is 1.

    - "0 or 1": 1 with probability ``mean``, else 0 (a loss or a win).
    - "0, 0.5 or 1": the average of two "0 or 1" draws, like the differences
      of a success metric (loss, tie, win).
    - "any value": spread evenly around ``mean``, as far as 0 and 1 allow,
      like the differences of a progress metric. Mean 0.3 gives values from
      0 to 0.6.
    """
    rng = np.random.default_rng(583)
    if kind == "0 or 1":
        return (rng.random(150) < mean).astype(float)
    if kind == "0, 0.5 or 1":
        first = (rng.random(150) < mean).astype(float)
        second = (rng.random(150) < mean).astype(float)
        return (first + second) / 2
    reach = min(mean, 1 - mean)
    return np.round(mean + reach * (2 * rng.random(150) - 1), 3)


# ---- smoke ----


def test_runs():
    """Smoke: ``betting_cs`` runs on ordinary input.

    What: one call with typical values.
    Why: if this fails, no other test in this file means anything. It
        catches an import error or a crash.
    How: four values (a tie, a win, a loss, a win) with alpha 0.05.
    Expected: no exception, and ``lower`` and ``upper`` hold four numbers
        each. The numbers themselves are not checked here.
    """
    lower, upper = betting_cs([0.5, 1.0, 0.0, 1.0], 0.05)
    assert len(lower) == 4
    assert len(upper) == 4


# ---- one-shot ----


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_matches_confseq(case):
    """One-shot: the limits equal the confseq reference at every step.

    What: the numbers that ``betting_cs`` returns (spec Checks, STA-5).
    Why: this is the only test that checks the numbers themselves. A wrong
        bet size, cap, threshold or grid shows up here.
    How: one case per data set in the reference file.

        - success: 120 values of 0, 0.5 or 1, alpha 0.05. Typical data of
          a success metric.
        - success, alpha / 20: the same values, alpha 0.0025. The alpha
          used with 20 comparisons.
        - progress: 100 values anywhere from 0 to 1, alpha 0.05. Typical
          data of a progress metric.
        - 500 values, alpha 0.01: a longer run and a third alpha.
        - all ties: 60 values of 0.5. Data without any variation.
        - all wins: 40 values of 1. The upper limit stays at 1.
        - drift: 50 values of 0, then 150 values of 1, alpha 0.05. The
          shared part is empty from step 155 on (46 steps), and the
          reference holds each step's own interval there.

    Expected: every ``lower`` and ``upper`` is within 1e-6 of the stored
        value.
    """
    lower, upper = betting_cs(case["x"], case["alpha"])
    np.testing.assert_allclose(lower, case["lower"], rtol=0, atol=1e-6)
    np.testing.assert_allclose(upper, case["upper"], rtol=0, atol=1e-6)


def test_widens_after_drift():
    """One-shot: when the mean changes, the interval widens at the right step.

    What: the step at which ``betting_cs`` starts to return a step's own
        interval because the shared part is empty (spec Failure behavior).
    Why: ``evallog status`` warns the user when it sees the interval widen.
        So the widening must appear exactly where the shared part first
        becomes empty, and not before.
    How: 50 values of 0, then 150 values of 1, alpha 0.05. In the confseq
        reference the shared part is first empty at step 155: step 154 is
        0.133 to 0.133 and step 155 is 0.134 to 0.514. ``widened[i]`` is
        True when step i + 2 is wider than step i + 1, so ``widened[153]``
        is about step 155.
    Expected: no widening at steps 2 to 154, and widening at step 155.
    """
    lower, upper = betting_cs([0.0] * 50 + [1.0] * 150, 0.05)
    widened = (np.diff(lower) < 0) | (np.diff(upper) > 0)
    assert not widened[:153].any()  # steps 2 to 154
    assert widened[153]  # step 155


def test_no_values():
    """One-shot: no values give no intervals.

    What: the result for an empty input (spec Parts and Failure behavior).
    Why: the caller should not need a special case for "no data yet".
    How: an empty list with alpha 0.05.
    Expected: no exception, and ``lower`` and ``upper`` are empty.
    """
    lower, upper = betting_cs([], 0.05)
    assert len(lower) == 0
    assert len(upper) == 0


# ---- edge ----


@pytest.mark.parametrize("value", [1.2, -0.1, float("nan")])
def test_value_out_of_range(value):
    """Edge: a value that is not between 0 and 1 is refused.

    What: the check of the values (spec Failure behavior).
    Why: the method is only valid for values from 0 to 1. A wrong value
        must stop the run; it must not give a wrong interval without notice.
    How: the input ``[0.5, value, 0.5]`` with one bad value: 1.2 (too
        large), -0.1 (too small) and NaN. NaN is here because it fails every
        comparison, so a check written as "value < 0 or value > 1" would let
        it through.
    Expected: ``ValueError`` with "between 0 and 1" in the message.
    """
    with pytest.raises(ValueError, match="between 0 and 1"):
        betting_cs([0.5, value, 0.5], 0.05)


@pytest.mark.parametrize("alpha", [0, 1, -0.05, 1.5, float("nan")])
def test_bad_alpha(alpha):
    """Edge: an alpha that is not above 0 and below 1 is refused.

    What: the check of ``alpha`` (spec Failure behavior).
    Why: alpha is the allowed error rate. With 0 nothing could ever be
        ruled out, and 1 or more is not an error rate.
    How: valid values with a bad alpha: 0 and 1 (the ends are not allowed),
        -0.05, 1.5 and NaN. NaN is here for the same reason as in
        ``test_value_out_of_range``.
    Expected: ``ValueError`` with "alpha" in the message.
    """
    with pytest.raises(ValueError, match="alpha"):
        betting_cs([0.5, 1.0], alpha)


# ---- pattern ----
# Each test runs on the 66 inputs described at KINDS, MEANS and ALPHAS.


@pytest.mark.parametrize("alpha", ALPHAS)
@pytest.mark.parametrize("mean", MEANS)
@pytest.mark.parametrize("kind", KINDS)
def test_limits_in_order(kind, mean, alpha):
    """Pattern: every interval is a real interval inside 0 to 1.

    What: 0 <= lower <= upper <= 1 at every step (spec Checks, STA-8).
    Why: ``decide_step`` refuses an interval with lower above upper, and a
        limit outside 0 to 1 would become a difference outside -1 to 1.
    How: 66 inputs of 150 values: 3 kinds x 11 means x 2 alphas (see
        ``draws``).
    Expected: the three inequalities hold at all 150 steps of every input.
    """
    lower, upper = betting_cs(draws(kind, mean), alpha)
    assert np.all(0 <= lower)
    assert np.all(lower <= upper)
    assert np.all(upper <= 1)


@pytest.mark.parametrize("alpha", ALPHAS)
@pytest.mark.parametrize("mean", MEANS)
@pytest.mark.parametrize("kind", KINDS)
def test_never_widens(kind, mean, alpha):
    """Pattern: the interval never widens while the shared part is not empty.

    What: ``lower`` never goes down and ``upper`` never goes up (spec
        Checks, STA-8).
    Why: each interval is cut down to the part it shares with all earlier
        intervals, so more data can only narrow it.
    How: the same 66 inputs as ``test_limits_in_order``. ``np.diff`` gives
        the change from each step to the next. The property holds only
        while the shared part is not empty. That is true for all 66 inputs
        (checked with confseq); ``test_widens_after_drift`` covers the other
        case.
    Expected: no change of ``lower`` is below 0, and no change of ``upper``
        is above 0.
    """
    lower, upper = betting_cs(draws(kind, mean), alpha)
    assert np.all(np.diff(lower) >= 0)
    assert np.all(np.diff(upper) <= 0)
