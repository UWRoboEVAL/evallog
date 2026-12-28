"""Replay recorded trial histories through sequential decision rules.

Implements the replay responsibilities (REP-1 to REP-4, REP-6) without
embedding statistical estimation logic: callers pass an evaluator matching
the Statistics engine's STA-8 contract.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from importlib import resources
from statistics import fmean, median
from typing import Literal, Protocol

import numpy as np

from evallog.schema import Trial
from evallog.store import load_trials_from_csv
from evallog.study import (
    METRICS,
    StudyConfig,  # also keeps replay.StudyConfig importable
    _is_plain_int,
    load_study_config,
)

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

ORDERS: tuple[str, ...] = ("original", "random")

_SAMPLE_PACKAGE = "evallog"
_SAMPLE_SUBDIR = "sample_data"


def _validate_supported_correction(correction: str) -> None:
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


def _validate_replay_options(order: str, n_orders: int, seed: int | None) -> None:
    """Validate replay ordering mode, shuffle count, and RNG seed.

    Args:
        order: Replay ordering mode (``"original"`` or ``"random"``).
        n_orders: Number of random shuffles (must be ``>= 1`` for random).
        seed: Non-negative integer seed required when ``order == "random"``.

    Raises:
        ValueError: If ``order`` is unknown or ``n_orders``/``seed`` are not
            valid plain integers in their allowed ranges.
    """
    if order not in ORDERS:
        raise ValueError(f"order must be 'original' or 'random', not {order!r}.")
    if order == "random":
        if not _is_plain_int(n_orders) or n_orders < 1:
            raise ValueError(f"n_orders must be an integer >= 1, not {n_orders!r}.")
        if not _is_plain_int(seed) or seed < 0:
            raise ValueError(f"seed must be a non-negative integer, not {seed!r}.")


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
class PairExtraction:
    """Paired trials and pairing diagnostics for one comparison."""

    pairs: tuple[PairedTrial, ...]
    unpaired_count: int
    duplicate_count: int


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


@dataclass(frozen=True)
class SingleReplayResult:
    """Replay result for one comparison in one pair order."""

    policy: str
    task: str
    decision: str
    stopping_point: int | None
    pairs_used: int
    available_pairs: int
    trials_saved: int
    matches_full_data: bool | None
    full_data_decision: str
    unpaired_count: int
    duplicate_count: int
    trajectory: ComparisonTrajectory


@dataclass(frozen=True)
class RandomRunRecord:
    """Lightweight summary of one shuffled replay iteration."""

    decision: str
    stopping_point: int | None
    pairs_used: int
    trials_saved: int
    matches_full_data: bool | None


@dataclass(frozen=True)
class RandomReplayResult:
    """Aggregated replay statistics across ``N`` seeded pair shuffles."""

    policy: str
    task: str
    n_orders: int
    seed: int
    available_pairs: int
    full_data_decision: str
    n_settled: int
    n_undecided: int
    n_matches_full_data: int
    agreement_rate: float | None
    settled_agreement_rate: float | None
    stopping_points: tuple[int, ...]
    min_stopping_point: int | None
    median_stopping_point: float | None
    max_stopping_point: int | None
    mean_stopping_point: float | None
    median_trials_saved: float
    mean_trials_saved: float
    decision_counts: dict[str, int]
    unpaired_count: int
    duplicate_count: int
    runs: tuple[RandomRunRecord, ...]


@dataclass(frozen=True)
class StudyReplaySummary:
    """Replay results across all comparisons in a study."""

    study: StudyConfig
    order: Literal["original", "random"]
    n_orders: int
    seed: int | None
    comparisons: tuple[SingleReplayResult | RandomReplayResult, ...]


def order_trials_chronologically(trials: Iterable[Trial]) -> list[Trial]:
    """Return trials sorted stably by ``timestamp``, preserving file order on ties.

    Args:
        trials: Recorded ``Trial`` objects in file order.

    Returns:
        New list of ``Trial`` objects ordered chronologically by
        ``trial.timestamp`` without mutating the input iterable.
    """
    return sorted(trials, key=lambda trial: trial.timestamp)


def _trial_outcome(trial: Trial, metric: str) -> float:
    """Extract the numeric study metric outcome from a single trial.

    Args:
        trial: Recorded ``Trial`` instance.
        metric: Study metric name, either ``"success"`` or ``"progress"``.

    Returns:
        Metric outcome converted to ``float``.

    Raises:
        ValueError: If the requested metric field on ``trial`` is ``None``.
    """
    value = trial.success if metric == "success" else trial.progress
    if value is None:
        raise ValueError(
            f"Trial {trial.trial_id!r} is missing required metric {metric!r}."
        )
    return float(value)


def extract_paired_trials(
    trials: Iterable[Trial],
    *,
    baseline: str,
    policy: str,
    task: str,
    metric: str = "success",
    sort_by_timestamp: bool = True,
) -> PairExtraction:
    """Pair baseline and policy trials on ``task`` by ``pair_id`` (STA-2, STA-3).

    When ``sort_by_timestamp`` is ``True``, trials are first stably sorted by
    ``timestamp`` so equal timestamps keep their file order. Duplicate trials for
    the same ``(policy, pair_id)`` are ignored after the first and counted.
    Pairs are emitted in the order their second partner arrives.

    Args:
        trials: Recorded ``Trial`` records in file order.
        baseline: Baseline policy name.
        policy: Candidate policy name compared against ``baseline``.
        task: Task name to filter trials on.
        metric: Outcome metric (``"success"`` or ``"progress"``).
        sort_by_timestamp: Whether to sort stably by ``timestamp`` before
            pairing; when ``False``, uses raw input order.

    Returns:
        ``PairExtraction`` holding ordered ``PairedTrial`` objects alongside
        ``unpaired_count`` and ``duplicate_count`` diagnostics.

    Raises:
        ValueError: If ``metric`` is invalid or a paired trial lacks the metric.
    """
    if metric not in METRICS:
        raise ValueError(f"metric must be 'success' or 'progress', not {metric!r}.")

    relevant = [
        trial
        for trial in trials
        if trial.task == task and trial.policy in (baseline, policy)
    ]
    if sort_by_timestamp:
        relevant = order_trials_chronologically(relevant)

    first_by_key: dict[tuple[str, str], Trial] = {}
    pairs_seen: dict[str, dict[str, Trial]] = {}
    paired: list[PairedTrial] = []
    duplicate_count = 0
    missing_pair_id_count = 0

    for trial in relevant:
        if trial.pair_id is None:
            missing_pair_id_count += 1
            continue

        key = (trial.policy, trial.pair_id)
        if key in first_by_key:
            duplicate_count += 1
            continue

        first_by_key[key] = trial
        bucket = pairs_seen.setdefault(trial.pair_id, {})
        bucket[trial.policy] = trial

        if baseline in bucket and policy in bucket:
            base_trial = bucket[baseline]
            pol_trial = bucket[policy]
            base_val = _trial_outcome(base_trial, metric)
            pol_val = _trial_outcome(pol_trial, metric)
            paired.append(
                PairedTrial(
                    pair_id=trial.pair_id,
                    task=task,
                    baseline_outcome=base_val,
                    policy_outcome=pol_val,
                    difference=pol_val - base_val,
                    completed_at=trial.timestamp,
                    baseline_trial_id=base_trial.trial_id,
                    policy_trial_id=pol_trial.trial_id,
                )
            )

    unpaired_with_id = sum(1 for bucket in pairs_seen.values() if len(bucket) == 1)
    return PairExtraction(
        pairs=tuple(paired),
        unpaired_count=missing_pair_id_count + unpaired_with_id,
        duplicate_count=duplicate_count,
    )


def generate_pair_shuffles(
    pairs: Sequence[PairedTrial],
    n_orders: int,
    seed: int,
) -> list[tuple[PairedTrial, ...]]:
    """Generate ``n_orders`` deterministic shuffles of complete pairs.

    Args:
        pairs: Complete ``PairedTrial`` sequence to permute.
        n_orders: Number of random permutations to generate (``>= 1``).
        seed: Non-negative RNG seed for ``numpy.random.default_rng``.

    Returns:
        List of ``n_orders`` tuples, each containing a permutation of ``pairs``
        (or empty tuples when ``pairs`` is empty).

    Raises:
        ValueError: If ``n_orders < 1`` or ``seed < 0`` (or not plain ints).
    """
    _validate_replay_options("random", n_orders, seed)
    if not pairs:
        return [() for _ in range(n_orders)]

    rng = np.random.default_rng(seed)
    n_pairs = len(pairs)
    return [
        tuple(pairs[idx] for idx in rng.permutation(n_pairs)) for _ in range(n_orders)
    ]


def compute_trials_saved(
    decision: str,
    stopping_point: int | None,
    available_pairs: int,
) -> int:
    """Compute hypothetical trials saved relative to ``available_pairs``.

    Args:
        decision: Final decision string returned for the sequence.
        stopping_point: 1-based pair index where a decision occurred, or ``None``.
        available_pairs: Total number of complete pairs available in the study.

    Returns:
        Non-negative integer ``available_pairs - stopping_point`` for conclusive
        decisions, or ``0`` when undecided or ``stopping_point`` is ``None``.
    """
    if decision not in CONCLUSIVE_DECISIONS or stopping_point is None:
        return 0
    return max(0, available_pairs - stopping_point)


def _normalize_stopping_point(trajectory: ComparisonTrajectory) -> int | None:
    """Return stopping point only when a conclusive decision was reached.

    Args:
        trajectory: Sequential evaluation output from ``STA-8``.

    Returns:
        ``trajectory.stopping_point`` when ``trajectory.decision`` is conclusive;
        otherwise ``None`` (normalizing ``"inconclusive"`` at ``max_trials`` to
        undecided for replay stopping-point aggregations).

    Raises:
        ValueError: If ``trajectory.decision`` is not a recognized decision.
    """
    if trajectory.decision not in VALID_DECISIONS:
        raise ValueError(f"Unknown decision from evaluator: {trajectory.decision!r}.")
    if trajectory.decision in CONCLUSIVE_DECISIONS:
        return trajectory.stopping_point
    return None


def _run_sequence(
    pairs: Sequence[PairedTrial],
    config: StudyConfig,
    evaluate: SequenceEvaluator,
) -> tuple[ComparisonTrajectory, str, int | None]:
    """Evaluate one ordered pair slice up to ``config.max_trials``.

    Args:
        pairs: Ordered complete pairs for one comparison.
        config: Verified study settings supplying ``alpha``, ``delta``,
            ``max_trials``, ``comparisons``, and ``correction``.
        evaluate: Sequential evaluator callable (``STA-8``).

    Returns:
        Tuple ``(trajectory, decision, normalized_stopping_point)``.
    """
    bounded = tuple(pairs[: config.max_trials])
    trajectory = evaluate(
        bounded,
        alpha=config.alpha,
        delta=config.delta,
        max_trials=config.max_trials,
        num_comparisons=len(config.comparisons),
        correction=config.correction,
    )
    stopping_point = _normalize_stopping_point(trajectory)
    return trajectory, trajectory.decision, stopping_point


def _empty_single_result(
    policy: str,
    task: str,
    extraction: PairExtraction,
    full_data_decision: str,
) -> SingleReplayResult:
    """Build a ``no data`` single-order replay result.

    Args:
        policy: Candidate policy name.
        task: Task name.
        extraction: Empty ``PairExtraction`` containing unpaired/duplicate counts.
        full_data_decision: Reference full-data decision string.

    Returns:
        ``SingleReplayResult`` representing 0 available pairs.
    """
    empty_traj = ComparisonTrajectory(
        steps=(), stopping_point=None, decision=DECISION_NO_DATA, pairs_used=0
    )
    return SingleReplayResult(
        policy=policy,
        task=task,
        decision=DECISION_NO_DATA,
        stopping_point=None,
        pairs_used=0,
        available_pairs=0,
        trials_saved=0,
        matches_full_data=None,
        full_data_decision=full_data_decision,
        unpaired_count=extraction.unpaired_count,
        duplicate_count=extraction.duplicate_count,
        trajectory=empty_traj,
    )


def _empty_random_result(
    policy: str,
    task: str,
    extraction: PairExtraction,
    n_orders: int,
    seed: int,
    full_data_decision: str,
) -> RandomReplayResult:
    """Build a ``no data`` random-order replay summary.

    Args:
        policy: Candidate policy name.
        task: Task name.
        extraction: Empty ``PairExtraction`` containing unpaired/duplicate counts.
        n_orders: Number of random shuffles requested.
        seed: RNG seed for the random replay run.
        full_data_decision: Reference full-data decision string.

    Returns:
        ``RandomReplayResult`` populated with ``n_orders`` ``no data`` runs.
    """
    runs = tuple(
        RandomRunRecord(
            decision=DECISION_NO_DATA,
            stopping_point=None,
            pairs_used=0,
            trials_saved=0,
            matches_full_data=None,
        )
        for _ in range(n_orders)
    )
    return RandomReplayResult(
        policy=policy,
        task=task,
        n_orders=n_orders,
        seed=seed,
        available_pairs=0,
        full_data_decision=full_data_decision,
        n_settled=0,
        n_undecided=n_orders,
        n_matches_full_data=0,
        agreement_rate=None,
        settled_agreement_rate=None,
        stopping_points=(),
        min_stopping_point=None,
        median_stopping_point=None,
        max_stopping_point=None,
        mean_stopping_point=None,
        median_trials_saved=0.0,
        mean_trials_saved=0.0,
        decision_counts={DECISION_NO_DATA: n_orders},
        unpaired_count=extraction.unpaired_count,
        duplicate_count=extraction.duplicate_count,
        runs=runs,
    )


def _resolve_full_data_decision(
    pairs: Sequence[PairedTrial],
    config: StudyConfig,
    evaluate: SequenceEvaluator,
    explicit_decision: str | None,
) -> str:
    """Return full-data reference decision across all available pairs.

    Args:
        pairs: All complete pairs for one comparison.
        config: Verified study settings.
        evaluate: Sequential evaluator callable (``STA-8``).
        explicit_decision: Optional caller-supplied reference decision override.

    Returns:
        Reference decision string evaluated across all ``pairs`` (or
        ``"no data"`` when ``pairs`` is empty).

    Raises:
        ValueError: If ``explicit_decision`` is not a recognized decision string.
    """
    if explicit_decision is not None:
        if explicit_decision not in VALID_DECISIONS:
            raise ValueError(f"Invalid full_data_decision: {explicit_decision!r}.")
        return explicit_decision
    if not pairs:
        return DECISION_NO_DATA
    full_traj = evaluate(
        pairs,
        alpha=config.alpha,
        delta=config.delta,
        max_trials=max(config.max_trials, len(pairs)),
        num_comparisons=len(config.comparisons),
        correction=config.correction,
    )
    _normalize_stopping_point(full_traj)
    return full_traj.decision


def _aggregate_random_runs(
    *,
    policy: str,
    task: str,
    n_orders: int,
    seed: int,
    available_pairs: int,
    full_data_decision: str,
    extraction: PairExtraction,
    runs: Sequence[RandomRunRecord],
) -> RandomReplayResult:
    """Summarize stopping points, savings, and agreement across shuffles.

    Args:
        policy: Candidate policy name.
        task: Task name.
        n_orders: Number of shuffled runs evaluated.
        seed: RNG seed used to generate the shuffles.
        available_pairs: Total complete pairs available for this comparison.
        full_data_decision: Full-data reference decision string.
        extraction: ``PairExtraction`` diagnostics (unpaired/duplicate counts).
        runs: Individual ``RandomRunRecord`` results across all shuffles.

    Returns:
        ``RandomReplayResult`` aggregating min/median/max/mean stopping points,
        agreement rates, trials saved, and per-decision counts.
    """
    stopping_points = tuple(
        run.stopping_point for run in runs if run.stopping_point is not None
    )
    settled_runs = [run for run in runs if run.decision in CONCLUSIVE_DECISIONS]
    n_settled = len(settled_runs)
    n_undecided = n_orders - n_settled
    n_matches_full = sum(1 for run in runs if run.matches_full_data)
    n_matches_settled = sum(1 for run in settled_runs if run.matches_full_data)
    saved_values = [run.trials_saved for run in runs]

    return RandomReplayResult(
        policy=policy,
        task=task,
        n_orders=n_orders,
        seed=seed,
        available_pairs=available_pairs,
        full_data_decision=full_data_decision,
        n_settled=n_settled,
        n_undecided=n_undecided,
        n_matches_full_data=n_matches_full,
        agreement_rate=n_matches_full / n_orders,
        settled_agreement_rate=(
            n_matches_settled / n_settled if n_settled > 0 else None
        ),
        stopping_points=stopping_points,
        min_stopping_point=min(stopping_points) if stopping_points else None,
        median_stopping_point=(
            float(median(stopping_points)) if stopping_points else None
        ),
        max_stopping_point=max(stopping_points) if stopping_points else None,
        mean_stopping_point=(
            float(fmean(stopping_points)) if stopping_points else None
        ),
        median_trials_saved=float(median(saved_values)),
        mean_trials_saved=float(fmean(saved_values)),
        decision_counts=dict(Counter(run.decision for run in runs)),
        unpaired_count=extraction.unpaired_count,
        duplicate_count=extraction.duplicate_count,
        runs=tuple(runs),
    )


def replay_comparison(
    config: StudyConfig,
    trials: Iterable[Trial],
    *,
    policy: str,
    task: str,
    evaluate: SequenceEvaluator,
    order: Literal["original", "random"] = "original",
    n_orders: int = 100,
    seed: int = 0,
    full_data_decision: str | None = None,
) -> SingleReplayResult | RandomReplayResult:
    """Replay one ``(policy, task)`` comparison in original or random orders.

    Args:
        config: Verified study settings.
        trials: Recorded ``Trial`` records for the study.
        policy: Candidate policy name in ``config.policies``.
        task: Task name in ``config.tasks``.
        evaluate: Sequential evaluator callable (``STA-8``).
        order: Pair ordering mode, either ``"original"`` or ``"random"``.
        n_orders: Number of random shuffles when ``order == "random"``.
        seed: Non-negative RNG seed when ``order == "random"``.
        full_data_decision: Optional reference decision override for testing.

    Returns:
        ``SingleReplayResult`` when ``order == "original"`` or
        ``RandomReplayResult`` when ``order == "random"``.

    Raises:
        ValueError: If ``config.correction`` is unsupported or replay options
            are invalid.
    """
    _validate_supported_correction(config.correction)
    _validate_replay_options(order, n_orders, seed)

    extraction = extract_paired_trials(
        trials,
        baseline=config.baseline,
        policy=policy,
        task=task,
        metric=config.metric,
        sort_by_timestamp=True,
    )
    pairs = extraction.pairs
    available_pairs = len(pairs)

    if available_pairs == 0:
        ref = full_data_decision or DECISION_NO_DATA
        if order == "original":
            return _empty_single_result(policy, task, extraction, ref)
        return _empty_random_result(policy, task, extraction, n_orders, seed, ref)

    if order == "original":
        traj, decision, stopping_point = _run_sequence(pairs, config, evaluate)
        if full_data_decision is None and available_pairs <= config.max_trials:
            ref_decision = decision
        else:
            ref_decision = _resolve_full_data_decision(
                pairs, config, evaluate, full_data_decision
            )
        return SingleReplayResult(
            policy=policy,
            task=task,
            decision=decision,
            stopping_point=stopping_point,
            pairs_used=traj.pairs_used,
            available_pairs=available_pairs,
            trials_saved=compute_trials_saved(
                decision, stopping_point, available_pairs
            ),
            matches_full_data=(decision == ref_decision),
            full_data_decision=ref_decision,
            unpaired_count=extraction.unpaired_count,
            duplicate_count=extraction.duplicate_count,
            trajectory=traj,
        )

    ref_decision = _resolve_full_data_decision(
        pairs, config, evaluate, full_data_decision
    )
    runs: list[RandomRunRecord] = []
    for shuffled_pairs in generate_pair_shuffles(pairs, n_orders, seed):
        traj, decision, stopping_point = _run_sequence(shuffled_pairs, config, evaluate)
        runs.append(
            RandomRunRecord(
                decision=decision,
                stopping_point=stopping_point,
                pairs_used=traj.pairs_used,
                trials_saved=compute_trials_saved(
                    decision, stopping_point, available_pairs
                ),
                matches_full_data=(decision == ref_decision),
            )
        )

    return _aggregate_random_runs(
        policy=policy,
        task=task,
        n_orders=n_orders,
        seed=seed,
        available_pairs=available_pairs,
        full_data_decision=ref_decision,
        extraction=extraction,
        runs=runs,
    )


def replay_study(
    config: StudyConfig,
    trials: Sequence[Trial],
    *,
    evaluate: SequenceEvaluator,
    order: Literal["original", "random"] = "original",
    n_orders: int = 100,
    seed: int = 0,
) -> StudyReplaySummary:
    """Replay every comparison in ``config`` in ``original`` or ``random`` order.

    Args:
        config: Verified study settings defining ``comparisons``.
        trials: Recorded ``Trial`` sequence in file order.
        evaluate: Sequential evaluator callable (``STA-8``).
        order: Pair ordering mode, either ``"original"`` or ``"random"``.
        n_orders: Number of random shuffles per comparison when
            ``order == "random"``.
        seed: Non-negative master seed (split deterministically per comparison via
            ``numpy.random.SeedSequence`` when ``order == "random"``).

    Returns:
        ``StudyReplaySummary`` containing one result per comparison in
        ``config.comparisons`` order.

    Raises:
        ValueError: If ``config.correction`` is unsupported or replay options
            are invalid.
    """
    _validate_supported_correction(config.correction)
    _validate_replay_options(order, n_orders, seed)

    results: list[SingleReplayResult | RandomReplayResult] = []
    if order == "original":
        for policy, task in config.comparisons:
            results.append(
                replay_comparison(
                    config,
                    trials,
                    policy=policy,
                    task=task,
                    evaluate=evaluate,
                    order="original",
                )
            )
        return StudyReplaySummary(
            study=config,
            order="original",
            n_orders=1,
            seed=None,
            comparisons=tuple(results),
        )

    seed_seq = np.random.SeedSequence(seed)
    children = seed_seq.spawn(len(config.comparisons))
    for (policy, task), child_seq in zip(config.comparisons, children, strict=True):
        comp_seed = int(child_seq.generate_state(1, dtype=np.uint32)[0])
        results.append(
            replay_comparison(
                config,
                trials,
                policy=policy,
                task=task,
                evaluate=evaluate,
                order="random",
                n_orders=n_orders,
                seed=comp_seed,
            )
        )

    return StudyReplaySummary(
        study=config,
        order="random",
        n_orders=n_orders,
        seed=seed,
        comparisons=tuple(results),
    )


def load_sample_study() -> tuple[StudyConfig, list[Trial]]:
    """Load the bundled offline LIBERO sample dataset (REP-6).

    Returns:
        Tuple ``(config, trials)`` parsed from the packaged
        ``evallog.sample_data`` ``study.yaml`` and ``trials.csv`` resources
        without requiring network access or repository checkout paths.
    """
    sample_root = resources.files(_SAMPLE_PACKAGE).joinpath(_SAMPLE_SUBDIR)
    with resources.as_file(sample_root) as sample_path:
        config = load_study_config(sample_path / "study.yaml")
        trials = load_trials_from_csv(sample_path / "trials.csv")
    return config, trials
