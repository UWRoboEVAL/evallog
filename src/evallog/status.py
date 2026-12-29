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
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from evallog.model import (
    DECISION_BASELINE_BETTER,
    ComparisonTrajectory,
    SequenceEvaluator,
)
from evallog.replay import extract_paired_trials
from evallog.report.summary import (
    OPEN_DECISIONS,
    ComparisonStatus,
    build_method_summary,
    format_conclusion,
    status_from_trajectory,
)
from evallog.schema import Trial
from evallog.stats import evaluate_sequence
from evallog.study import StudyConfig

EXIT_SETTLED = 0
EXIT_BASELINE_BETTER = 3
EXIT_OPEN = 4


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


def _interval_cell(lower: float | None, upper: float | None) -> str:
    """Write an interval as ``[-0.100, +0.200]``, or ``no interval``."""
    if lower is None or upper is None:
        return "no interval"
    return f"[{lower:+.3f}, {upper:+.3f}]"


def _trials(count: int) -> str:
    """Return "trial" for 1 and "trials" otherwise."""
    return "trial" if count == 1 else "trials"


def _reset_pair_of(status: ComparisonStatus) -> int | None:
    """Return the interval reset pair of a status, or ``None``."""
    if status.trajectory is None:
        return None
    return interval_reset_pair(status.trajectory)


def _warnings(status: ComparisonStatus) -> list[str]:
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
            _interval_cell(status.lower, status.upper),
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
        for message in _warnings(status)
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
