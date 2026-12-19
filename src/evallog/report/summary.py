"""Build structured comparison summaries, conclusions, and failure counts.

Implements REP-7, REP-8, and REP-9 cleanly separated from HTML/CSV rendering
and statistical estimation (STA-8).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from numbers import Real

from evallog.replay import (
    DECISION_BASELINE_BETTER,
    DECISION_INCONCLUSIVE,
    DECISION_KEEP_GOING,
    DECISION_NEW_BETTER,
    DECISION_NO_DATA,
    DECISION_NO_DIFF,
    UNDECIDED_DECISIONS,
    VALID_DECISIONS,
    ComparisonTrajectory,
    SingleReplayResult,
)
from evallog.schema import Trial
from evallog.study import StudyConfig

OPEN_DECISIONS: frozenset[str] = frozenset({DECISION_KEEP_GOING, DECISION_NO_DATA})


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
    if lower is None or upper is None:
        return ""
    return f" [{lower:+.3f}, {upper:+.3f}]"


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
