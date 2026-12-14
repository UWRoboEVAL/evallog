"""Tests for ``evaluate_sequence`` (STA-4, STA-6, STA-7, STA-8).

What ``evaluate_sequence`` does
-------------------------------
``evaluate_sequence(pairs, *, alpha, delta, max_trials, num_comparisons,
correction)`` takes the ordered pairs of one comparison (one new policy
against the baseline on one task) and returns a ``ComparisonTrajectory``
(defined in ``evallog/replay.py``): the interval for the difference after
each pair, the decision, and the pair where the decision was made. It is
the function that ``evallog replay``, the report and ``evallog status`` call.
Details: the docstrings in ``evallog/stats/engine.py``.

Words used in this file
-----------------------
- pair: one ``PairedTrial``. Its ``difference`` is the new policy's outcome
  minus the baseline's, from -1 to 1.
- difference scale: -1 to 1, the scale of the differences and of the
  intervals that ``evaluate_sequence`` returns.
- 0 to 1 scale: the scale ``betting_cs`` works in. A difference d is
  (d + 1) / 2 there, and a value x there is the difference 2x - 1.
- step: step t is "after the first t pairs". Steps count from 1, and each
  step is one ``StepRecord`` in ``steps``.
- rule: one of the three decision rules of ``decide_step``: "no meaningful
  difference", "new policy is better", "baseline is better".
- K: ``num_comparisons``, the number of comparisons in the study. Each
  comparison is checked at alpha / K (Bonferroni).
- settled: the comparison has a final decision (a rule held, or
  "inconclusive"). "keep going" and "no data" are open.

What this file tests
--------------------
The requirements are in ``design/component_spec.md``, section "Statistics
engine" (Parts, Outputs, Failure behavior and Checks).

- ``test_runs`` (smoke, 1 case): it runs with the real ``betting_cs`` and
  returns a ``ComparisonTrajectory``.
- ``test_maps_differences`` (one-shot, 1 case): differences reach
  ``betting_cs`` on the 0 to 1 scale, in the given order (Checks, STA-4).
- ``test_maps_interval_back`` (one-shot, 1 case): the interval comes back on
  the difference scale, with the right sign (Checks, STA-4).
- ``test_alpha_divided`` (one-shot, 1 case): alpha 0.05 and K = 20 give
  ``betting_cs`` 0.0025 (Checks, STA-5).
- ``test_uses_delta`` (one-shot, 2 cases): the given ``delta`` reaches the
  rules (Checks, STA-6).
- ``test_each_rule`` (one-shot, 3 cases): each of the three rules becomes the
  decision of the trajectory (Checks, STA-6).
- ``test_matches_reference`` (one-shot, 4 cases): the whole chain with the
  real ``betting_cs`` gives the confseq intervals and the expected endings.
- ``test_plain_types`` (one-shot, 1 case): the trajectory holds plain Python
  types, not numpy ones.
- ``test_decided_early`` (one-shot, 1 case): the first rule that holds is
  kept and later pairs are not used (Checks, STA-6).
- ``test_no_data`` (one-shot, 1 case): no pairs give "no data" (Checks,
  STA-7).
- ``test_keep_going`` (one-shot, 1 case): fewer pairs than ``max_trials``
  and no rule gives "keep going" (Checks, STA-7).
- ``test_inconclusive`` (one-shot, 1 case): ``max_trials`` pairs and no
  rule gives "inconclusive" (Checks, STA-7).
- ``test_decided_at_max_trials`` (one-shot, 1 case): a rule at the last
  allowed pair wins over "inconclusive".
- ``test_more_pairs_than_max`` (one-shot, 1 case): only the first
  ``max_trials`` pairs are used (Failure behavior).
- ``test_bad_correction`` (edge, 2 cases): ``fdr`` and an unknown method
  are refused with the messages of ``replay.py`` (Failure behavior).
- ``test_bad_alpha``, ``test_bad_delta`` (edge, 5 cases each) and
  ``test_bad_max_trials``, ``test_bad_num_comparisons`` (edge, 4 cases each):
  a setting outside its range raises ``ValueError`` (Failure behavior).
- ``test_bad_difference`` (edge, 3 cases): a difference outside -1 to 1, or
  NaN, raises ``ValueError`` (Failure behavior).
- ``test_bad_difference_anywhere`` (edge, 2 cases): a bad difference is
  refused also when it comes after the decision or after ``max_trials``.
- ``test_bad_settings_without_pairs`` (edge, 2 cases): the settings are
  checked also when there are no pairs.
- ``test_pair_index`` (pattern, 1 case over 75 trajectories): steps are
  numbered 1, 2, 3, ... (Checks, STA-8).
- ``test_step_decisions`` (pattern): every step before the deciding pair
  says "keep going"; the decision appears once, at the end of ``steps``
  (Outputs, ``steps``).
- ``test_stops_at_first_rule`` (pattern): no rule holds before the last
  step (Checks, STA-6).
- ``test_counts`` (pattern): ``pairs_used`` and ``stopping_point`` agree
  with the number of steps (Outputs).
- ``test_all_decisions_appear`` (pattern): the 75 trajectories reach every
  decision but "no data" (Checks, STA-8).
- ``test_limits_in_order`` (pattern): -1 <= lower <= upper <= 1 at every step
  (Checks, STA-8).
- ``test_never_widens_before_last`` (pattern): before the last step, lower
  never goes down and upper never goes up (Checks, STA-8).
- ``test_prefix_consistent`` (pattern): the result for the first n pairs is
  the beginning of the result for more pairs.

55 cases in total. The four categories follow the course definitions:
smoke (it runs), one-shot (known input, known output), edge (input that
must raise; the type and the message are checked) and pattern (a property
that must hold for every input, checked over many inputs).

How the tests choose the intervals
----------------------------------
Most one-shot and edge tests replace ``betting_cs`` with ``FakeCS``, which
returns intervals that the test picks. So each test can say "the interval
is open for 36 pairs and then shows that the new policy is better" without
searching for data that does that. ``FakeCS`` also records the values and
the alpha it was called with. This needs ``engine.py`` to call
``betting_cs`` through its own module (``engine.betting_cs``), so that
``monkeypatch`` can replace it.

The smoke test and the pattern tests use the real ``betting_cs``.
``test_matches_reference`` and ``test_plain_types`` use it too.

Reference values
----------------
``REFERENCE`` is read from the file of ``test_cs.py``
(``fixtures/confseq_betting_cs.json``): intervals that confseq 0.0.11
computed. They come from outside evallog, so they are the one check here
that does not depend on our own code. The endings that
``test_matches_reference`` expects (which pair decides) were computed from
those reference intervals with ``decide_step``.

Not tested here
---------------
- The numbers of the interval: ``test_cs.py`` (checked against confseq).
- The decision rules for one interval, including their order and the
  strict inequalities: ``test_decision.py``.
- "The error rate is at most alpha, however often you check" (STA-9). That
  is a statement about chance, so it needs many simulated runs: the
  simulation tests.
- Pairing, ``timestamp`` order, duplicates and unpaired trials (STA-1 to
  STA-3): ``extract_paired_trials`` in ``replay.py`` does that before
  ``evaluate_sequence`` is called.
- The status table, JSON and exit codes (CLI-1, CLI-2): the tests of
  ``evallog status``.

Run with ``pytest tests/stats/test_engine.py``.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from evallog.replay import (
    VALID_DECISIONS,
    ComparisonTrajectory,
    PairedTrial,
    StepRecord,
)
from evallog.stats import engine, evaluate_sequence
from evallog.stats.decision import decide_step

# Intervals on the 0 to 1 scale, as FakeCS returns them. The comment gives
# the same interval on the difference scale (2x - 1) and the rule it meets
# with delta 0.10.
OPEN = (0.40, 0.65)  # -0.20 to 0.30: no rule holds
NEW_BETTER = (0.52, 0.605)  # 0.04 to 0.21: "new policy is better"
BASELINE_BETTER = (0.35, 0.475)  # -0.30 to -0.05: "baseline is better"
NEAR_ZERO = (0.51, 0.54)  # 0.02 to 0.08: "no meaningful difference"

FIXTURE_FILE = Path(__file__).parent / "fixtures" / "confseq_betting_cs.json"
# The confseq reference cases of test_cs.py, by name: x (values on the 0 to 1
# scale), alpha, lower, upper.
REFERENCE = {
    case["name"]: case
    for case in json.loads(FIXTURE_FILE.read_text(encoding="utf-8"))["cases"]
}

# Inputs for the pattern tests: 5 x 5 success rates x 3 lengths = 75
# trajectories (see ``pattern_inputs``). The rates cover the whole range for both
# policies. The lengths are fewer pairs than, as many as, and more than
# max_trials (100), so every pattern test sees "keep going", "inconclusive"
# and decided trajectories.
RATES = [0, 0.25, 0.5, 0.75, 1]
N_PAIRS = [30, 100, 150]
# Prefix lengths for test_prefix_consistent. All are below max_trials (100), so
# a prefix with no decision is "keep going".
PREFIXES = [1, 10, 50, 99]
# The three rules of decide_step.
RULES = ["no meaningful difference", "new policy is better", "baseline is better"]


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


def run(differences, **changes):
    """Call ``evaluate_sequence`` on ``differences`` with the usual settings.

    The settings are those of a study with one comparison (K = 1): alpha
    0.05, delta 0.10, max_trials 100, correction "fwer". A test changes one
    of them with a keyword, for example ``run(d, max_trials=10)``.
    """
    settings = {
        "alpha": 0.05,
        "delta": 0.10,
        "max_trials": 100,
        "num_comparisons": 1,
        "correction": "fwer",
    }
    settings.update(changes)
    return evaluate_sequence(make_pairs(differences), **settings)


class FakeCS:
    """Stands in for ``betting_cs`` so that a test picks the intervals.

    Called with n values, it returns the first n of the intervals it was
    given (on the 0 to 1 scale), as two arrays like ``betting_cs``. It
    records the values (``z``) and the alpha of its last call.
    """

    def __init__(self, intervals):
        self.intervals = intervals

    def __call__(self, z, alpha):
        self.z = list(z)
        self.alpha = alpha
        used = self.intervals[: len(self.z)]
        lower = np.array([low for low, _ in used])
        upper = np.array([high for _, high in used])
        return lower, upper


@pytest.fixture
def fake_cs(monkeypatch):
    """Return a function that installs a ``FakeCS`` for one test.

    ``fake_cs(intervals)`` makes ``evaluate_sequence`` use a ``FakeCS`` with
    those intervals and returns it, so the test can read ``z`` and
    ``alpha`` afterwards. ``monkeypatch`` puts the real ``betting_cs`` back
    when the test ends.
    """

    def install(intervals):
        fake = FakeCS(intervals)
        monkeypatch.setattr(engine, "betting_cs", fake)
        return fake

    return install


def pattern_inputs():
    """Return the 75 lists of differences that the pattern tests use.

    One for each new-policy rate x baseline rate x length (see ``RATES``
    and ``N_PAIRS``). Each outcome is a success (1) with the policy's rate,
    else a failure (0), so each difference is -1, 0 or 1. The seed is
    fixed, so every run of the tests uses the same data.

    Checked once with ``betting_cs`` and ``decide_step``: the 75
    trajectories end as 29 "baseline is better", 25 "new policy is better",
    11 "keep going", 6 "inconclusive" and 4 "no meaningful difference". The
    last four are the cases where both rates are 0 or both are 1, with 100
    or 150 pairs: every difference is 0, and the interval is inside -0.10
    to 0.10 from pair 70.
    """
    found = []
    for new_rate in RATES:
        for baseline_rate in RATES:
            for n_pairs in N_PAIRS:
                rng = np.random.default_rng(583)
                new = (rng.random(n_pairs) < new_rate).astype(float)
                baseline = (rng.random(n_pairs) < baseline_rate).astype(float)
                found.append(list(new - baseline))
    return found


@pytest.fixture(scope="module")
def results():
    """Return 75 trajectories computed with the real ``betting_cs``.

    One for each list of ``pattern_inputs()``, in the same order. They are
    computed once and shared by the pattern tests.
    """
    return [run(differences) for differences in pattern_inputs()]


# ---- smoke ----


def test_runs():
    """Smoke: ``evaluate_sequence`` runs on ordinary input.

    What: one call with the real ``betting_cs``.
    Why: if this fails, no other test in this file means anything. It
        catches an import error, a missing export in
        ``evallog/stats/__init__.py`` (the name ``cli.py`` looks for) or a
        crash.
    How: five differences (a win, a tie, a loss, a half win, a win) with the
        usual settings.
    Expected: no exception, and a ``ComparisonTrajectory`` back. Its
        contents are not checked here.
    """
    result = run([1.0, 0.0, -1.0, 0.5, 1.0])
    assert isinstance(result, ComparisonTrajectory)


# ---- one-shot ----


def test_maps_differences(fake_cs):
    """One-shot: differences reach ``betting_cs`` on the 0 to 1 scale.

    What: the mapping from a difference d to (d + 1) / 2 (spec Checks,
        STA-4), and that the pairs keep their order.
    Why: ``betting_cs`` only accepts values from 0 to 1. A wrong mapping
        gives a wrong interval without any error.
    How: the differences -1, -0.5, 0, 0.5, 1, in that order. ``FakeCS``
        records what it was given.
    Expected: ``betting_cs`` got exactly 0, 0.25, 0.5, 0.75, 1, in that
        order.
    """
    fake = fake_cs([OPEN] * 5)
    run([-1.0, -0.5, 0.0, 0.5, 1.0])
    assert fake.z == [0.0, 0.25, 0.5, 0.75, 1.0]


def test_maps_interval_back(fake_cs):
    """One-shot: the interval comes back on the difference scale.

    What: the mapping from x on the 0 to 1 scale back to 2x - 1 (spec
        Checks, STA-4).
    Why: the rules, the table and the report all read the interval as a
        difference. Here the true answer is -0.5 to 0.75: no rule holds.
        Without the mapping back it would read 0.25 to 0.875, which is
        above 0 and looks like "new policy is better".
    How: ``FakeCS`` returns 0.25 to 0.875 for one pair. The interval is not
        symmetric around 0.5 on purpose. With a symmetric one (0.25 to
        0.75) a mapping with the sign flipped (1 - 2x, lower and upper
        swapped) would give the same answer and pass. Both numbers are
        exact in floating point, so ``==`` is used.
    Expected: the step's ``lower`` is -0.5 and ``upper`` is 0.75.
    """
    fake_cs([(0.25, 0.875)])
    step = run([0.0]).steps[0]
    assert (step.lower, step.upper) == (-0.5, 0.75)


def test_alpha_divided(fake_cs):
    """One-shot: the interval is computed at alpha / K.

    What: the alpha given to ``betting_cs`` (spec Checks, STA-5: alpha 0.05
        and ``num_comparisons`` 20 give 0.0025).
    Why: alpha is the error rate for the whole study. Dividing it by the
        number of comparisons (Bonferroni) is what keeps the chance of any
        wrong decision at most alpha. Without it, 20 comparisons could have
        about 20 times the allowed error rate.
    How: alpha 0.05 and ``num_comparisons`` 20. ``FakeCS`` records the alpha.
    Expected: ``betting_cs`` got 0.0025. It is compared with ``approx``, so
        another correct way to write the division (for example 0.05 * (1 /
        20)) is not marked wrong for a rounding difference.
    """
    fake = fake_cs([OPEN])
    run([0.0], alpha=0.05, num_comparisons=20)
    assert fake.alpha == pytest.approx(0.0025)


@pytest.mark.parametrize(
    ("delta", "expected"),
    [
        (0.10, "no meaningful difference"),
        (0.05, "new policy is better"),
    ],
)
def test_uses_delta(fake_cs, delta, expected):
    """One-shot: the given ``delta`` decides "no meaningful difference".

    What: that ``evaluate_sequence`` passes its own ``delta`` to the rules
        (spec Checks, STA-6), and does not use a fixed 0.10.
    Why: each study sets its own margin. A fixed value would give the wrong
        decision for every study with another margin.
    How: one pair whose interval is 0.02 to 0.08 on the difference scale,
        once with delta 0.10 and once with delta 0.05.
    Expected: delta 0.10 gives "no meaningful difference" (the interval is
        inside -0.10 to 0.10); delta 0.05 gives "new policy is better" (0.08
        is not below 0.05, and the interval is above 0).
    """
    fake_cs([NEAR_ZERO])
    assert run([0.0], delta=delta).decision == expected


@pytest.mark.parametrize(
    ("interval", "expected"),
    [
        (NEAR_ZERO, "no meaningful difference"),
        (NEW_BETTER, "new policy is better"),
        (BASELINE_BETTER, "baseline is better"),
    ],
)
def test_each_rule(fake_cs, interval, expected):
    """One-shot: each of the three rules becomes the decision.

    What: each rule of ``decide_step`` as the decision of the trajectory
        (spec Checks, STA-6 lists these three intervals).
    Why: ``evaluate_sequence`` must hand on whatever ``decide_step``
        returns. Before this test nothing made "baseline is better" the
        final decision, so an engine that dropped or mislabeled it would
        pass. That decision is the one that makes ``evallog status`` exit
        with code 3.
    How: one pair. ``FakeCS`` gives an interval that meets one rule with
        delta 0.10: 0.02 to 0.08 (inside -0.10 to 0.10), 0.04 to 0.21
        (above 0) and -0.30 to -0.05 (below 0).
    Expected: the decision is the rule's name, ``stopping_point`` is 1 and
        the only step holds the same decision.
    """
    fake_cs([interval])
    result = run([0.0])
    assert result.decision == expected
    assert result.stopping_point == 1
    assert result.steps[0].decision == expected


@pytest.mark.parametrize(
    ("data", "settings", "intervals", "decision", "stopping_point", "n_steps"),
    [
        ("progress", {}, "progress", "new policy is better", 39, 39),
        ("drift", {}, "drift", "baseline is better", 10, 10),
        (
            "success",
            {"num_comparisons": 20, "max_trials": 120},
            "success, alpha / 20",
            "inconclusive",
            120,
            120,
        ),
        ("all ties", {}, "all ties", "keep going", None, 60),
    ],
    ids=["progress", "drift", "success, K = 20", "all ties"],
)
def test_matches_reference(
    data, settings, intervals, decision, stopping_point, n_steps
):
    """One-shot: the whole chain with the real ``betting_cs`` matches confseq.

    What: the full path of ``evaluate_sequence``: map the differences, divide
        alpha by K, compute the interval, map it back, decide, stop.
    Why: this is the only test whose expected numbers come from outside
        evallog (confseq 0.0.11, the same reference file as ``test_cs.py``)
        and that runs the whole chain. The other tests use intervals that
        we chose, so a mistake that we made twice would pass them.
    How: each reference case has values x on the 0 to 1 scale. The test
        turns them into differences 2x - 1 and expects the reference
        interval mapped the same way. The four cases, one per kind of
        ending:
        - progress (100 values anywhere from 0 to 1), K = 1: lower is -0.010
          at pair 38 and 0.002 at pair 39, so "new policy is better" at
          pair 39.
        - drift (50 values of 0, then 150 of 1: differences -1, then +1; 200
          pairs given, ``max_trials`` 100), K = 1: upper is 0.008 at pair 9
          and -0.056 at pair 10, so "baseline is better" at pair 10.
        - success (120 values of 0, 0.5 or 1) with alpha 0.05, K = 20 and
          ``max_trials`` 120. The expected intervals are the reference case
          computed at alpha 0.0025 ("success, alpha / 20"). The interval
          ends at -0.024 to 0.380, no rule holds, so "inconclusive" at pair
          120. This also checks alpha / K with real numbers.
        - all ties (60 values of 0.5: differences 0), K = 1: the interval is
          -0.114 to 0.114 at pair 60, still wider than 0.10 on each side,
          so "keep going" with 60 steps.
        "success" with K = 1 is not used: there the lower limit is exactly 0
        at pairs 98 and 99, and the rule needs lower above 0. A rounding
        difference of 1e-16 would move the decision from pair 100 to pair
        98. The chosen cases are at least 0.002 away from a rule one step
        before they decide.
        The tolerance is 2e-6: ``test_cs.py`` allows 1e-6 on the 0 to 1
        scale, and the mapping doubles it.
    Expected: the decision, ``stopping_point`` and number of steps given
        above for each case, and every ``lower`` and ``upper`` within 2e-6
        of the reference.
    """
    differences = [2 * x - 1 for x in REFERENCE[data]["x"]]
    result = run(differences, **settings)
    assert result.decision == decision
    assert result.stopping_point == stopping_point
    assert len(result.steps) == n_steps
    expected_lower = 2 * np.array(REFERENCE[intervals]["lower"][:n_steps]) - 1
    expected_upper = 2 * np.array(REFERENCE[intervals]["upper"][:n_steps]) - 1
    lower = [step.lower for step in result.steps]
    upper = [step.upper for step in result.steps]
    np.testing.assert_allclose(lower, expected_lower, rtol=0, atol=2e-6)
    np.testing.assert_allclose(upper, expected_upper, rtol=0, atol=2e-6)


def test_plain_types():
    """One-shot: the trajectory holds plain Python types.

    What: the Python types in the trajectory: ``steps`` is a tuple,
        ``stopping_point``, ``pairs_used`` and ``pair_index`` are ``int``,
        ``lower`` and ``upper`` are ``float``, each step is a ``StepRecord``.
    Why: ``betting_cs`` returns numpy arrays, so numpy numbers leak out
        unless ``evaluate_sequence`` converts them. ``evallog status
        --json`` uses ``json.dumps``, which refuses a numpy integer
        (``TypeError``), and a numpy float is printed as ``np.float64(0.04)``
        in messages. ``steps`` is a tuple because ``ComparisonTrajectory``
        is frozen and replay builds it with a tuple.
    How: 12 wins with the real ``betting_cs``. The decision is made at pair
        10, so ``stopping_point`` is a number and not ``None``. The test
        uses ``type(...) is`` and not ``isinstance``, because ``np.float64``
        is a subclass of ``float`` and would pass ``isinstance``.
    Expected: every type above is exactly the plain one.
    """
    result = run([1.0] * 12)
    assert type(result.steps) is tuple
    assert type(result.stopping_point) is int
    assert type(result.pairs_used) is int
    for step in result.steps:
        assert type(step) is StepRecord
        assert type(step.pair_index) is int
        assert type(step.lower) is float
        assert type(step.upper) is float


def test_decided_early(fake_cs):
    """One-shot: the first decision is kept and later pairs are not used.

    What: the spec check "decided at pair 37, with 60 pairs given" (Checks,
        STA-6; Failure behavior: "later pairs are not used").
    Why: the error rate holds only if the user stops at the first decision.
        If later pairs could change it, a user could wait for the answer
        they want.
    How: 60 pairs. The interval is open for pairs 1 to 36, shows "new
        policy is better" at pair 37, and "baseline is better" from pair 38
        on.
    Expected: "new policy is better", ``stopping_point`` 37, ``pairs_used``
        37, and 37 steps.
    """
    fake_cs([OPEN] * 36 + [NEW_BETTER] + [BASELINE_BETTER] * 23)
    result = run([0.0] * 60)
    assert result.decision == "new policy is better"
    assert result.stopping_point == 37
    assert result.pairs_used == 37
    assert len(result.steps) == 37


def test_no_data():
    """One-shot: no pairs give "no data".

    What: the result for an empty input (spec Checks, STA-7; Outputs).
    Why: a comparison with no complete pair yet must show as open in
        ``evallog status``, not as an error and not as a decision.
    How: no differences, real ``betting_cs``.
    Expected: "no data", no steps, ``stopping_point`` ``None`` and
        ``pairs_used`` 0.
    """
    result = run([])
    assert result.decision == "no data"
    assert result.steps == ()
    assert result.stopping_point is None
    assert result.pairs_used == 0


def test_keep_going(fake_cs):
    """One-shot: below ``max_trials`` with no rule, the comparison stays open.

    What: the spec check "40 pairs, no rule holds, max_trials 100" (Checks,
        STA-7).
    Why: this is the most common state while trials are still being run:
        the user should run more trials.
    How: 40 pairs, all with an open interval; ``max_trials`` 100.
    Expected: "keep going", ``stopping_point`` ``None``, ``pairs_used`` 40
        and 40 steps.
    """
    fake_cs([OPEN] * 40)
    result = run([0.0] * 40, max_trials=100)
    assert result.decision == "keep going"
    assert result.stopping_point is None
    assert result.pairs_used == 40
    assert len(result.steps) == 40


def test_inconclusive(fake_cs):
    """One-shot: ``max_trials`` pairs with no rule give "inconclusive".

    What: the spec check "100 pairs, no rule holds, max_trials 100" (Checks,
        STA-7).
    Why: the user set a budget. When it is used up without a decision, the
        comparison is settled as "inconclusive" so that no more trials are
        run for it.
    How: 100 pairs, all with an open interval; ``max_trials`` 100.
    Expected: "inconclusive", ``stopping_point`` 100, ``pairs_used`` 100 and
        100 steps.
    """
    fake_cs([OPEN] * 100)
    result = run([0.0] * 100, max_trials=100)
    assert result.decision == "inconclusive"
    assert result.stopping_point == 100
    assert result.pairs_used == 100
    assert len(result.steps) == 100


def test_decided_at_max_trials(fake_cs):
    """One-shot: a rule at the last allowed pair wins over "inconclusive".

    What: the order of the two checks at pair ``max_trials`` (Outputs: "a
        rule holds at pair t").
    Why: at the last pair both "a rule holds" and "the budget is used up"
        are true. The data did reach a decision, so the user should get it.
    How: 10 pairs with ``max_trials`` 10. The interval is open for pairs 1
        to 9 and shows "new policy is better" at pair 10.
    Expected: "new policy is better" with ``stopping_point`` 10.
    """
    fake_cs([OPEN] * 9 + [NEW_BETTER])
    result = run([0.0] * 10, max_trials=10)
    assert result.decision == "new policy is better"
    assert result.stopping_point == 10


def test_more_pairs_than_max(fake_cs):
    """One-shot: only the first ``max_trials`` pairs are used.

    What: the spec rule "more pairs than max_trials given: only the first
        max_trials are used" (Failure behavior).
    Why: the caller is meant to cut the pairs to ``max_trials``, but if it
        does not, the result must still respect the budget. Otherwise the
        same study could give different decisions depending on the caller.
    How: 15 pairs with ``max_trials`` 10. The interval is open for pairs 1
        to 10 and would show "new policy is better" from pair 11 on.
    Expected: "inconclusive", ``stopping_point`` 10, ``pairs_used`` 10 and
        10 steps; pair 11 is never seen.
    """
    fake_cs([OPEN] * 10 + [NEW_BETTER] * 5)
    result = run([0.0] * 15, max_trials=10)
    assert result.decision == "inconclusive"
    assert result.stopping_point == 10
    assert result.pairs_used == 10
    assert len(result.steps) == 10


# ---- edge ----


@pytest.mark.parametrize(
    ("correction", "message"),
    [
        ("fdr", "Correction method 'fdr' is not supported yet; use 'fwer'"),
        ("bonferroni", "Unsupported correction method: 'bonferroni'"),
    ],
)
def test_bad_correction(correction, message):
    """Edge: a correction other than "fwer" is refused.

    What: the check of ``correction`` (spec Checks, STA-5; Failure
        behavior).
    Why: only Bonferroni (``fwer``) is built. Running with any other value
        would claim an error control that is not there.
    How: ``fdr`` (planned for a later version) and ``bonferroni`` (a
        plausible typo for ``fwer``).
    Expected: ``ValueError`` with the same message as ``replay.py`` gives
        for the same value, so the user sees one message wherever it comes
        from.
    """
    with pytest.raises(ValueError, match=message):
        run([0.0], correction=correction)


@pytest.mark.parametrize("alpha", [0, 1, -0.05, 1.5, float("nan")])
def test_bad_alpha(fake_cs, alpha):
    """Edge: an alpha that is not above 0 and below 1 is refused.

    What: the check of ``alpha`` (spec Failure behavior).
    Why: alpha is the allowed error rate. 0 would never allow a decision,
        and 1 is not an error rate.
    How: alpha 0 and 1 (the ends are not allowed), -0.05 and 1.5 (outside 0
        to 1) and NaN. NaN is here because it fails every comparison, so a
        check written as "alpha <= 0 or alpha >= 1" would let it through.
        1.5 is here because, divided by K = 20, it would be 0.075 and
        ``betting_cs`` would accept it, so alpha must be checked before the
        division. ``FakeCS`` accepts any alpha, so the check must be in
        ``evaluate_sequence`` itself.
    Expected: ``ValueError`` with "alpha" in the message.
    """
    fake_cs([OPEN])
    with pytest.raises(ValueError, match="alpha"):
        run([0.0], alpha=alpha, num_comparisons=20)


@pytest.mark.parametrize("delta", [0, 1, -0.05, 1.5, float("nan")])
def test_bad_delta(delta):
    """Edge: a delta that is not above 0 and below 1 is refused.

    What: the check of ``delta`` (spec Failure behavior).
    Why: with delta 0, "no meaningful difference" could never hold. With 1,
        every interval inside -1 to 1 except the ends would count as "no
        meaningful difference".
    How: delta 0 and 1 (the ends are not allowed), -0.05 and 1.5 (outside 0
        to 1) and NaN. With a NaN delta, ``decide_step`` could never return
        "no meaningful difference", and nothing would say so.
    Expected: ``ValueError`` with "delta" in the message.
    """
    with pytest.raises(ValueError, match="delta"):
        run([0.0], delta=delta)


@pytest.mark.parametrize("max_trials", [0, -1, 2.5, True])
def test_bad_max_trials(max_trials):
    """Edge: a ``max_trials`` that is not a whole number of 1 or more is refused.

    What: the check of ``max_trials`` (spec Failure behavior).
    Why: it is a number of pairs. 0 would make every comparison
        "inconclusive" before any data, a negative number is not a count, and
        2.5 pairs means nothing.
    How: 0, -1, 2.5 and ``True``. Python treats ``True`` as 1, and
        ``study.py`` already refuses it for ``max_trials``
        (``_is_plain_int``), so the engine does the same.
    Expected: ``ValueError`` with "max_trials" in the message.
    """
    with pytest.raises(ValueError, match="max_trials"):
        run([0.0], max_trials=max_trials)


@pytest.mark.parametrize("num_comparisons", [0, -1, 2.5, True])
def test_bad_num_comparisons(num_comparisons):
    """Edge: a K that is not a whole number of 1 or more is refused.

    What: the check of ``num_comparisons`` (spec Failure behavior).
    Why: alpha is divided by it. 0 would divide by zero, a negative number
        would flip the sign of alpha, and 2.5 comparisons means nothing.
    How: 0, -1, 2.5 and ``True``. Python treats ``True`` as 1, and
        ``study.py`` already refuses it for ``max_trials``
        (``_is_plain_int``), so the engine does the same here.
    Expected: ``ValueError`` with "num_comparisons" in the message.
    """
    with pytest.raises(ValueError, match="num_comparisons"):
        run([0.0], num_comparisons=num_comparisons)


@pytest.mark.parametrize("difference", [1.5, -1.2, float("nan")])
def test_bad_difference(difference):
    """Edge: a difference outside -1 to 1, or NaN, is refused.

    What: the check of the differences (spec Failure behavior).
    Why: outcomes are from 0 to 1, so a difference outside -1 to 1 means
        the data is broken. It must stop the run with a message about the
        pairs, not later inside ``betting_cs`` with a message about values
        from 0 to 1 that the user never gave.
    How: a good pair followed by one bad difference: 1.5 (too large), -1.2
        (too small) and NaN. NaN is here because it fails every comparison,
        so a check written as "d < -1 or d > 1" would let it through.
    Expected: ``ValueError`` with "difference" in the message.
    """
    with pytest.raises(ValueError, match="difference"):
        run([0.0, difference])


@pytest.mark.parametrize(
    ("differences", "intervals", "max_trials"),
    [
        ([0.0, 0.0, 1.5], [NEW_BETTER] * 3, 100),
        ([0.0, 0.0, float("nan")], [OPEN] * 3, 2),
    ],
    ids=["after the decision", "beyond max_trials"],
)
def test_bad_difference_anywhere(fake_cs, differences, intervals, max_trials):
    """Edge: every difference given is checked, also one that is not used.

    What: the check of the differences reaches the pairs after the decision
        and the pairs beyond ``max_trials`` (spec Failure behavior).
    Why: a broken difference means the data or the pairing is broken, so no
        result from it can be trusted. And the answer must not depend on
        where the broken value sits.
    How: case 1: the decision would be made at pair 1, and the bad value
        (1.5) is pair 3. Case 2: ``max_trials`` is 2, and the bad value
        (NaN) is pair 3. ``FakeCS`` is used because the real ``betting_cs``
        would also raise if it were given the bad value, with a message
        about values from 0 to 1.
    Expected: ``ValueError`` with "difference" in the message.
    """
    fake_cs(intervals)
    with pytest.raises(ValueError, match="difference"):
        run(differences, max_trials=max_trials)


@pytest.mark.parametrize(
    ("changes", "message"),
    [({"alpha": 0}, "alpha"), ({"correction": "fdr"}, "not supported")],
    ids=["alpha 0", "correction fdr"],
)
def test_bad_settings_without_pairs(changes, message):
    """Edge: the settings are checked before the "no data" answer.

    What: a wrong setting with no pairs at all (spec Failure behavior).
    Why: ``evallog status`` calls ``evaluate_sequence`` for comparisons that
        have no pair yet. A wrong setting should be reported at once, not
        after the first pair arrives.
    How: no differences, with alpha 0 once and the correction ``fdr`` once.
    Expected: ``ValueError``, with "alpha" or "not supported" in the
        message, and not the "no data" result.
    """
    with pytest.raises(ValueError, match=message):
        run([], **changes)


# ---- pattern ----
# Each test runs on the 75 trajectories of ``results``.
# ``test_prefix_consistent`` also runs shorter inputs again.


def test_pair_index(results):
    """Pattern: the steps are numbered 1, 2, 3, ...

    What: ``pair_index`` of every step (spec Checks, STA-8).
    Why: replay and the report use ``pair_index`` to place each interval on
        the x axis and to find the step of ``stopping_point``.
    How: the 75 trajectories of ``results``.
    Expected: in each trajectory, the indexes are exactly 1 to the number
        of steps, in order.
    """
    for result in results:
        numbers = [step.pair_index for step in result.steps]
        assert numbers == list(range(1, len(result.steps) + 1))


def test_step_decisions(results):
    """Pattern: the decision appears once, at the end of ``steps``.

    What: the ``decision`` of each step (spec Outputs, ``steps``).
    Why: a comparison can be decided early, and then ``steps`` stops at the
        deciding pair. With 60 pairs given and a decision at pair 37,
        ``steps`` has 37 entries: entries 1 to 36 say "keep going" and
        entry 37 holds the decision. The report reads these labels. An
        earlier entry that shows a decision would claim the comparison was
        settled earlier than it was.
    How: the 75 trajectories of ``results``.
    Expected: every entry of ``steps`` but the last says "keep going", and
        the last says the same as the trajectory's ``decision`` (which is
        "keep going" too when nothing is decided yet).
    """
    for result in results:
        decisions = [step.decision for step in result.steps]
        assert decisions[:-1] == ["keep going"] * (len(decisions) - 1)
        assert decisions[-1] == result.decision


def test_stops_at_first_rule(results):
    """Pattern: the trajectory stops at the first step where a rule holds.

    What: the steps against ``decide_step`` (spec Checks, STA-6: "keep the
        first decision").
    Why: ``test_decided_early`` checks this with intervals the test chose.
        This test checks it with real intervals over the whole range of
        success rates.
    How: for each step of the 75 trajectories, ``decide_step`` is called
        again on the step's interval with delta 0.10.
    Expected: no rule holds before the last step. At the last step a rule
        holds only if the decision is that rule ("keep going" and
        "inconclusive" end with no rule).
    """
    for result in results:
        rules = [decide_step(step.lower, step.upper, 0.10) for step in result.steps]
        assert rules[:-1] == [None] * (len(rules) - 1)
        if result.decision in RULES:
            assert rules[-1] == result.decision
        else:
            assert rules[-1] is None


def test_counts(results):
    """Pattern: ``pairs_used`` and ``stopping_point`` match the steps.

    What: the two counts of the trajectory (spec Outputs).
    Why: replay computes "trials saved" from ``stopping_point``, and status
        shows ``pairs_used``. They must agree with the steps they describe.
    How: the 75 trajectories of ``results``. None of them is "no data".
    Expected: ``pairs_used`` is the number of steps. When the comparison is
        open ("keep going"), ``stopping_point`` is ``None`` and there are
        fewer than 100 steps; when it is settled, ``stopping_point`` is the
        number of steps.
    """
    for result in results:
        assert result.pairs_used == len(result.steps)
        if result.decision == "keep going":
            assert result.stopping_point is None
            assert len(result.steps) < 100
        else:
            assert result.stopping_point == len(result.steps)


def test_all_decisions_appear(results):
    """Pattern: the 75 trajectories reach every decision but "no data".

    What: the decisions of the trajectories (spec Checks, STA-8: every
        decision is one of the six strings of ``replay.py``).
    Why: ``replay`` refuses a decision string it does not know. And this
        proves that the other pattern tests really see every kind of
        ending, so none of them passes only because a kind is missing.
    How: the set of the 75 decisions, compared with ``VALID_DECISIONS``
        without "no data". "no data" needs no pairs, so ``test_no_data``
        covers it.
    Expected: the two sets are equal: "no meaningful difference", "new
        policy is better", "baseline is better", "inconclusive" and "keep
        going".
    """
    assert {result.decision for result in results} == VALID_DECISIONS - {"no data"}


def test_limits_in_order(results):
    """Pattern: lower is at most upper, and both stay from -1 to 1.

    What: -1 <= lower <= upper <= 1 at every step (spec Checks, STA-8).
    Why: ``decide_step`` refuses a lower limit above the upper one, and a
        limit outside -1 to 1 is not a possible difference.
    How: every step of the 75 trajectories of ``results``.
    Expected: the chain of comparisons holds at every step.
    """
    for result in results:
        for step in result.steps:
            assert -1 <= step.lower <= step.upper <= 1


def test_never_widens_before_last(results):
    """Pattern: before the last step, the interval never gets wider.

    What: lower never goes down and upper never goes up from one step to
        the next, up to the last step (spec Checks, STA-8).
    Why: ``evallog status`` warns when the interval widens. This test says
        where it has to look: only at the last step.
    How: ``betting_cs`` widens only at a step where the new interval shares
        nothing with the earlier ones. The step before had no decision, so
        its interval reached from 0 or below to 0 or above. An interval
        that shares nothing with it lies entirely above 0 or entirely
        below 0, so a rule holds there and the trajectory stops. So a
        widening can only be the last step. The test takes the limits of
        every step but the last in the 75 trajectories of ``results``.
    Expected: the lower limits never decrease and the upper limits never
        increase.
    """
    for result in results:
        lower = [step.lower for step in result.steps[:-1]]
        upper = [step.upper for step in result.steps[:-1]]
        assert np.all(np.diff(lower) >= 0)
        assert np.all(np.diff(upper) <= 0)


def test_prefix_consistent(results):
    """Pattern: the result for the first n pairs is the start of the longer one.

    What: that step t depends only on pairs 1 to t, and that a settled
        decision does not change when more pairs arrive.
    Why: ``evallog status`` is run again after every trial. What it showed
        after 30 pairs must be what replay and the report show for pair 30
        later. A settled decision must not change when more pairs arrive:
        the use case requires that decisions lock once made.
        ``test_decided_early`` checks the lock with chosen intervals; this
        checks it with real data.
    How: each of the 75 inputs of ``pattern_inputs`` is run again on its
        first 1, 10, 50 and 99 pairs (``PREFIXES``), and compared with the
        full trajectory in ``results``.
    Expected: if the full trajectory has n steps or fewer, the shorter run
        gives the identical trajectory. Otherwise the shorter run has the
        same first n steps, says "keep going" and has no stopping point.
        ``==`` on the steps is exact on purpose: step t may only depend on
        pairs 1 to t.
    """
    for differences, full in zip(pattern_inputs(), results, strict=True):
        for n in PREFIXES:
            part = run(differences[:n])
            if len(full.steps) <= n:
                assert part == full
            else:
                assert part.steps == full.steps[:n]
                assert part.decision == "keep going"
                assert part.stopping_point is None
