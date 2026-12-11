"""Decision rules for one interval (STA-6).

``decide_step`` only looks at one interval. "keep going", "inconclusive" and
"no data" depend on how many pairs were used, so ``evaluate_sequence``
decides those.
"""

from __future__ import annotations

import math

from evallog.replay import (
    DECISION_BASELINE_BETTER,
    DECISION_NEW_BETTER,
    DECISION_NO_DIFF,
)


def decide_step(lower: float, upper: float, delta: float) -> str | None:
    """Return the first decision rule that holds for one interval, or ``None``.

    ``lower`` and ``upper`` bound the difference (new policy minus baseline)
    on the -1 to 1 scale. The rules are checked in this order, all with
    strict inequalities:

    1. "no meaningful difference": ``-delta < lower`` and ``upper < delta``
    2. "new policy is better": ``lower > 0``
    3. "baseline is better": ``upper < 0``

    Raises:
        ValueError: If ``lower`` or ``upper`` is NaN, or ``lower`` is greater
            than ``upper``.
    """
    if math.isnan(lower) or math.isnan(upper):
        raise ValueError(
            f"lower and upper must not be NaN, not {lower!r} and {upper!r}."
        )
    if lower > upper:
        raise ValueError(
            f"lower ({lower!r}) must not be greater than upper ({upper!r})."
        )

    if -delta < lower and upper < delta:
        return DECISION_NO_DIFF
    if lower > 0:
        return DECISION_NEW_BETTER
    if upper < 0:
        return DECISION_BASELINE_BETTER
    return None
