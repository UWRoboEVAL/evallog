"""Show, for each comparison, whether it can stop (CLI-1, CLI-2).

``evallog status`` reads a study and says, for each comparison (one new
policy against the baseline on one task), whether it can stop now. It prints
a table for people (CLI-1) or JSON for scripts and CI (``--json``). The exit
code tells a script the outcome at once (CLI-2). It never writes a file.

How it works
------------
1. Pair the trials of each comparison, in the order they were completed.
   A baseline trial can be paired in several comparisons, so a trial that
   is unpaired in one comparison may still be used in another.
2. Keep the first ``max_trials`` pairs. ``evallog replay`` does the same, so
   both give the engine the same input.
3. Give the pairs to the statistics engine and get a trajectory.
4. Turn the trajectory into a ``ComparisonStatus``, then print the table or
   the JSON.

Exit code
---------
- 3 when any comparison says the baseline is better.
- 4 when no comparison says that and any comparison is still open ("keep
  going" or "no data").
- 0 when every comparison is settled and none says the baseline is better.

Interval reset
--------------
``betting_cs`` gives, at each step, the running intersection of all the
intervals so far. An interval reset happens when that intersection becomes
empty: that step then uses its own interval, so it can be wider than the
step before. It can only happen at the deciding pair. When the difference
stays the same, it happens with probability at most alpha / K. It happens
more often when the difference changed during the study, for example after
a new policy version or a change of environment. So a reset is shown as a
warning: the trials should be checked.

Only the pairs up to the decision are checked, because the engine stops
there. A change that happens after the decision is not detected; it does not
make the decision wrong for the pairs it used. In practice a reset is rare,
because the interval is already very narrow before it can happen.

This module also defines ``ComparisonStatus`` and the functions that build
and describe it, which the report package reuses.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from numbers import Real

from evallog.model import (
    DECISION_BASELINE_BETTER,
    DECISION_INCONCLUSIVE,
    DECISION_KEEP_GOING,
    DECISION_NEW_BETTER,
    DECISION_NO_DIFF,
    OPEN_DECISIONS,
    UNDECIDED_DECISIONS,
    VALID_DECISIONS,
    ComparisonTrajectory,
    SequenceEvaluator,
)
from evallog.replay import SingleReplayResult, extract_paired_trials
from evallog.schema import Trial
from evallog.stats import evaluate_sequence
from evallog.study import StudyConfig

__all__ = [
    "EXIT_BASELINE_BETTER",
    "EXIT_OPEN",
    "EXIT_SETTLED",
    "OPEN_DECISIONS",
    "ComparisonStatus",
    "MethodSummary",
    "build_method_summary",
    "comparison_warnings",
    "compute_status",
    "exit_code",
    "format_alpha_percent",
    "format_conclusion",
    "format_interval",
    "format_status_table",
    "interval_reset_pair",
    "status_from_replay",
    "status_from_trajectory",
    "status_to_json",
]

EXIT_SETTLED = 0
EXIT_BASELINE_BETTER = 3
EXIT_OPEN = 4


@dataclass(frozen=True)
class ComparisonStatus:
    """Comparison outcome supplied by STA-8 or replay."""

    policy: str
    task: str
    decision: str
    pairs_used: int
    lower: float | None = None
    upper: float | None = None
    stopping_point: int | None = None
    unpaired_count: int = 0
    duplicate_count: int = 0
    trajectory: ComparisonTrajectory | None = None

    def __post_init__(self) -> None:
        """Validate status fields and confidence bounds after initialization.

        Raises:
            ValueError: If ``decision`` is unknown, any count is negative, only
                one of ``lower``/``upper`` is ``None``, or ``lower > upper``.
        """
        if self.decision not in VALID_DECISIONS:
            raise ValueError(f"Unknown comparison decision: {self.decision!r}.")
        if self.pairs_used < 0:
            raise ValueError(f"pairs_used must be >= 0, not {self.pairs_used!r}.")
        if self.unpaired_count < 0:
            raise ValueError(
                f"unpaired_count must be >= 0, not {self.unpaired_count!r}."
            )
        if self.duplicate_count < 0:
            raise ValueError(
                f"duplicate_count must be >= 0, not {self.duplicate_count!r}."
            )
        if (self.lower is None) != (self.upper is None):
            raise ValueError("lower and upper bounds must both be set or both None.")
        if (
            self.lower is not None
            and self.upper is not None
            and self.lower > self.upper
        ):
            raise ValueError(
                f"lower bound ({self.lower}) cannot exceed upper bound ({self.upper})."
            )


@dataclass(frozen=True)
class MethodSummary:
    """Study rules and citable statistical methodology description (REP-8)."""

    study_id: str
    baseline: str
    policies: tuple[str, ...]
    tasks: tuple[str, ...]
    metric: str
    alpha: float
    alpha_percent: str
    delta: float
    max_trials: int
    correction: str
    num_comparisons: int
    per_comparison_alpha: float
    guarantee_text: str
    citation_text: str


def format_alpha_percent(alpha: float) -> str:
    """Format an alpha level such as ``0.05`` as ``'5%'``.

    Args:
        alpha: Study-wide false-conclusion threshold in ``(0, 1)``.

    Returns:
        Percentage string without scientific notation (e.g., ``"5%"``).

    Raises:
        TypeError: If ``alpha`` is a ``bool`` or not a real number.
        ValueError: If ``alpha`` is outside ``(0, 1)``, non-finite, or loses
            precision under ``:g`` percentage formatting.
    """
    if isinstance(alpha, bool) or not isinstance(alpha, Real):
        raise TypeError(f"alpha must be a real number, not {type(alpha).__name__}.")

    if not (0 < alpha < 1):
        raise ValueError(
            f"alpha must be finite and satisfy 0 < alpha < 1, not {alpha!r}."
        )

    value = float(alpha)
    formatted = f"{value * 100:g}"
    parsed = float(formatted)
    if (
        not math.isfinite(value)
        or "e" in formatted.lower()
        or not (0.0 < parsed < 100.0)
        or not math.isclose(parsed / 100.0, value, rel_tol=1e-12, abs_tol=0.0)
    ):
        raise ValueError(
            f"alpha={alpha!r} cannot be formatted accurately without scientific "
            "notation using ':g'."
        )
    return f"{formatted}%"


def _format_interval_text(lower: float | None, upper: float | None) -> str:
    """Format a confidence interval for plain-English conclusions.

    Args:
        lower: Lower interval bound on the difference scale, or ``None``.
        upper: Upper interval bound on the difference scale, or ``None``.

    Returns:
        Formatted interval suffix (e.g., ``" [-0.100, +0.200]"``) or ``""``
        when either bound is ``None``.
    """
    text = format_interval(lower, upper, missing="")
    return f" {text}" if text else ""


def format_conclusion(
    config: StudyConfig,
    status: ComparisonStatus,
) -> str:
    """Build a plain-language one-sentence conclusion naming policies and alpha.

    Args:
        config: Study settings supplying baseline, metric, alpha, delta, and
            ``max_trials``.
        status: Comparison outcome and interval bounds for one ``(policy, task)``.

    Returns:
        Human-readable single-sentence conclusion describing the decision,
        involved policies, task, pair count, and study error rate.
    """
    err = format_alpha_percent(config.alpha)
    interval = _format_interval_text(status.lower, status.upper)
    interval_clause = f"; interval{interval}" if interval else ""
    base = config.baseline
    pol = status.policy
    task = status.task
    metric = config.metric
    pairs = status.pairs_used

    if status.decision == DECISION_NEW_BETTER:
        return (
            f"On {task}, {pol} outperforms {base} on {metric}, "
            f"tested at a {err} study error rate ({pairs} pairs{interval_clause})."
        )
    if status.decision == DECISION_BASELINE_BETTER:
        return (
            f"On {task}, {base} outperforms {pol} on {metric}, "
            f"tested at a {err} study error rate ({pairs} pairs{interval_clause})."
        )
    if status.decision == DECISION_NO_DIFF:
        return (
            f"On {task}, {pol} and {base} show no meaningful difference within "
            f"+/-{config.delta:g} on {metric}, tested at a {err} study error rate "
            f"({pairs} pairs{interval_clause})."
        )
    if status.decision == DECISION_INCONCLUSIVE:
        return (
            f"On {task}, {pol} vs. {base} on {metric} is inconclusive after "
            f"{pairs} pairs (max_trials={config.max_trials}) at a {err} study "
            f"error rate{interval_clause}."
        )
    if status.decision == DECISION_KEEP_GOING:
        return (
            f"On {task}, {pol} vs. {base} on {metric} is still undecided after "
            f"{pairs} pairs at a {err} study error rate; keep collecting trials."
        )
    return f"On {task}, {pol} vs. {base} has no paired trials yet."


def status_from_trajectory(
    policy: str,
    task: str,
    trajectory: ComparisonTrajectory,
    *,
    unpaired_count: int = 0,
    duplicate_count: int = 0,
) -> ComparisonStatus:
    """Convert an STA-8 trajectory and pairing counts into ``ComparisonStatus``.

    Args:
        policy: Candidate policy name.
        task: Task name.
        trajectory: Sequential evaluation output from ``STA-8``.
        unpaired_count: Number of trials excluded due to missing partners.
        duplicate_count: Number of repeated trials ignored for the same pair.

    Returns:
        ``ComparisonStatus`` carrying final bounds, decision, pair count, and
        the attached ``trajectory``.
    """
    lower: float | None = None
    upper: float | None = None
    if trajectory.steps:
        if (
            trajectory.stopping_point is not None
            and 1 <= trajectory.stopping_point <= len(trajectory.steps)
        ):
            step = trajectory.steps[trajectory.stopping_point - 1]
        else:
            step = trajectory.steps[-1]
        lower = step.lower
        upper = step.upper

    stopping_point = (
        None
        if trajectory.decision in UNDECIDED_DECISIONS
        else trajectory.stopping_point
    )
    return ComparisonStatus(
        policy=policy,
        task=task,
        decision=trajectory.decision,
        pairs_used=trajectory.pairs_used,
        lower=lower,
        upper=upper,
        stopping_point=stopping_point,
        unpaired_count=unpaired_count,
        duplicate_count=duplicate_count,
        trajectory=trajectory,
    )


def status_from_replay(result: SingleReplayResult) -> ComparisonStatus:
    """Convert a ``SingleReplayResult`` into ``ComparisonStatus``.

    Args:
        result: Single-order replay result for one comparison.

    Returns:
        ``ComparisonStatus`` extracted from ``result.trajectory`` and pairing
        diagnostics.
    """
    return status_from_trajectory(
        policy=result.policy,
        task=result.task,
        trajectory=result.trajectory,
        unpaired_count=result.unpaired_count,
        duplicate_count=result.duplicate_count,
    )


def build_method_summary(config: StudyConfig) -> MethodSummary:
    """Create the study-rules and citable method summary (REP-8).

    Args:
        config: Verified study settings.

    Returns:
        ``MethodSummary`` containing ``num_comparisons``,
        ``per_comparison_alpha``, plain-language error-guarantee prose, and
        a citable method reference.
    """
    num_comparisons = len(config.comparisons)
    per_comp_alpha = config.alpha / num_comparisons
    alpha_pct = format_alpha_percent(config.alpha)
    correction_label = (
        "Bonferroni family-wise error control (FWER, alpha / K per comparison)"
        if config.correction == "fwer"
        else "false discovery rate control (FDR)"
    )
    guarantee_text = (
        f"Anytime-valid paired betting confidence sequences evaluated on the "
        f"{config.metric!r} metric across K={num_comparisons} comparisons using "
        f"{correction_label}, keeping overall false-conclusion probability at or "
        f"below {alpha_pct} regardless of how often results are checked. "
        f"Equivalence margin: +/-{config.delta:g}; maximum pairs per comparison: "
        f"{config.max_trials}."
    )
    citation_text = (
        "Waudby-Smith, I., & Ramdas, A. (2024). Estimating means of bounded "
        "random variables by betting. Journal of the Royal Statistical Society "
        "Series B (arXiv:2010.09686). Sequential decisions evaluated via evallog."
    )
    return MethodSummary(
        study_id=config.study_id,
        baseline=config.baseline,
        policies=config.policies,
        tasks=config.tasks,
        metric=config.metric,
        alpha=config.alpha,
        alpha_percent=alpha_pct,
        delta=config.delta,
        max_trials=config.max_trials,
        correction=config.correction,
        num_comparisons=num_comparisons,
        per_comparison_alpha=per_comp_alpha,
        guarantee_text=guarantee_text,
        citation_text=citation_text,
    )


def compute_status(
    config: StudyConfig,
    trials: Sequence[Trial],
    *,
    evaluate: SequenceEvaluator | None = None,
) -> tuple[ComparisonStatus, ...]:
    """Work out the status of every comparison of a study.

    Only the first ``max_trials`` pairs of each comparison are used. This
    mirrors ``replay``, so both give the engine the same input. The engine is
    called also when a comparison has no pairs.

    Args:
        config: The settings of the study.
        trials: The trials of the study.
        evaluate: The engine. ``None`` means ``evaluate_sequence``.

    Returns:
        One status per comparison, in the order of ``config.comparisons``.
    """
    evaluate = evaluate_sequence if evaluate is None else evaluate
    num_comparisons = build_method_summary(config).num_comparisons
    statuses = []
    for policy, task in config.comparisons:
        extraction = extract_paired_trials(
            trials,
            baseline=config.baseline,
            policy=policy,
            task=task,
            metric=config.metric,
            sort_by_timestamp=True,
        )
        pairs = extraction.pairs[: config.max_trials]
        trajectory = evaluate(
            pairs,
            alpha=config.alpha,
            delta=config.delta,
            max_trials=config.max_trials,
            num_comparisons=num_comparisons,
            correction=config.correction,
        )
        statuses.append(
            status_from_trajectory(
                policy,
                task,
                trajectory,
                unpaired_count=extraction.unpaired_count,
                duplicate_count=extraction.duplicate_count,
            )
        )
    return tuple(statuses)


def interval_reset_pair(trajectory: ComparisonTrajectory) -> int | None:
    """Return the pair where the interval first gets wider, or ``None``.

    Args:
        trajectory: The steps of one comparison.

    Returns:
        The ``pair_index`` of the first step whose lower limit is below, or
        whose upper limit is above, the one of the step before.
    """
    for previous, step in zip(trajectory.steps, trajectory.steps[1:], strict=False):
        if step.lower < previous.lower or step.upper > previous.upper:
            return step.pair_index
    return None


def exit_code(statuses: Sequence[ComparisonStatus]) -> int:
    """Return 3 if any baseline is better, else 4 if any is open, else 0."""
    decisions = [status.decision for status in statuses]
    if DECISION_BASELINE_BETTER in decisions:
        return EXIT_BASELINE_BETTER
    if any(decision in OPEN_DECISIONS for decision in decisions):
        return EXIT_OPEN
    return EXIT_SETTLED


def format_interval(
    lower: float | None,
    upper: float | None,
    *,
    missing: str = "no interval",
) -> str:
    """Write an interval as ``[-0.100, +0.200]``.

    Args:
        lower: Lower interval bound on the difference scale, or ``None``.
        upper: Upper interval bound on the difference scale, or ``None``.
        missing: Text to use when there is no interval.

    Returns:
        The formatted interval, or ``missing`` when either bound is ``None``.
    """
    if lower is None or upper is None:
        return missing
    return f"[{lower:+.3f}, {upper:+.3f}]"


def _trials(count: int) -> str:
    """Return "trial" for 1 and "trials" otherwise."""
    return "trial" if count == 1 else "trials"


def _reset_pair_of(status: ComparisonStatus) -> int | None:
    """Return the interval reset pair of a status, or ``None``."""
    if status.trajectory is None:
        return None
    return interval_reset_pair(status.trajectory)


def comparison_warnings(status: ComparisonStatus) -> list[str]:
    """Return the warning texts of one comparison."""
    messages = []
    if status.unpaired_count > 0:
        n = status.unpaired_count
        messages.append(
            f"{n} unpaired {_trials(n)} in this comparison (no partner with "
            "the same pair_id), not used here"
        )
    if status.duplicate_count > 0:
        n = status.duplicate_count
        messages.append(
            f"{n} duplicate {_trials(n)} not used "
            "(the first trial of each pair_id was kept)"
        )
    reset = _reset_pair_of(status)
    if reset is not None:
        messages.append(
            f"interval reset at pair {reset}: the interval there shares "
            "nothing with the earlier ones. The difference may have changed "
            "during the study (for example a new policy version or "
            "environment); check the trials."
        )
    return messages


def format_status_table(
    config: StudyConfig,
    statuses: Sequence[ComparisonStatus],
) -> str:
    """Write the status of every comparison as text for people.

    Each comparison has a row and, under it, the reason. A settled row
    starts with ``STOP``. Warnings, if any, come at the end.
    """
    summary = build_method_summary(config)
    lines = [
        (
            f"Study: {config.study_id} | baseline: {config.baseline} "
            f"| metric: {config.metric}"
        ),
        (
            f"Error rate: {config.alpha:g} for the study, "
            f"{summary.per_comparison_alpha:.4g} per comparison "
            f"({summary.num_comparisons} comparisons, Bonferroni)"
        ),
        "",
    ]
    cells = [
        [
            status.policy,
            status.task,
            status.decision,
            f"{status.pairs_used} pairs",
            format_interval(status.lower, status.upper),
        ]
        for status in statuses
    ]
    widths = [max(len(row[i]) for row in cells) for i in range(5)] if cells else []
    for status, row in zip(statuses, cells, strict=True):
        padded = " | ".join(
            cell.ljust(width) for cell, width in zip(row, widths, strict=True)
        )
        prefix = "      " if status.decision in OPEN_DECISIONS else "STOP  "
        lines.append((prefix + padded).rstrip())
        lines.append("      " + format_conclusion(config, status))

    warnings = [
        f"  {status.policy} | {status.task}: {message}"
        for status in statuses
        for message in comparison_warnings(status)
    ]
    if warnings:
        lines.extend(["", "Warnings:", *warnings])
    return "\n".join(lines)


def status_to_json(
    config: StudyConfig,
    statuses: Sequence[ComparisonStatus],
) -> str:
    """Write the status of every comparison as JSON text for scripts."""
    summary = build_method_summary(config)
    payload = {
        "study_id": config.study_id,
        "alpha": config.alpha,
        "num_comparisons": summary.num_comparisons,
        "per_comparison_alpha": summary.per_comparison_alpha,
        "exit_code": exit_code(statuses),
        "comparisons": [
            {
                "policy": status.policy,
                "task": status.task,
                "decision": status.decision,
                "settled": status.decision not in OPEN_DECISIONS,
                "pairs_used": status.pairs_used,
                "stopping_point": status.stopping_point,
                "lower": status.lower,
                "upper": status.upper,
                "unpaired_count": status.unpaired_count,
                "duplicate_count": status.duplicate_count,
                "interval_reset_pair": _reset_pair_of(status),
                "reason": format_conclusion(config, status),
            }
            for status in statuses
        ],
    }
    return json.dumps(payload, indent=2)
