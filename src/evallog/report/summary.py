"""Build structured comparison summaries, conclusions, and failure counts.

Implements REP-7, REP-8, and REP-9 cleanly separated from HTML/CSV rendering
and statistical estimation (STA-8). ``ComparisonStatus``, the conclusion text
and the method summary are defined in ``evallog.status`` and re-exported here.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from evallog.replay import (
    DECISION_BASELINE_BETTER,
    DECISION_INCONCLUSIVE,
    DECISION_KEEP_GOING,
    DECISION_NEW_BETTER,
    DECISION_NO_DATA,
    DECISION_NO_DIFF,
)
from evallog.schema import Trial
from evallog.status import (
    OPEN_DECISIONS,
    ComparisonStatus,
    MethodSummary,
    build_method_summary,
    format_alpha_percent,
    format_conclusion,
    status_from_replay,
    status_from_trajectory,
)
from evallog.study import StudyConfig

__all__ = [
    "OPEN_DECISIONS",
    "ComparisonRow",
    "ComparisonStatus",
    "FailureModeSummary",
    "MethodSummary",
    "PolicyFailureCounts",
    "PolicyOverview",
    "ReportData",
    "build_method_summary",
    "build_report_data",
    "format_alpha_percent",
    "format_conclusion",
    "status_from_replay",
    "status_from_trajectory",
    "summarize_failure_modes",
]


@dataclass(frozen=True)
class ComparisonRow:
    """One row of the comparison summary table (REP-7, REP-8, REP-12)."""

    study_id: str
    baseline: str
    policy: str
    task: str
    metric: str
    decision: str
    status_kind: str
    pairs_used: int
    stopping_point: int | None
    lower: float | None
    upper: float | None
    unpaired_count: int
    duplicate_count: int
    conclusion: str


@dataclass(frozen=True)
class PolicyOverview:
    """Descriptive per-policy counts across all study tasks (UC6 overall view)."""

    policy: str
    total_comparisons: int
    new_better_count: int
    baseline_better_count: int
    no_diff_count: int
    inconclusive_count: int
    keep_going_count: int
    no_data_count: int
    total_pairs_used: int


@dataclass(frozen=True)
class PolicyFailureCounts:
    """Recorded failure-mode counts for one policy (REP-9)."""

    policy: str
    total_trials: int
    recorded_failures: int
    counts: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class FailureModeSummary:
    """Failure-mode counts across the study (REP-9)."""

    has_failures: bool
    policies: tuple[PolicyFailureCounts, ...]


@dataclass(frozen=True)
class ReportData:
    """Single source of truth shared by HTML and CSV report writers."""

    study: StudyConfig
    generated_at: datetime
    rows: tuple[ComparisonRow, ...]
    policy_overviews: tuple[PolicyOverview, ...]
    method_summary: MethodSummary
    failure_summary: FailureModeSummary


def summarize_failure_modes(
    trials: Iterable[Trial],
    policies: Sequence[str] | None = None,
) -> FailureModeSummary:
    """Count non-empty ``failure_mode`` entries per policy (REP-9).

    Args:
        trials: Recorded ``Trial`` records to inspect.
        policies: Optional ordered sequence of policy names to include; when
            ``None``, discovers and sorts policies from ``trials``.

    Returns:
        ``FailureModeSummary`` recording total trials and sorted failure-mode
        counts per policy (ignoring blank/``None`` values cleanly).
    """
    trial_totals: Counter[str] = Counter()
    mode_counts: dict[str, Counter[str]] = defaultdict(Counter)

    allowed = set(policies) if policies is not None else None
    for trial in trials:
        if allowed is not None and trial.policy not in allowed:
            continue
        trial_totals[trial.policy] += 1
        reason = (trial.failure_mode or "").strip()
        if reason:
            mode_counts[trial.policy][reason] += 1

    ordered_policies: list[str]
    if policies is not None:
        ordered_policies = list(dict.fromkeys(policies))
    else:
        ordered_policies = sorted(trial_totals)

    summaries: list[PolicyFailureCounts] = []
    any_failures = False
    for policy in ordered_policies:
        counts_map = mode_counts[policy]
        sorted_counts = tuple(
            sorted(counts_map.items(), key=lambda item: (-item[1], item[0]))
        )
        recorded = sum(counts_map.values())
        if recorded > 0:
            any_failures = True
        summaries.append(
            PolicyFailureCounts(
                policy=policy,
                total_trials=trial_totals[policy],
                recorded_failures=recorded,
                counts=sorted_counts,
            )
        )

    return FailureModeSummary(
        has_failures=any_failures,
        policies=tuple(summaries),
    )


def _summarize_policy_overviews(
    config: StudyConfig,
    rows: Sequence[ComparisonRow],
) -> tuple[PolicyOverview, ...]:
    """Compute descriptive per-policy decision counts across all tasks.

    Args:
        config: Study settings defining ``config.policies`` order.
        rows: Per-comparison summary rows across all ``(policy, task)`` pairs.

    Returns:
        Tuple of ``PolicyOverview`` summaries, one per candidate policy in
        ``config.policies``.
    """
    rows_by_policy: dict[str, list[ComparisonRow]] = defaultdict(list)
    for row in rows:
        rows_by_policy[row.policy].append(row)

    overviews: list[PolicyOverview] = []
    for policy in config.policies:
        pol_rows = rows_by_policy[policy]
        counts = Counter(row.decision for row in pol_rows)
        overviews.append(
            PolicyOverview(
                policy=policy,
                total_comparisons=len(pol_rows),
                new_better_count=counts[DECISION_NEW_BETTER],
                baseline_better_count=counts[DECISION_BASELINE_BETTER],
                no_diff_count=counts[DECISION_NO_DIFF],
                inconclusive_count=counts[DECISION_INCONCLUSIVE],
                keep_going_count=counts[DECISION_KEEP_GOING],
                no_data_count=counts[DECISION_NO_DATA],
                total_pairs_used=sum(row.pairs_used for row in pol_rows),
            )
        )
    return tuple(overviews)


def build_report_data(
    config: StudyConfig,
    statuses: Sequence[ComparisonStatus],
    trials: Iterable[Trial] = (),
    *,
    generated_at: datetime | None = None,
) -> ReportData:
    """Assemble ``ReportData`` from study settings, comparison statuses, and trials.

    Every ``(policy, task)`` comparison in ``config.comparisons`` appears in the
    output; comparisons omitted from ``statuses`` default to ``"no data"``.

    Args:
        config: Verified study settings.
        statuses: Evaluated ``ComparisonStatus`` entries for study comparisons.
        trials: Recorded ``Trial`` items used to tabulate per-policy failure
            modes.
        generated_at: Optional report generation timestamp (defaults to
            current UTC time).

    Returns:
        ``ReportData`` shared as the single source of truth by HTML and CSV
        exporters.

    Raises:
        ValueError: If ``statuses`` contains a comparison outside
            ``config.comparisons`` or duplicates a ``(policy, task)`` pair.
    """
    expected = set(config.comparisons)
    status_map: dict[tuple[str, str], ComparisonStatus] = {}
    for status in statuses:
        key = (status.policy, status.task)
        if key not in expected:
            raise ValueError(f"Comparison {key!r} is not in study comparisons.")
        if key in status_map:
            raise ValueError(f"Duplicate comparison status for {key!r}.")
        status_map[key] = status

    rows: list[ComparisonRow] = []
    for policy, task in config.comparisons:
        status = status_map.get(
            (policy, task),
            ComparisonStatus(
                policy=policy,
                task=task,
                decision=DECISION_NO_DATA,
                pairs_used=0,
            ),
        )
        rows.append(
            ComparisonRow(
                study_id=config.study_id,
                baseline=config.baseline,
                policy=policy,
                task=task,
                metric=config.metric,
                decision=status.decision,
                status_kind="open" if status.decision in OPEN_DECISIONS else "settled",
                pairs_used=status.pairs_used,
                stopping_point=status.stopping_point,
                lower=status.lower,
                upper=status.upper,
                unpaired_count=status.unpaired_count,
                duplicate_count=status.duplicate_count,
                conclusion=format_conclusion(config, status),
            )
        )

    study_policies = (config.baseline, *config.policies)
    timestamp = (generated_at or datetime.now(UTC)).astimezone(UTC)
    return ReportData(
        study=config,
        generated_at=timestamp,
        rows=tuple(rows),
        policy_overviews=_summarize_policy_overviews(config, rows),
        method_summary=build_method_summary(config),
        failure_summary=summarize_failure_modes(trials, policies=study_policies),
    )
