"""Replay recorded trial histories through sequential decision rules.

Implements the replay responsibilities (REP-1 to REP-4, REP-6) without
embedding statistical estimation logic: callers pass an evaluator matching
the Statistics engine's STA-8 contract.
"""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from importlib import resources
from pathlib import Path
from statistics import fmean, median
from typing import Literal, Protocol

import numpy as np
import yaml

from evallog.schema import Trial, parse_trial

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

METRICS: tuple[str, ...] = ("success", "progress")
CORRECTIONS: tuple[str, ...] = ("fwer", "fdr")
ORDERS: tuple[str, ...] = ("original", "random")

_SAMPLE_PACKAGE = "evallog"
_SAMPLE_SUBDIR = "sample_data"


def _is_plain_int(value: object) -> bool:
    """Return True for integers, excluding bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_non_empty_unique(items: Sequence[str], label: str) -> tuple[str, ...]:
    """Validate a non-empty sequence of distinct non-blank names."""
    cleaned = tuple(item.strip() for item in items)
    if not cleaned or any(not item for item in cleaned):
        raise ValueError(f"{label} must contain one or more non-empty names.")
    if len(set(cleaned)) != len(cleaned):
        raise ValueError(f"{label} must not contain repeated names.")
    return cleaned


def _validate_supported_correction(correction: str) -> None:
    """Ensure the study's multiple-comparison correction is supported."""
    if correction == "fdr":
        raise ValueError(
            "Correction method 'fdr' is not supported yet; use 'fwer'."
        )
    if correction != "fwer":
        raise ValueError(f"Unsupported correction method: {correction!r}.")


def _validate_replay_options(order: str, n_orders: int, seed: int | None) -> None:
    """Validate replay ordering mode, shuffle count, and RNG seed."""
    if order not in ORDERS:
        raise ValueError(
            f"order must be 'original' or 'random', not {order!r}."
        )
    if order == "random":
        if not _is_plain_int(n_orders) or n_orders < 1:
            raise ValueError(
                f"n_orders must be an integer >= 1, not {n_orders!r}."
            )
        if not _is_plain_int(seed) or seed < 0:
            raise ValueError(
                f"seed must be a non-negative integer, not {seed!r}."
            )


@dataclass(frozen=True)
class StudyConfig:
    """Fixed settings for an evaluation study (from ``study.yaml``)."""

    study_id: str
    baseline: str
    policies: tuple[str, ...]
    tasks: tuple[str, ...]
    metric: Literal["success", "progress"] = "success"
    alpha: float = 0.05
    delta: float = 0.10
    max_trials: int = 100
    correction: Literal["fwer", "fdr"] = "fwer"

    def __post_init__(self) -> None:
        study_id = self.study_id.strip()
        baseline = self.baseline.strip()
        if not study_id:
            raise ValueError("study_id must not be empty.")
        if not baseline:
            raise ValueError("baseline must not be empty.")

        policies = _validate_non_empty_unique(self.policies, "policies")
        tasks = _validate_non_empty_unique(self.tasks, "tasks")
        if baseline in policies:
            raise ValueError("baseline must not appear in policies.")
        if self.metric not in METRICS:
            raise ValueError(
                f"metric must be 'success' or 'progress', not {self.metric!r}."
            )
        if not (0 < self.alpha <= 0.20):
            raise ValueError(
                f"alpha must be > 0 and <= 0.20, not {self.alpha!r}."
            )
        if not (0 < self.delta < 1):
            raise ValueError(f"delta must be > 0 and < 1, not {self.delta!r}.")
        if not _is_plain_int(self.max_trials) or self.max_trials < 1:
            raise ValueError(
                f"max_trials must be an integer >= 1, not {self.max_trials!r}."
            )
        if self.correction not in CORRECTIONS:
            raise ValueError(
                f"correction must be 'fwer' or 'fdr', not {self.correction!r}."
            )

        object.__setattr__(self, "study_id", study_id)
        object.__setattr__(self, "baseline", baseline)
        object.__setattr__(self, "policies", policies)
        object.__setattr__(self, "tasks", tasks)

    @property
    def comparisons(self) -> tuple[tuple[str, str], ...]:
        """Return all ``(policy, task)`` pairs compared against baseline."""
        return tuple(
            (policy, task) for policy in self.policies for task in self.tasks
        )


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
        """Evaluate ``pairs`` sequentially and return intervals and decision."""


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
    """Return trials sorted stably by ``timestamp``, preserving file order on ties."""
    return sorted(trials, key=lambda trial: trial.timestamp)


def _trial_outcome(trial: Trial, metric: str) -> float:
    """Extract the numeric study metric outcome from a trial."""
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

    When ``sort_by_timestamp`` is True, trials are first stably sorted by
    ``timestamp`` so equal timestamps keep their file order. Duplicate trials for
    the same ``(policy, pair_id)`` are ignored after the first and counted.
    Pairs are emitted in the order their second partner arrives.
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
    """Generate ``n_orders`` deterministic shuffles of complete pairs."""
    _validate_replay_options("random", n_orders, seed)
    if not pairs:
        return [() for _ in range(n_orders)]

    rng = np.random.default_rng(seed)
    n_pairs = len(pairs)
    return [
        tuple(pairs[idx] for idx in rng.permutation(n_pairs))
        for _ in range(n_orders)
    ]


def compute_trials_saved(
    decision: str,
    stopping_point: int | None,
    available_pairs: int,
) -> int:
    """Compute hypothetical trials saved relative to ``available_pairs``."""
    if decision not in CONCLUSIVE_DECISIONS or stopping_point is None:
        return 0
    return max(0, available_pairs - stopping_point)


def _normalize_stopping_point(trajectory: ComparisonTrajectory) -> int | None:
    """Return stopping point only when a conclusive decision was reached."""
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
    """Evaluate one ordered pair slice up to ``config.max_trials``."""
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
    """Build a ``no data`` single-order replay result."""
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
    """Build a ``no data`` random-order replay summary."""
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
    """Return full-data reference decision across all available pairs."""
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
    """Summarize stopping points, savings, and agreement across shuffles."""
    stopping_points = tuple(
        run.stopping_point for run in runs if run.stopping_point is not None
    )
    settled_runs = [run for run in runs if run.decision in CONCLUSIVE_DECISIONS]
    n_settled = len(settled_runs)
    n_undecided = n_orders - n_settled
    n_matches_full = sum(1 for run in runs if run.matches_full_data)
    n_matches_settled = sum(
        1 for run in settled_runs if run.matches_full_data
    )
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
    """Replay one ``(policy, task)`` comparison in original or random orders."""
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
        traj, decision, stopping_point = _run_sequence(
            shuffled_pairs, config, evaluate
        )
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
    """Replay every comparison in ``config`` in ``original`` or ``random`` order."""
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
    for (policy, task), child_seq in zip(config.comparisons, children):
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


def _as_name_list(value: object, field: str) -> tuple[str, ...]:
    """Extract a YAML list of policy or task names without iterating strings."""
    if value is None:
        return ()
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise TypeError(f"{field} in study.yaml must be a list of names.")
    return tuple(str(item) for item in value)


def _as_float(value: object, field: str) -> float:
    """Convert a YAML numeric value to float, raising ValueError on bad input."""
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} must be a number, not {value!r}.")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a number, not {value!r}.") from exc


def load_study_config(path: str | Path) -> StudyConfig:
    """Load and validate ``study.yaml`` into a ``StudyConfig``."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"study.yaml must contain a mapping: {path}")

    return StudyConfig(
        study_id=str(raw.get("study_id") or ""),
        baseline=str(raw.get("baseline") or ""),
        policies=_as_name_list(raw.get("policies"), "policies"),
        tasks=_as_name_list(raw.get("tasks"), "tasks"),
        metric=raw.get("metric", "success"),
        alpha=_as_float(raw.get("alpha", 0.05), "alpha"),
        delta=_as_float(raw.get("delta", 0.10), "delta"),
        max_trials=raw.get("max_trials", 100),
        correction=raw.get("correction", "fwer"),
    )


def load_trials_from_csv(path: str | Path) -> list[Trial]:
    """Load complete rows from ``trials.csv`` using ``schema.parse_trial``."""
    trials: list[Trial] = []
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"The trial file is empty: {path}")
        for row_num, row in enumerate(reader, start=2):
            trial, problems = parse_trial(row)
            errors = [p.message for p in problems if p.severity == "error"]
            if errors or trial is None:
                joined = "; ".join(errors)
                raise ValueError(f"Row {row_num} in {path} is invalid: {joined}")
            trials.append(trial)
    return trials


def load_sample_study() -> tuple[StudyConfig, list[Trial]]:
    """Load the bundled offline LIBERO sample dataset (REP-6)."""
    sample_root = resources.files(_SAMPLE_PACKAGE).joinpath(_SAMPLE_SUBDIR)
    with resources.as_file(sample_root) as sample_path:
        config = load_study_config(sample_path / "study.yaml")
        trials = load_trials_from_csv(sample_path / "trials.csv")
    return config, trials
