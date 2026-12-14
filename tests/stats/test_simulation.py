"""Simulation checks for the error rate of the statistics engine (STA-9).

What the code does
------------------
``betting_cs(z, alpha)`` (``evallog/stats/cs.py``) gives an interval for the
true mean of values from 0 to 1 after each value. The promise: the chance
that the interval misses the true mean at any step is at most ``alpha``,
however often it is checked. ``evaluate_sequence`` (``evallog/stats/engine.py``)
turns those intervals into a decision for one comparison. Its promise: when
the two policies are equal, a winner is called in at most ``alpha`` of the
studies, however many pairs are looked at.

A promise about chance cannot be checked with one input. These tests make
1,000 simulated runs for each case and count the runs that go wrong.

Words used in this file
-----------------------
- run: one simulated sequence of values, or one simulated study.
- miss: the interval is wrong at some step: its lower limit is above the
  true mean, or its upper limit is below it.
- winner: the decision "new policy is better" or "baseline is better".
- false winner: a winner when the two policies are equal.
- wrong call: a decision that is not right for the true difference.
- difference: one pair's new outcome minus the baseline outcome, from -1 to 1.
- K: ``num_comparisons``, the number of comparisons in the study. Each
  comparison is checked at alpha / K (Bonferroni).
- allowed errors: the most runs out of 1,000 that may go wrong (see
  ``allowed_errors``).
- peeking interval: the textbook confidence interval for a fixed number of
  values, recomputed after every value. It is the mistake this project
  exists to avoid.

What this file tests
--------------------
The requirements are in ``design/component_spec.md``, section "Statistics
engine" (Checks, STA-9). The spec rows are "1,000 simulated sequences with a
known mean: the interval misses the true mean at some step in at most alpha
of them, within simulation error" and "1,000 simulated studies of two equal
policies: a winner is called in at most alpha of them, within simulation
error".

- ``test_cs_holds_true_mean`` (pattern, 4 cases): the interval of
  ``betting_cs`` holds the true mean at every step in all but the allowed
  number of 1,000 runs (Checks, STA-9).
- ``test_equal_policies_rarely_get_a_winner`` (pattern, 3 cases): between
  equal policies, ``evaluate_sequence`` names a winner in no more than the
  allowed number of 1,000 studies (Checks, STA-9).
- ``test_family_rarely_gets_a_winner`` (pattern, 1 case): with K = 4 equal
  comparisons, some winner appears in no more than the allowed number of
  1,000 studies (Checks, STA-9).
- ``test_different_policies_rarely_wrong`` (pattern, 1 case): when the true
  difference is exactly delta, a wrong call is made in no more than the
  allowed number of 1,000 studies (added: not in the spec's Checks table).
- ``test_check_catches_peeking_interval`` (control, 1 case): the miss
  counting and its limit fail for a peeking interval.
- ``test_check_catches_peeking_engine`` (control, 1 case): the winner
  counting and its limit fail when ``evaluate_sequence`` uses a peeking
  interval.

11 cases in total. Pattern means a property that must hold for every input,
checked over many inputs. Control means a check of the check: it must be able
to fail.

How the data are made
---------------------
Each test makes its own random generator with the fixed seed ``SEED`` and
draws all its runs from it, one draw per run, in order. So every run of the
tests gives the same counts. Each case has ``RUNS`` = 1,000 runs, as the spec
says. The count each test got is written in its Expected.

Success data are 0 or 1. Progress data are anywhere from 0 to 1. For
evaluate_sequence the data are the pairs' differences, drawn directly (see
``draw_differences``).

These tests are slow: about 45 seconds in all. They carry the ``slow``
marker. Skip them locally with ``pytest -m "not slow"``.

What a pass shows, and what it does not
---------------------------------------
A pass shows that the error rate is not far above alpha. It cannot show a
small excess: 1,000 runs cannot tell an error rate of 0.05 from 0.06.
Checked on 2026-12-13 by breaking the code on purpose, one change at a
time:

- caught: alpha doubled inside ``betting_cs``; K ignored; the sign of the
  differences flipped; "no meaningful difference" with "or" in place of
  "and", or with twice delta; a winner already at lower > -0.05.
- not caught here, caught by ``test_cs.py`` instead: the interval not
  widened by one grid step; the bet using the current value. Both change
  the interval a little, and the confseq numbers catch that.
- not caught, and not an error: no running intersection. The guarantee
  holds without it.

With four other seeds, every count stayed far below its limit (largest:
133 of 240 and 9 of 73), so the passes do not depend on a lucky seed.

Not tested here
---------------
- The numbers of the interval: ``test_cs.py`` (against confseq). The exact
  alpha / K passed to ``betting_cs``: ``test_engine.py``
  (``test_alpha_divided``). The decision rules: ``test_decision.py``.
- Data whose mean drifts over time, or pairs that depend on each other. The
  guarantee assumes every pair has the same expected difference given the
  past. With drift there is no single "true mean".
- ``fdr`` (e-BH): not supported yet.
- How much earlier the method stops than a fixed plan. That is for the
  report, not a pass/fail check.

Run with ``pytest tests/stats/test_simulation.py``.
"""

import math
from datetime import UTC, datetime

import numpy as np
import pytest
import scipy.stats

from evallog.replay import (
    DECISION_BASELINE_BETTER,
    DECISION_NEW_BETTER,
    DECISION_NO_DIFF,
    PairedTrial,
)
from evallog.stats import engine, evaluate_sequence
from evallog.stats.cs import betting_cs

pytestmark = pytest.mark.slow

RUNS = 1000
SEED = 583
# The two decisions that name a winner.
WINNERS = {DECISION_NEW_BETTER, DECISION_BASELINE_BETTER}


def allowed_errors(alpha):
    """Return the most runs out of ``RUNS`` that may go wrong at ``alpha``.

    If the true error rate were exactly alpha, more than this many of 1,000
    runs would go wrong with chance at most 0.1%. So a count above it means
    the error rate is above alpha, not bad luck. It is 73 for alpha 0.05 and
    240 for alpha 0.2.
    """
    return int(scipy.stats.binom.ppf(0.999, RUNS, alpha))


def ever_misses(lower, upper, mean):
    """Return True if the interval misses ``mean`` at some step.

    ``lower`` and ``upper`` are numpy arrays, one value per step. A miss at
    a step is ``lower > mean`` or ``upper < mean``.
    """
    return bool(np.any(lower > mean) or np.any(upper < mean))


def draw_differences(rng, n, p_lose, p_tie, p_win):
    """Return ``n`` random differences: -1, 0 or 1.

    One pair's difference is the new outcome minus the baseline outcome for
    success data. It is -1 with chance ``p_lose``, 0 with ``p_tie`` and 1
    with ``p_win``. Its mean is ``p_win - p_lose``. Making the differences
    directly is enough, because ``evaluate_sequence`` reads only
    ``difference``. Independent successes at rate r give
    ``p_lose = p_win = r (1 - r)``. Pairs that share an init state succeed or
    fail together more often, which shows up as more ties.
    """
    return rng.choice([-1.0, 0.0, 1.0], size=n, p=[p_lose, p_tie, p_win])


def make_pairs(differences):
    """Return one ``PairedTrial`` per difference, numbered from 1.

    ``evaluate_sequence`` only reads ``difference``; the other fields are
    fillers that make a valid ``PairedTrial``.
    """
    return [
        PairedTrial(
            pair_id=str(number),
            task="task",
            baseline_outcome=0.0,
            policy_outcome=0.0,
            difference=difference,
            completed_at=datetime(2026, 12, 1, tzinfo=UTC),
            baseline_trial_id=f"baseline-{number}",
            policy_trial_id=f"policy-{number}",
        )
        for number, difference in enumerate(differences, start=1)
    ]


def run_engine(differences, alpha, delta, max_trials, num_comparisons=1):
    """Return the decision of ``evaluate_sequence`` for ``differences``.

    The correction is "fwer". ``differences`` is a numpy array or a list.
    """
    result = evaluate_sequence(
        make_pairs([float(d) for d in differences]),
        alpha=alpha,
        delta=delta,
        max_trials=max_trials,
        num_comparisons=num_comparisons,
        correction="fwer",
    )
    return result.decision


def peeking_interval(z, alpha, sd):
    """Return the fixed-sample interval, recomputed after every value.

    At step t it is the running mean of ``z`` after t values, plus and minus
    ``norm.ppf(1 - alpha / 2) * sd / sqrt(t)``, clipped to 0 to 1. ``sd`` is
    the true standard deviation of one value. It is known, so the only flaw
    is the repeated looking. Returns (lower, upper) as numpy arrays.
    """
    z = np.asarray(z, dtype=float)
    steps = np.arange(1, len(z) + 1)
    mean = np.cumsum(z) / steps
    half = scipy.stats.norm.ppf(1 - alpha / 2) * sd / np.sqrt(steps)
    return np.clip(mean - half, 0.0, 1.0), np.clip(mean + half, 0.0, 1.0)


def draw_success_half(rng, n):
    """Return ``n`` successes (0 or 1) at rate 0.5."""
    return rng.binomial(1, 0.5, n).astype(float)


def draw_success_high(rng, n):
    """Return ``n`` successes (0 or 1) at rate 0.9."""
    return rng.binomial(1, 0.9, n).astype(float)


def draw_ties(rng, n):
    """Return ``n`` differences with many ties, on the 0 to 1 scale."""
    return (draw_differences(rng, n, 0.05, 0.85, 0.10) + 1) / 2


def draw_progress(rng, n):
    """Return ``n`` progress values from a Beta(2, 5) distribution."""
    return rng.beta(2, 5, n)


def draw_equal_half(rng):
    """Return 100 differences of equal policies, independent, rate 0.5."""
    return draw_differences(rng, 100, 0.25, 0.5, 0.25)


def draw_equal_ties(rng):
    """Return 100 differences of equal policies with many ties."""
    return draw_differences(rng, 100, 0.05, 0.9, 0.05)


def draw_equal_progress(rng):
    """Return 100 differences of two equal progress policies."""
    return rng.beta(2, 5, 100) - rng.beta(2, 5, 100)


def count_cs_misses(draw, mean, alpha, n, interval=betting_cs):
    """Return how many of ``RUNS`` runs have an interval that ever misses."""
    rng = np.random.default_rng(SEED)
    misses = 0
    for _ in range(RUNS):
        z = draw(rng, n)
        lower, upper = interval(z, alpha)
        if ever_misses(lower, upper, mean):
            misses += 1
    return misses


def count_winners(draw, alpha):
    """Return how many of ``RUNS`` equal-policy studies name a winner."""
    rng = np.random.default_rng(SEED)
    winners = 0
    for _ in range(RUNS):
        decision = run_engine(draw(rng), alpha, 0.10, 100)
        if decision in WINNERS:
            winners += 1
    return winners


# ---- betting_cs holds the true mean at every step ----


@pytest.mark.parametrize(
    ("draw", "mean", "alpha", "n"),
    [
        pytest.param(draw_success_half, 0.5, 0.2, 100, id="success, rate 0.5"),
        pytest.param(
            draw_success_high, 0.9, 0.2, 500, id="success, rate 0.9, 500 values"
        ),
        pytest.param(
            draw_ties, (0.10 - 0.05 + 1) / 2, 0.05, 100, id="differences with many ties"
        ),
        pytest.param(draw_progress, 2 / 7, 0.05, 100, id="progress"),
    ],
)
def test_cs_holds_true_mean(draw, mean, alpha, n):
    """Pattern: the interval holds the true mean at every step.

    What: ``betting_cs`` on 1,000 simulated sequences with a known mean
        (spec Checks, STA-9).
    Why: this is the promise of the whole project: however often the user
        looks, the interval misses the true mean in at most alpha of the
        sequences. Cases: success data at rate 0.5 have the largest spread,
        and alpha 0.2 (the largest alpha ``study.yaml`` allows) makes the
        check sharpest because the method is less cautious there. A long
        study looks 500 times (LIBERO has 500 trials per policy) and a mean
        of 0.9 is near the edge. "Differences with many ties" is what
        ``evaluate_sequence`` gives ``betting_cs`` for success data: values
        0, 0.5 and 1, mostly 0.5, at the default alpha. Progress values lie
        anywhere in 0 to 1.
    How: for each of 1,000 runs, draw n values, compute
        ``betting_cs(z, alpha)`` and check whether the interval misses the
        true mean at any step. Count the runs with a miss.
    Expected: at most ``allowed_errors(alpha)`` runs with a miss: 240 at
        alpha 0.2, 73 at alpha 0.05. The counts with ``SEED``: 117 (success,
        rate 0.5), 140 (success, rate 0.9, 500 values), 5 (differences with
        many ties) and 2 (progress).
    """
    misses = count_cs_misses(draw, mean, alpha, n)
    limit = allowed_errors(alpha)
    assert misses <= limit, f"{misses} runs missed the mean, limit {limit}"


# ---- evaluate_sequence rarely names a winner between equal policies ----


@pytest.mark.parametrize(
    ("draw", "alpha"),
    [
        pytest.param(draw_equal_half, 0.2, id="independent successes, rate 0.5"),
        pytest.param(draw_equal_ties, 0.05, id="many ties"),
        pytest.param(draw_equal_progress, 0.05, id="progress"),
    ],
)
def test_equal_policies_rarely_get_a_winner(draw, alpha):
    """Pattern: two equal policies rarely get a winner.

    What: the decision of ``evaluate_sequence`` for 1,000 simulated studies
        of two equal policies (spec Checks, STA-9).
    Why: the user acts on "new policy is better" and "baseline is better".
        When the policies are equal that is a false winner, and the promise
        is that it happens in at most alpha of the studies, however many
        pairs are looked at. Cases: independent successes at rate 0.5; many
        ties (like LIBERO: high success rates, pairs mostly agree); progress
        values from the same Beta(2, 5) distribution.
    How: for each of 1,000 studies, draw 100 differences with a true mean
        of 0, run ``evaluate_sequence`` with delta 0.10, ``max_trials`` 100
        and K = 1, and count the winners.
    Expected: at most ``allowed_errors(alpha)`` studies with a winner: 240
        at alpha 0.2, 73 at alpha 0.05. The counts with ``SEED``: 95
        (independent successes), 3 (many ties) and 0 (progress).
    """
    winners = count_winners(draw, alpha)
    limit = allowed_errors(alpha)
    assert winners <= limit, f"{winners} studies named a winner, limit {limit}"


def test_family_rarely_gets_a_winner():
    """Pattern: a study of 4 equal comparisons rarely gets any winner.

    What: the decisions of ``evaluate_sequence`` for 1,000 simulated studies
        with K = 4 comparisons, all between equal policies (spec Checks,
        STA-9).
    Why: alpha is the error rate of the whole study (Bonferroni: each
        comparison is checked at alpha / K). If K were ignored, each
        comparison would run at 0.2, and the chance of some false winner
        among 4 would be far above 0.2.
    How: for each of 1,000 studies, draw 100 independent-success
        differences (0.25, 0.5, 0.25) for each of the 4 comparisons, in
        order, and run ``evaluate_sequence`` on each with alpha 0.2, delta
        0.10, ``max_trials`` 100 and ``num_comparisons`` 4. Count the
        studies where at least one decision is a winner.
    Expected: at most ``allowed_errors(0.2)`` (240) studies. With ``SEED``:
        85.
    """
    rng = np.random.default_rng(SEED)
    studies = 0
    for _ in range(RUNS):
        decisions = [
            run_engine(draw_equal_half(rng), 0.2, 0.10, 100, num_comparisons=4)
            for _ in range(4)
        ]
        if any(decision in WINNERS for decision in decisions):
            studies += 1
    limit = allowed_errors(0.2)
    assert studies <= limit, f"{studies} studies named a winner, limit {limit}"


# ---- evaluate_sequence rarely makes a wrong call when the policies differ ----


def test_different_policies_rarely_wrong():
    """Pattern: when the policies differ by delta, wrong calls are rare.

    What: the decision of ``evaluate_sequence`` for 1,000 simulated studies
        where the true difference is exactly delta. Added: this row is not
        in the spec's Checks table.
    Why: "no meaningful difference" is also a decision users act on (for
        example, keep the cheaper policy). With the true difference exactly
        at delta, "no meaningful difference" needs the upper limit below
        delta, and "baseline is better" needs it below 0. Both are wrong,
        and both need the interval to miss the true difference. The right
        answers here are "new policy is better" and "inconclusive".
    How: for each of 1,000 studies, draw 200 differences (0.05, 0.80, 0.15),
        with a mean of 0.10. Run ``evaluate_sequence`` with alpha 0.2, delta
        0.10, ``max_trials`` 200 and K = 1. Count the decisions
        "no meaningful difference" and "baseline is better".
    Expected: at most ``allowed_errors(0.2)`` (240) wrong calls. With
        ``SEED``: 51.
    """
    rng = np.random.default_rng(SEED)
    wrong_decisions = {DECISION_NO_DIFF, DECISION_BASELINE_BETTER}
    wrong = 0
    for _ in range(RUNS):
        differences = draw_differences(rng, 200, 0.05, 0.80, 0.15)
        if run_engine(differences, 0.2, 0.10, 200) in wrong_decisions:
            wrong += 1
    limit = allowed_errors(0.2)
    assert wrong <= limit, f"{wrong} studies made a wrong call, limit {limit}"


# ---- the checks themselves can fail ----


def test_check_catches_peeking_interval():
    """Control: the miss count fails for a peeking interval.

    What: the counting of misses and its limit, with a fixed-sample interval
        in place of ``betting_cs``.
    Why: a test that can never fail proves nothing. This shows that the miss
        counting and the limit do catch the classic mistake this project
        exists to avoid: an ordinary confidence interval checked after
        every trial.
    How: the same data as the first case of ``test_cs_holds_true_mean``
        (success rate 0.5, 100 values, alpha 0.2, same seed), but the
        interval is ``peeking_interval(z, 0.2, sd=0.5)``.
    Expected: more than ``allowed_errors(0.2)`` (240) runs with a miss. With
        ``SEED``: 897 of 1,000.
    """

    def peeking(z, alpha):
        return peeking_interval(z, alpha, sd=0.5)

    misses = count_cs_misses(draw_success_half, 0.5, 0.2, 100, interval=peeking)
    assert misses > allowed_errors(0.2)


def test_check_catches_peeking_engine(monkeypatch):
    """Control: the winner count fails for an engine that peeks.

    What: the counting of winners and its limit, with ``evaluate_sequence``
        using a fixed-sample interval in place of ``betting_cs``.
    Why: same as the other control, for the winner counting. It also guards
        against comparing with misspelled decision strings, which would
        count no winners and pass every time.
    How: ``engine.betting_cs`` is replaced by a peeking interval with the
        true standard deviation of the values (d + 1) / 2 for d from
        (0.25, 0.5, 0.25): square root of 0.125. Then the first case of
        ``test_equal_policies_rarely_get_a_winner`` is run (alpha 0.2).
    Expected: more than ``allowed_errors(0.2)`` (240) studies with a
        winner. With ``SEED``: 884 of 1,000.
    """
    monkeypatch.setattr(
        engine,
        "betting_cs",
        lambda z, alpha: peeking_interval(np.asarray(z), alpha, sd=math.sqrt(0.125)),
    )
    winners = count_winners(draw_equal_half, 0.2)
    assert winners > allowed_errors(0.2)
