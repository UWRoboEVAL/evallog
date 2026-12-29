"""Decide, pair by pair, whether one comparison can stop (STA-4, STA-6 to STA-8).

``evaluate_sequence`` takes the ordered pairs of one comparison (one new
policy against the baseline on one task) and returns a
``ComparisonTrajectory``: the interval for the difference after each pair,
the decision, and the pair where the decision was made. It is the function
that ``evallog replay``, the report and ``evallog status`` call.

How it works
------------
1. Check the settings. This happens first, also when there are no pairs, so
   a wrong setting is reported at once.
2. Check every difference. Each must be from -1 to 1.
3. Keep only the first ``max_trials`` pairs. With none left, the answer is
   "no data".
4. Compute the interval after each pair, on the 0 to 1 scale, at
   ``alpha / num_comparisons`` (see below), and map it back to the -1 to 1
   scale. One call to ``betting_cs`` gives all the steps: the interval after
   pair t depends only on pairs 1 to t.
5. Walk through the steps in order. At each step ask ``decide_step`` whether
   a rule holds. At the first step where one does, stop: that rule is the
   decision, and the pairs after it are not used.
6. If no rule ever held, the answer is "inconclusive" when all
   ``max_trials`` pairs were used, and "keep going" when fewer were.

Example: 60 pairs are given and a rule first holds at pair 37. Then
``steps`` has 37 entries. Entries 1 to 36 say "keep going". Entry 37 holds
the decision. Pairs 38 to 60 are not used.

Two scales
----------
A difference d (new policy minus baseline) is from -1 to 1. ``betting_cs``
needs values from 0 to 1, so each difference becomes ``(d + 1) / 2``. Each
limit x of the interval that comes back is turned into a difference again
with ``2 * x - 1``. The decision rules and everything the user sees use the
difference scale.

Why alpha is divided by the number of comparisons
-------------------------------------------------
``alpha`` is the error rate allowed for the whole study: the chance of any
wrong decision, in any comparison, should be at most ``alpha``. With K
comparisons, each one is run at ``alpha / K``. The chance that at least one
of them is wrong is then at most K * (alpha / K) = alpha. This is called the
Bonferroni correction. For example, 0.05 with 20 comparisons gives 0.0025
for each.

A note on widening
------------------
The interval can widen only at the deciding pair. ``betting_cs`` widens the
interval only when the new interval shares nothing with the earlier ones.
The step before had no decision, so its interval reached from 0 or below to
0 or above. An interval that shares nothing with it lies entirely above 0 or
entirely below 0, and there a rule holds.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from evallog.replay import (
    DECISION_INCONCLUSIVE,
    DECISION_KEEP_GOING,
    DECISION_NO_DATA,
    ComparisonTrajectory,
    PairedTrial,
    StepRecord,
    _validate_supported_correction,
)
from evallog.stats.cs import betting_cs
from evallog.stats.decision import decide_step
from evallog.study import _is_plain_int


def evaluate_sequence(
    pairs: Sequence[PairedTrial],
    *,
    alpha: float,
    delta: float,
    max_trials: int,
    num_comparisons: int,
    correction: str,
) -> ComparisonTrajectory:
    """Return the trajectory of one comparison.

    Args:
        pairs: The pairs in the order to use. Only ``difference`` is read, and
            it must be from -1 to 1 (new policy minus baseline). May be empty.
        alpha: Allowed error rate for the whole study, greater than 0 and less
            than 1.
        delta: Margin for "no meaningful difference", greater than 0 and less
            than 1.
        max_trials: Most pairs to use, a whole number of 1 or more. Pairs
            after the first ``max_trials`` are ignored.
        num_comparisons: Number of comparisons in the study (K), a whole
            number of 1 or more. The interval is computed at alpha / K.
        correction: How errors are controlled over the comparisons. Only
            ``"fwer"`` (Bonferroni) is supported.

    Returns:
        A ``ComparisonTrajectory`` with four fields. Their values in the four
        endings:

        - A rule holds at pair t: ``steps`` has t entries, the last one with
          the rule as its decision and the others "keep going";
          ``stopping_point`` and ``pairs_used`` are t; ``decision`` is the
          rule.
        - No rule holds and ``max_trials`` pairs were used: as above with
          t = ``max_trials``, but the decision is "inconclusive".
        - No rule holds and fewer than ``max_trials`` pairs were used:
          ``steps`` has one "keep going" entry per pair, ``stopping_point``
          is ``None``, ``pairs_used`` is the number of pairs and
          ``decision`` is "keep going".
        - No pairs: ``steps`` is empty, ``stopping_point`` is ``None``,
          ``pairs_used`` is 0 and ``decision`` is "no data".

    Raises:
        ValueError: If ``correction`` is not supported, ``alpha`` or
            ``delta`` is not greater than 0 and less than 1 (or is NaN),
            ``max_trials`` or ``num_comparisons`` is not a whole number of 1
            or more, or any difference in ``pairs`` is outside -1 to 1 (or is
            NaN).
    """
    # Before everything else, so that a study with no pairs yet still gets
    # told about a wrong setting.
    _check_settings(alpha, delta, max_trials, num_comparisons, correction)
    # Every pair given is checked, also those after the decision or beyond
    # max_trials, so that bad data is never hidden by an early stop.
    differences = _checked_differences(pairs)[:max_trials]
    if differences.size == 0:
        return ComparisonTrajectory(
            steps=(), stopping_point=None, decision=DECISION_NO_DATA, pairs_used=0
        )

    lower, upper = betting_cs((differences + 1) / 2, alpha / num_comparisons)
    # tolist() gives plain Python floats. numpy numbers would break
    # json.dumps and print as np.float64(...) in messages.
    lower = (2 * lower - 1).tolist()
    upper = (2 * upper - 1).tolist()
    return _walk(lower, upper, delta, max_trials)


def _walk(
    lower: list[float], upper: list[float], delta: float, max_trials: int
) -> ComparisonTrajectory:
    """Build the trajectory from the interval after each pair.

    Stops at the first step where a decision rule holds. If none holds, the
    ending depends on whether all ``max_trials`` pairs were used.
    """
    steps: list[StepRecord] = []
    for index, (low, high) in enumerate(zip(lower, upper, strict=True), start=1):
        rule = decide_step(low, high, delta)
        if rule is not None:
            steps.append(StepRecord(index, low, high, rule))
            return ComparisonTrajectory(
                steps=tuple(steps),
                stopping_point=index,
                decision=rule,
                pairs_used=index,
            )
        steps.append(StepRecord(index, low, high, DECISION_KEEP_GOING))

    pairs_used = len(steps)
    if pairs_used < max_trials:
        return ComparisonTrajectory(
            steps=tuple(steps),
            stopping_point=None,
            decision=DECISION_KEEP_GOING,
            pairs_used=pairs_used,
        )
    # The budget is used up. StepRecord is frozen, so build the last one again.
    last = steps[-1]
    steps[-1] = StepRecord(
        last.pair_index, last.lower, last.upper, DECISION_INCONCLUSIVE
    )
    return ComparisonTrajectory(
        steps=tuple(steps),
        stopping_point=pairs_used,
        decision=DECISION_INCONCLUSIVE,
        pairs_used=pairs_used,
    )


def _check_settings(
    alpha: float,
    delta: float,
    max_trials: int,
    num_comparisons: int,
    correction: str,
) -> None:
    """Raise ``ValueError`` for a setting that is out of range."""
    _validate_supported_correction(correction)
    # Written as "not (inside)" so that NaN, which fails every comparison,
    # is refused too. This checks the overall alpha, before dividing by K.
    if not 0 < alpha < 1:
        raise ValueError(f"alpha must be > 0 and < 1, not {alpha!r}.")
    if not 0 < delta < 1:
        raise ValueError(f"delta must be > 0 and < 1, not {delta!r}.")
    if not _is_plain_int(max_trials) or max_trials < 1:
        raise ValueError(f"max_trials must be an integer >= 1, not {max_trials!r}.")
    if not _is_plain_int(num_comparisons) or num_comparisons < 1:
        raise ValueError(
            f"num_comparisons must be an integer >= 1, not {num_comparisons!r}."
        )


def _checked_differences(pairs: Sequence[PairedTrial]) -> np.ndarray:
    """Return the difference of every pair as a float array, in order.

    Raises:
        ValueError: If a difference is outside -1 to 1 or is NaN. The message
            names the first bad one, counting pairs from 1.
    """
    differences = np.array([pair.difference for pair in pairs], dtype=float)
    # Written as "ok" so that NaN, which fails every comparison, is refused.
    ok = (differences >= -1) & (differences <= 1)
    if not ok.all():
        first = int(np.argmin(ok))
        raise ValueError(
            f"difference of pair {first + 1} must be between -1 and 1, "
            f"not {differences[first].item()!r}."
        )
    return differences
