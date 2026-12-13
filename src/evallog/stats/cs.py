"""Betting confidence sequence for the mean of values in [0, 1] (STA-5).

After every value, ``betting_cs`` gives an interval for the true mean. The
intervals stay valid however often they are checked: the chance that any of
them misses the true mean is at most ``alpha``.

The method is from Waudby-Smith and Ramdas (2024), "Estimating means of
bounded random variables by betting". The numbers match
``confseq.betting.betting_cs(x, alpha=alpha, running_intersection=True)``
with all other arguments at their defaults, except where the running
intersection is empty (see ``betting_cs``).

This module knows nothing about policies or pairs.

Names here, and what the paper and confseq call them:

- candidates: the grid of possible means (confseq ``breaks=1000``).
- money: the capital process, or wealth, of a gambler who bets against one
  candidate mean.
- two gamblers who share alpha: the hedged capital process with theta 1/2,
  combined by taking the larger one (confseq ``theta=0.5``,
  ``convex_comb=False``).
- bets: the predictable plug-in bets, lambda in the paper (confseq
  ``lambda_predmix_eb``).
- ``MAX_SHARE``: the truncation of the bets (confseq ``trunc_scale=0.5``,
  ``m_trunc=True``).
- shared part of the intervals: the running intersection.
"""

from __future__ import annotations

import numpy as np

# The candidate means are 0, 0.001, 0.002, ..., 1.
GRID_STEP = 0.001
GRID_POINTS = 1001
# A bet never risks more than this share of the gambler's money.
MAX_SHARE = 0.5


def betting_cs(z, alpha: float) -> tuple[np.ndarray, np.ndarray]:
    """Return the interval for the mean after each value of ``z``.

    Args:
        z: Values between 0 and 1, in the order they were observed.
        alpha: Allowed error rate, greater than 0 and less than 1.

    Returns:
        Two arrays, ``lower`` and ``upper``, with one number per value of
        ``z``. ``lower[i]`` and ``upper[i]`` bound the mean after the first
        ``i + 1`` values. For no values, two empty arrays.

    Each step's interval is cut down to the part it shares with all earlier
    intervals, so the interval never widens. If that shared part is empty
    (the data moved too much), the step's own interval is returned instead,
    and the interval widens there.

    Raises:
        ValueError: If a value of ``z`` is not between 0 and 1 (or is NaN),
            or ``alpha`` is not greater than 0 and less than 1.
    """
    z = np.asarray(z, dtype=float)
    _check_inputs(z, alpha)
    if z.size == 0:
        return np.empty(0), np.empty(0)

    # One row per candidate mean m, one column per step.
    candidates = np.linspace(0, 1, GRID_POINTS)
    m = candidates[:, np.newaxis]

    # Two gamblers play against each candidate m. One bets that the true
    # mean is above m, the other that it is below m. Each starts with 1.
    # The two share alpha, so each uses alpha / 2.
    bets = _bet_sizes(z, alpha / 2)
    with np.errstate(divide="ignore"):  # 0.5 / 0 is "no limit"
        bets_above = np.minimum(bets, MAX_SHARE / m)
        bets_below = np.minimum(bets, MAX_SHARE / (1 - m))

    # A value above m multiplies the first gambler's money by more than 1
    # and the second gambler's money by less than 1.
    with np.errstate(over="ignore"):  # very large money becomes inf
        money_above = np.cumprod(1 + bets_above * (z - m), axis=1)
        money_below = np.cumprod(1 - bets_below * (z - m), axis=1)

    # If m is the true mean, neither gambler is likely to get rich. So m
    # stays plausible while the richer gambler has at most 2 / alpha.
    plausible = np.maximum(money_above, money_below) / 2 <= 1 / alpha

    lower, upper = _own_intervals(plausible, candidates)

    # Keep only what each interval shares with all earlier intervals.
    shared_lower = np.maximum.accumulate(lower)
    shared_upper = np.minimum.accumulate(upper)
    empty = shared_lower > shared_upper
    return np.where(empty, lower, shared_lower), np.where(empty, upper, shared_upper)


def _check_inputs(z: np.ndarray, alpha: float) -> None:
    """Raise ``ValueError`` for a value or an ``alpha`` that is out of range."""
    # Written as "not (inside)" so that NaN, which fails every comparison,
    # is refused too.
    if not 0 < alpha < 1:
        raise ValueError(
            f"alpha must be greater than 0 and less than 1, not {alpha!r}."
        )
    outside = ~((z >= 0) & (z <= 1))
    if outside.any():
        first = int(np.argmax(outside))
        raise ValueError(
            f"Every value must be between 0 and 1, but value {first + 1} "
            f"is {float(z[first])!r}."
        )


def _bet_sizes(z: np.ndarray, alpha: float) -> np.ndarray:
    """Return the share of money to bet at each step.

    The bet at step t uses only the values before step t. It is large when
    those values vary little, and it shrinks as t grows. One made-up value of
    0.5 with variance 0.25 stands in before any real value is seen.
    """
    t = np.arange(1, len(z) + 1)
    mean_so_far = (0.5 + np.cumsum(z)) / (t + 1)
    variance_so_far = (0.25 + np.cumsum((z - mean_so_far) ** 2)) / (t + 1)
    # Step t may only use the variance of the first t - 1 values.
    variance_before = np.append(0.25, variance_so_far[:-1])
    return np.sqrt(2 * np.log(1 / alpha) / (t * np.log(1 + t) * variance_before))


def _own_intervals(
    plausible: np.ndarray, candidates: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Return each step's interval from that step's plausible candidates.

    The interval runs from the smallest to the largest plausible candidate,
    widened by one grid step on each side because the true mean can lie
    between two candidates. A step with no plausible candidate gets 0 to 1.
    """
    some = plausible.any(axis=0)
    smallest = np.argmax(plausible, axis=0)
    largest = len(candidates) - 1 - np.argmax(plausible[::-1], axis=0)
    lower = np.where(some, candidates[smallest] - GRID_STEP, 0.0)
    upper = np.where(some, candidates[largest] + GRID_STEP, 1.0)
    return np.maximum(lower, 0.0), np.minimum(upper, 1.0)
