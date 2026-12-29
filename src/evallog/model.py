"""Types and constants that every layer of evallog shares.

The decision strings, one pair of trials, and the trajectory that the
statistics engine returns. This module imports only the standard library, so
any other module can import it. ``evallog.replay`` re-exports these names.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

DECISION_NEW_BETTER = "new policy is better"
DECISION_BASELINE_BETTER = "baseline is better"
DECISION_NO_DIFF = "no meaningful difference"
DECISION_INCONCLUSIVE = "inconclusive"
DECISION_KEEP_GOING = "keep going"
DECISION_NO_DATA = "no data"

CONCLUSIVE_DECISIONS: frozenset[str] = frozenset(
    {
        DECISION_NEW_BETTER,
        DECISION_BASELINE_BETTER,
        DECISION_NO_DIFF,
    }
)
UNDECIDED_DECISIONS: frozenset[str] = frozenset(
    {
        DECISION_KEEP_GOING,
        DECISION_INCONCLUSIVE,
        DECISION_NO_DATA,
    }
)
VALID_DECISIONS: frozenset[str] = CONCLUSIVE_DECISIONS | UNDECIDED_DECISIONS
OPEN_DECISIONS: frozenset[str] = frozenset({DECISION_KEEP_GOING, DECISION_NO_DATA})


def validate_supported_correction(correction: str) -> None:
    """Ensure the study's multiple-comparison correction method is supported.

    Args:
        correction: Multiple-comparison correction name from ``StudyConfig``.

    Raises:
        ValueError: If ``correction`` is ``"fdr"`` (not yet supported) or any
            value other than ``"fwer"``.
    """
    if correction == "fdr":
        raise ValueError("Correction method 'fdr' is not supported yet; use 'fwer'.")
    if correction != "fwer":
        raise ValueError(f"Unsupported correction method: {correction!r}.")


def is_plain_int(value: object) -> bool:
    """Return True for integers, excluding bool.

    Args:
        value: Any value.

    Returns:
        True only for an int that is not a bool.
    """
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class PairedTrial:
    """One complete baseline/policy trial pair on a single task."""

    pair_id: str
    task: str
    baseline_outcome: float
    policy_outcome: float
    difference: float
    completed_at: datetime
    baseline_trial_id: str
    policy_trial_id: str


@dataclass(frozen=True)
class StepRecord:
    """One sequential evaluation update returned by STA-8 after a pair."""

    pair_index: int
    lower: float
    upper: float
    decision: str


@dataclass(frozen=True)
class ComparisonTrajectory:
    """Full sequential trajectory returned by STA-8 for one ordered sequence."""

    steps: tuple[StepRecord, ...]
    stopping_point: int | None
    decision: str
    pairs_used: int


class SequenceEvaluator(Protocol):
    """Callable matching STA-8's sequential comparison interface."""

    def __call__(
        self,
        pairs: Sequence[PairedTrial],
        *,
        alpha: float,
        delta: float,
        max_trials: int,
        num_comparisons: int,
        correction: str,
    ) -> ComparisonTrajectory:
        """Evaluate ordered pairs sequentially and return intervals and a decision.

        Args:
            pairs: Complete ``PairedTrial`` sequence in evaluation order.
            alpha: Study-wide error rate in ``(0, 1)``.
            delta: Equivalence margin in ``(0, 1)``.
            max_trials: Maximum pairs evaluated before stopping as inconclusive.
            num_comparisons: Total number of comparisons ``K`` in the study.
            correction: Multiple-comparison control method (``"fwer"``).

        Returns:
            ``ComparisonTrajectory`` recording per-step bounds, decision, and
            stopping point.
        """
