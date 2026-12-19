"""Tests for evallog.replay (REP-1..REP-6, STA-2, STA-3)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from evallog.replay import (
    CONCLUSIVE_DECISIONS,
    DECISION_BASELINE_BETTER,
    DECISION_INCONCLUSIVE,
    DECISION_KEEP_GOING,
    DECISION_NEW_BETTER,
    DECISION_NO_DATA,
    DECISION_NO_DIFF,
    UNDECIDED_DECISIONS,
    ComparisonTrajectory,
    PairedTrial,
    RandomReplayResult,
    SingleReplayResult,
    StepRecord,
    compute_trials_saved,
    extract_paired_trials,
    generate_pair_shuffles,
    load_sample_study,
    order_trials_chronologically,
    replay_comparison,
    replay_study,
)
from evallog.schema import Trial
from evallog.stats import evaluate_sequence
from evallog.status import compute_status
from evallog.store import load_trials_from_csv
from evallog.study import StudyConfig

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _trial(
    trial_id: str,
    policy: str,
    *,
    task: str = "task_a",
    pair_id: str | None = "p1",
    success: int = 1,
    progress: float | None = None,
    minute: int = 0,
    tz: timezone = UTC,
    source: str = "sim",
) -> Trial:
    """Build a synthetic Trial with deterministic UTC-comparable timestamp."""
    base_time = datetime(2026, 12, 1, 0, 0, tzinfo=UTC).astimezone(tz)
    return Trial(
        trial_id=trial_id,
        study_id="test-study",
        source=source,
        timestamp=base_time + timedelta(minutes=minute),
        policy=policy,
        task=task,
        success=success,
        progress=progress,
        pair_id=pair_id,
    )


def _pair(pair_id: str, diff: float, *, task: str = "task_a") -> PairedTrial:
    """Build a synthetic PairedTrial with a specified difference."""
    ts = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    return PairedTrial(
        pair_id=pair_id,
        task=task,
        baseline_outcome=0.0,
        policy_outcome=diff,
        difference=diff,
        completed_at=ts,
        baseline_trial_id=f"b-{pair_id}",
        policy_trial_id=f"p-{pair_id}",
    )


def _study_config(
    *,
    policies: tuple[str, ...] = ("cand",),
    tasks: tuple[str, ...] = ("task_a",),
    metric: str = "success",
    max_trials: int = 100,
    correction: str = "fwer",
) -> StudyConfig:
    """Build a small StudyConfig for replay unit tests."""
    return StudyConfig(
        study_id="replay-test",
        baseline="base",
        policies=policies,
        tasks=tasks,
        metric=metric,  # type: ignore[arg-type]
        alpha=0.05,
        delta=0.10,
        max_trials=max_trials,
        correction=correction,  # type: ignore[arg-type]
    )


def _make_traj(
    n_pairs: int,
    *,
    decision: str,
    stopping_point: int | None,
    bounds: tuple[float, float] = (0.1, 0.5),
) -> ComparisonTrajectory:
    """Build a ComparisonTrajectory with ``n_pairs`` steps."""
    steps = []
    for idx in range(1, n_pairs + 1):
        step_decision = decision if idx == n_pairs else DECISION_KEEP_GOING
        steps.append(StepRecord(idx, bounds[0], bounds[1], step_decision))
    return ComparisonTrajectory(
        steps=tuple(steps),
        stopping_point=stopping_point,
        decision=decision,
        pairs_used=n_pairs,
    )


# ============================================================================
# Group 1: Trial ordering and pairing (REP-1, STA-2, STA-3)
# ============================================================================


def test_order_trials_chronologically_empty_and_mixed_timezones():
    """Empty input stays empty; distinct timestamps sort across timezones."""
    assert order_trials_chronologically([]) == []

    pst = timezone(timedelta(hours=-8))
    late = _trial("t_late", "base", minute=20, tz=UTC, source="roboarena")
    early = _trial("t_early", "base", minute=5, tz=pst, source="roboarena")
    mid = _trial("t_mid", "base", minute=10, tz=UTC, source="roboarena")

    ordered = order_trials_chronologically([late, early, mid])
    assert [t.trial_id for t in ordered] == ["t_early", "t_mid", "t_late"]


def test_order_trials_chronologically_preserves_file_order_on_ties():
    """Batch-timestamped rows sharing one timestamp preserve file order (REP-1)."""
    trials = [
        _trial(f"t{i}", "base" if i % 2 == 0 else "cand", minute=0) for i in range(6)
    ]
    ordered = order_trials_chronologically(trials)
    assert [t.trial_id for t in ordered] == [f"t{i}" for i in range(6)]


def test_extract_paired_trials_completion_order_and_policy_first():
    """Pairs emit when their second partner arrives, regardless of role order."""
    trials = [
        _trial("b1", "base", pair_id="p1", success=0, minute=1),
        _trial("p2", "cand", pair_id="p2", success=1, minute=2),
        _trial("b2", "base", pair_id="p2", success=0, minute=3),
        _trial("p1", "cand", pair_id="p1", success=0, minute=10),
    ]
    res = extract_paired_trials(trials, baseline="base", policy="cand", task="task_a")

    assert res.unpaired_count == 0
    assert res.duplicate_count == 0
    assert [pair.pair_id for pair in res.pairs] == ["p2", "p1"]

    p2, p1 = res.pairs
    assert (p2.baseline_trial_id, p2.policy_trial_id) == ("b2", "p2")
    assert p2.difference == 1.0
    assert p2.completed_at == trials[2].timestamp
    assert (p1.baseline_trial_id, p1.policy_trial_id) == ("b1", "p1")
    assert p1.difference == 0.0
    assert p1.completed_at == trials[3].timestamp


def test_extract_paired_trials_sort_by_timestamp_toggle():
    """Timestamp sorting can be disabled to pair in raw file order."""
    # File order puts p_second before p_first, while timestamps reverse them.
    trials = [
        _trial("b_later", "base", pair_id="p_later", success=0, minute=20),
        _trial("c_later", "cand", pair_id="p_later", success=1, minute=21),
        _trial("b_earlier", "base", pair_id="p_earlier", success=1, minute=1),
        _trial("c_earlier", "cand", pair_id="p_earlier", success=0, minute=2),
    ]
    by_ts = extract_paired_trials(
        trials, baseline="base", policy="cand", task="task_a", sort_by_timestamp=True
    )
    by_file = extract_paired_trials(
        trials, baseline="base", policy="cand", task="task_a", sort_by_timestamp=False
    )
    assert [p.pair_id for p in by_ts.pairs] == ["p_earlier", "p_later"]
    assert [p.pair_id for p in by_file.pairs] == ["p_later", "p_earlier"]


def test_extract_paired_trials_duplicates_unpaired_and_isolation():
    """First trial wins on duplicates; unpaired & foreign rows count accurately."""
    trials = [
        # Pair p1: duplicate baseline (second has later timestamp & diff outcome),
        # and duplicate policy (first appears later in file but earlier timestamp).
        _trial("b1_dup", "base", pair_id="p1", success=1, minute=5),
        _trial("b1_first", "base", pair_id="p1", success=0, minute=1),
        _trial("c1_first", "cand", pair_id="p1", success=1, minute=2),
        _trial("c1_dup", "cand", pair_id="p1", success=0, minute=9),
        # Missing pair_id trials (both baseline and candidate)
        _trial("b_nopair", "base", pair_id=None, success=1, minute=3),
        _trial("c_nopair", "cand", pair_id=None, success=0, minute=4),
        # One-sided pair_ids (plus a duplicate on an unpaired baseline id)
        _trial("b_orphan", "base", pair_id="only_base", success=0, minute=6),
        _trial("b_orphan_dup", "base", pair_id="only_base", success=1, minute=7),
        _trial("c_orphan", "cand", pair_id="only_cand", success=1, minute=8),
        # Unrelated task and unrelated policy must be ignored completely
        _trial("other_task", "base", task="task_b", pair_id="x1", minute=0),
        _trial("other_pol", "other", task="task_a", pair_id="only_base", minute=6),
    ]
    res = extract_paired_trials(trials, baseline="base", policy="cand", task="task_a")

    assert len(res.pairs) == 1
    pair = res.pairs[0]
    assert pair.pair_id == "p1"
    assert (pair.baseline_trial_id, pair.policy_trial_id) == ("b1_first", "c1_first")
    assert (pair.baseline_outcome, pair.policy_outcome) == (0.0, 1.0)
    assert pair.difference == 1.0
    # 2 missing pair_id + 2 one-sided pair_ids ('only_base', 'only_cand')
    assert res.unpaired_count == 4
    # b1_dup, c1_dup, b_orphan_dup
    assert res.duplicate_count == 3


def test_extract_paired_trials_progress_metric_and_errors():
    """Progress metric reads progress values and rejects missing progress/metric."""
    trials = [
        _trial("b1", "base", pair_id="p1", success=1, progress=0.25, minute=1),
        _trial("c1", "cand", pair_id="p1", success=0, progress=0.85, minute=2),
    ]
    res = extract_paired_trials(
        trials, baseline="base", policy="cand", task="task_a", metric="progress"
    )
    assert len(res.pairs) == 1
    assert res.pairs[0].difference == pytest.approx(0.60)

    missing_policy_progress = [
        _trial("b1", "base", pair_id="p1", success=1, progress=0.25, minute=1),
        _trial("c1", "cand", pair_id="p1", success=0, progress=None, minute=2),
    ]
    missing_base_progress = [
        _trial("b1", "base", pair_id="p1", success=1, progress=None, minute=1),
        _trial("c1", "cand", pair_id="p1", success=0, progress=0.85, minute=2),
    ]
    for bad_trials in (missing_policy_progress, missing_base_progress):
        with pytest.raises(ValueError, match="missing required metric 'progress'"):
            extract_paired_trials(
                bad_trials,
                baseline="base",
                policy="cand",
                task="task_a",
                metric="progress",
            )

    with pytest.raises(ValueError, match="metric must be 'success' or 'progress'"):
        extract_paired_trials(
            trials, baseline="base", policy="cand", task="task_a", metric="reward"
        )


# ============================================================================
# Group 2: Seeded shuffles and trials saved (REP-1, REP-3)
# ============================================================================


def test_generate_pair_shuffles_reproducible_and_empty():
    """Seeded shuffles are deterministic for n=100, seed=42 and handle empty input."""
    assert generate_pair_shuffles([], n_orders=3, seed=42) == [(), (), ()]

    pairs = [_pair(f"p{i}", 1.0 if i % 2 == 0 else -1.0) for i in range(12)]
    shuffles_a = generate_pair_shuffles(pairs, n_orders=100, seed=42)
    shuffles_b = generate_pair_shuffles(pairs, n_orders=100, seed=42)
    shuffles_c = generate_pair_shuffles(pairs, n_orders=100, seed=7)

    assert len(shuffles_a) == 100
    assert shuffles_a == shuffles_b
    assert shuffles_a != shuffles_c
    expected_ids = {p.pair_id for p in pairs}
    for shuffled in shuffles_a:
        assert len(shuffled) == len(pairs)
        assert {p.pair_id for p in shuffled} == expected_ids


@pytest.mark.parametrize(
    ("n_orders", "seed"),
    [
        (0, 0),
        (-1, 0),
        (True, 0),
        (1.5, 0),
        (5, -1),
        (5, False),
        (5, 1.5),
        (5, None),
    ],
)
def test_generate_pair_shuffles_rejects_invalid_options(n_orders, seed):
    """Non-positive n_orders, negative seed, bools, and floats are rejected."""
    with pytest.raises(ValueError):
        generate_pair_shuffles([], n_orders=n_orders, seed=seed)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("decision", "stopping_point", "available", "expected"),
    [
        (DECISION_NEW_BETTER, 18, 50, 32),
        (DECISION_BASELINE_BETTER, 25, 50, 25),
        (DECISION_NO_DIFF, 40, 50, 10),
        (DECISION_NEW_BETTER, 60, 50, 0),
        (DECISION_NEW_BETTER, None, 50, 0),
        (DECISION_KEEP_GOING, None, 50, 0),
        (DECISION_INCONCLUSIVE, 50, 50, 0),
        (DECISION_NO_DATA, None, 0, 0),
        (DECISION_INCONCLUSIVE, 20, 50, 0),
    ],
)
def test_compute_trials_saved_all_decisions(
    decision, stopping_point, available, expected
):
    """Only conclusive decisions with a stopping point save trials."""
    assert compute_trials_saved(decision, stopping_point, available) == expected


# ============================================================================
# Group 3: Single-comparison replay (REP-2, REP-3, REP-4)
# ============================================================================


def _trials_from_diffs(diffs: list[float], *, policy: str = "cand") -> list[Trial]:
    """Create paired Trial objects for each difference value."""
    trials: list[Trial] = []
    for idx, diff in enumerate(diffs):
        trials.append(
            _trial(
                f"b{idx}",
                "base",
                pair_id=f"p{idx}",
                success=0,
                progress=0.0,
                minute=2 * idx,
            )
        )
        trials.append(
            _trial(
                f"c{idx}",
                policy,
                pair_id=f"p{idx}",
                success=1 if diff > 0 else 0,
                progress=diff,
                minute=2 * idx + 1,
            )
        )
    return trials


def test_replay_comparison_rep3_early_stop_vs_undecided():
    """REP-3: 50-pair stop at 18 saves 32 and matches; undecided saves 0."""
    cfg = _study_config(max_trials=50)
    trials = _trials_from_diffs([1.0] * 50)

    def stop_at_18(pairs, **_kwargs):
        used = min(18, len(pairs))
        return _make_traj(used, decision=DECISION_NEW_BETTER, stopping_point=used)

    settled = replay_comparison(
        cfg, trials, policy="cand", task="task_a", evaluate=stop_at_18
    )
    assert isinstance(settled, SingleReplayResult)
    assert settled.decision == DECISION_NEW_BETTER
    assert settled.stopping_point == 18
    assert settled.pairs_used == 18
    assert settled.available_pairs == 50
    assert settled.trials_saved == 32
    assert settled.matches_full_data is True
    assert settled.full_data_decision == DECISION_NEW_BETTER

    def keep_going(pairs, **_kwargs):
        return _make_traj(len(pairs), decision=DECISION_KEEP_GOING, stopping_point=None)

    undecided = replay_comparison(
        cfg, trials, policy="cand", task="task_a", evaluate=keep_going
    )
    assert isinstance(undecided, SingleReplayResult)
    assert undecided.decision == DECISION_KEEP_GOING
    assert undecided.stopping_point is None
    assert undecided.trials_saved == 0
    assert undecided.matches_full_data is True


def test_replay_comparison_inconclusive_normalizes_stopping_point():
    """Inconclusive trajectories keep stopping_point=None and trials_saved=0."""
    cfg = _study_config(max_trials=10)
    trials = _trials_from_diffs([1.0] * 10)

    def inconclusive_eval(pairs, **_kwargs):
        return _make_traj(
            len(pairs), decision=DECISION_INCONCLUSIVE, stopping_point=len(pairs)
        )

    res = replay_comparison(
        cfg, trials, policy="cand", task="task_a", evaluate=inconclusive_eval
    )
    assert isinstance(res, SingleReplayResult)
    assert res.decision == DECISION_INCONCLUSIVE
    assert res.stopping_point is None
    assert res.pairs_used == 10
    assert res.trials_saved == 0
    assert res.trajectory.stopping_point == 10


def test_replay_comparison_exceeds_max_trials_and_explicit_full_decision():
    """When pairs > max_trials, full-data check uses all pairs without truncation."""
    cfg = _study_config(max_trials=5)
    trials = _trials_from_diffs([1.0] * 12)
    calls: list[tuple[int, int]] = []

    def eval_fn(pairs, *, max_trials, **_kwargs):
        calls.append((len(pairs), max_trials))
        if len(pairs) <= 5:
            return _make_traj(
                len(pairs), decision=DECISION_INCONCLUSIVE, stopping_point=len(pairs)
            )
        return _make_traj(8, decision=DECISION_NEW_BETTER, stopping_point=8)

    res = replay_comparison(cfg, trials, policy="cand", task="task_a", evaluate=eval_fn)
    assert isinstance(res, SingleReplayResult)
    assert calls == [(5, 5), (12, 12)]
    assert res.decision == DECISION_INCONCLUSIVE
    assert res.full_data_decision == DECISION_NEW_BETTER
    assert res.matches_full_data is False
    assert res.available_pairs == 12
    assert res.trials_saved == 0

    override = replay_comparison(
        cfg,
        trials,
        policy="cand",
        task="task_a",
        evaluate=eval_fn,
        full_data_decision=DECISION_INCONCLUSIVE,
    )
    assert isinstance(override, SingleReplayResult)
    assert override.full_data_decision == DECISION_INCONCLUSIVE
    assert override.matches_full_data is True

    with pytest.raises(ValueError, match="Invalid full_data_decision"):
        replay_comparison(
            cfg,
            trials,
            policy="cand",
            task="task_a",
            evaluate=eval_fn,
            full_data_decision="invalid_decision",
        )


def test_replay_comparison_no_pairs_original_and_random():
    """Zero complete pairs yields no-data summaries and preserves diagnostics."""
    cfg = _study_config(max_trials=20)
    trials = [
        _trial("b1", "base", pair_id="orphan", success=1, minute=1),
        _trial("b1_dup", "base", pair_id="orphan", success=1, minute=2),
    ]

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("evaluator should not run when available_pairs == 0")

    single = replay_comparison(
        cfg, trials, policy="cand", task="task_a", evaluate=fail_if_called
    )
    assert isinstance(single, SingleReplayResult)
    assert single.decision == DECISION_NO_DATA
    assert single.pairs_used == 0
    assert single.available_pairs == 0
    assert single.matches_full_data is None
    assert single.full_data_decision == DECISION_NO_DATA
    assert single.unpaired_count == 1
    assert single.duplicate_count == 1
    assert single.trajectory.steps == ()

    rand = replay_comparison(
        cfg,
        trials,
        policy="cand",
        task="task_a",
        evaluate=fail_if_called,
        order="random",
        n_orders=4,
        seed=9,
    )
    assert isinstance(rand, RandomReplayResult)
    assert rand.n_orders == 4
    assert rand.available_pairs == 0
    assert rand.n_settled == 0
    assert rand.n_undecided == 4
    assert rand.agreement_rate is None
    assert rand.settled_agreement_rate is None
    assert rand.min_stopping_point is None
    assert rand.median_stopping_point is None
    assert rand.max_stopping_point is None
    assert rand.mean_stopping_point is None
    assert rand.median_trials_saved == 0.0
    assert rand.mean_trials_saved == 0.0
    assert rand.decision_counts == {DECISION_NO_DATA: 4}
    assert len(rand.runs) == 4
    assert rand.unpaired_count == 1
    assert rand.duplicate_count == 1


def test_replay_comparison_random_mixed_and_all_undecided():
    """Random aggregation computes rates, stopping stats, and counts accurately."""
    cfg = _study_config(max_trials=10)
    trials = _trials_from_diffs([1.0] * 6)

    # Order-sensitive fake evaluator keyed by the first pair_id in each shuffle.
    def order_sensitive(pairs, **_kwargs):
        first = pairs[0].pair_id
        if first in ("p0", "p1"):
            return _make_traj(2, decision=DECISION_NEW_BETTER, stopping_point=2)
        if first == "p2":
            return _make_traj(4, decision=DECISION_BASELINE_BETTER, stopping_point=4)
        return _make_traj(len(pairs), decision=DECISION_KEEP_GOING, stopping_point=None)

    rand = replay_comparison(
        cfg,
        trials,
        policy="cand",
        task="task_a",
        evaluate=order_sensitive,
        order="random",
        n_orders=12,
        seed=3,
        full_data_decision=DECISION_NEW_BETTER,
    )
    assert isinstance(rand, RandomReplayResult)
    assert rand.n_orders == 12
    assert rand.available_pairs == 6
    assert rand.n_settled + rand.n_undecided == 12
    assert sum(rand.decision_counts.values()) == 12
    assert rand.stopping_points == tuple(
        r.stopping_point for r in rand.runs if r.stopping_point is not None
    )
    assert rand.agreement_rate == pytest.approx(rand.n_matches_full_data / 12)
    if rand.n_settled > 0:
        matched_settled = sum(
            1
            for r in rand.runs
            if r.decision in CONCLUSIVE_DECISIONS and r.matches_full_data
        )
        assert rand.settled_agreement_rate == pytest.approx(
            matched_settled / rand.n_settled
        )
        assert rand.min_stopping_point == min(rand.stopping_points)
        assert rand.max_stopping_point == max(rand.stopping_points)
        assert rand.mean_stopping_point == pytest.approx(
            sum(rand.stopping_points) / len(rand.stopping_points)
        )

    # All-undecided random runs yield settled_agreement_rate=None and no stop stats.
    def always_open(pairs, **_kwargs):
        return _make_traj(len(pairs), decision=DECISION_KEEP_GOING, stopping_point=None)

    open_rand = replay_comparison(
        cfg,
        trials,
        policy="cand",
        task="task_a",
        evaluate=always_open,
        order="random",
        n_orders=5,
        seed=1,
    )
    assert isinstance(open_rand, RandomReplayResult)
    assert open_rand.n_settled == 0
    assert open_rand.n_undecided == 5
    assert open_rand.settled_agreement_rate is None
    assert open_rand.agreement_rate == 1.0
    assert open_rand.stopping_points == ()
    assert open_rand.min_stopping_point is None
    assert open_rand.median_stopping_point is None
    assert open_rand.max_stopping_point is None
    assert open_rand.mean_stopping_point is None


def test_replay_validation_errors():
    """Invalid order, fdr/unknown correction, and unknown evaluator decision fail."""
    fdr_cfg = _study_config(correction="fdr")
    with pytest.raises(ValueError, match="fdr.*not supported"):
        replay_comparison(
            fdr_cfg, [], policy="cand", task="task_a", evaluate=evaluate_sequence
        )
    with pytest.raises(ValueError, match="fdr.*not supported"):
        replay_study(fdr_cfg, [], evaluate=evaluate_sequence)

    bad_corr_cfg = SimpleNamespace(
        baseline="base",
        policies=("cand",),
        tasks=("task_a",),
        comparisons=(("cand", "task_a"),),
        metric="success",
        alpha=0.05,
        delta=0.10,
        max_trials=10,
        correction="bonf",
    )
    with pytest.raises(ValueError, match="Unsupported correction method"):
        replay_comparison(
            bad_corr_cfg,  # type: ignore[arg-type]
            [],
            policy="cand",
            task="task_a",
            evaluate=evaluate_sequence,
        )

    cfg = _study_config()
    with pytest.raises(ValueError, match="order must be 'original' or 'random'"):
        replay_comparison(
            cfg,
            [],
            policy="cand",
            task="task_a",
            evaluate=evaluate_sequence,
            order="shuffle",  # type: ignore[arg-type]
        )

    trials = _trials_from_diffs([1.0, 1.0])

    def bad_decision(pairs, **_kwargs):
        return ComparisonTrajectory(
            steps=(), stopping_point=None, decision="tie", pairs_used=len(pairs)
        )

    with pytest.raises(ValueError, match="Unknown decision from evaluator"):
        replay_comparison(
            cfg, trials, policy="cand", task="task_a", evaluate=bad_decision
        )


# ============================================================================
# Group 4: Study replay, offline sample, and LIBERO-10 (REP-2, REP-4, REP-6)
# ============================================================================


def test_load_sample_study_and_status_parity_rep2_rep6():
    """Bundled sample loads offline and matches compute_status in original order."""
    config, trials = load_sample_study()
    assert config.study_id == "libero-sample"
    assert config.baseline == "pi05_base"
    assert len(config.comparisons) == 6
    assert len(trials) == 450

    summary = replay_study(config, trials, evaluate=evaluate_sequence, order="original")
    assert summary.order == "original"
    assert summary.n_orders == 1
    assert summary.seed is None
    assert len(summary.comparisons) == 6

    live = compute_status(config, trials)
    for replayed, status in zip(summary.comparisons, live, strict=True):
        assert isinstance(replayed, SingleReplayResult)
        assert (replayed.policy, replayed.task) == (status.policy, status.task)
        assert replayed.decision == status.decision
        assert replayed.stopping_point == status.stopping_point
        assert replayed.pairs_used == status.pairs_used
        assert replayed.unpaired_count == status.unpaired_count
        assert replayed.duplicate_count == status.duplicate_count


def test_replay_study_random_reproducibility_and_distinct_child_seeds():
    """Random replay_study reproduces across runs and isolates child comparison seeds."""
    cfg = _study_config(policies=("p1", "p2"), tasks=("t1",), max_trials=10)
    seen_orders: dict[str, list[tuple[str, ...]]] = {"p1": [], "p2": []}
    trials = [
        *_trials_from_diffs([1.0, 0.0, 1.0, 0.0, 1.0], policy="p1"),
        *_trials_from_diffs([1.0, 0.0, 1.0, 0.0, 1.0], policy="p2"),
    ]
    # Re-tag tasks from task_a to t1
    trials = [
        Trial(
            **{
                **t.__dict__,
                "task": "t1",
            }
        )
        for t in trials
    ]

    def recording_eval(pairs, **_kwargs):
        pol = pairs[0].policy_trial_id
        tag = (
            "p1"
            if any(t.policy == "p1" and t.trial_id == pol for t in trials)
            else "p2"
        )
        seen_orders[tag].append(tuple(p.pair_id for p in pairs))
        return _make_traj(len(pairs), decision=DECISION_KEEP_GOING, stopping_point=None)

    run1 = replay_study(
        cfg, trials, evaluate=recording_eval, order="random", n_orders=6, seed=42
    )
    first_pass = {k: list(v) for k, v in seen_orders.items()}
    seen_orders["p1"].clear()
    seen_orders["p2"].clear()

    run2 = replay_study(
        cfg, trials, evaluate=recording_eval, order="random", n_orders=6, seed=42
    )
    assert run1 == run2
    assert first_pass["p1"] == seen_orders["p1"]
    assert first_pass["p2"] == seen_orders["p2"]
    # SeedSequence spawns independent child seeds per comparison (skip full-data call [0]).
    assert first_pass["p1"][1:] != first_pass["p2"][1:]


def test_replay_libero_full_100_shuffles_rep4():
    """REP-4: 100 seeded shuffles on data/libero_full_trials.csv (20 comparisons)."""
    trials = load_trials_from_csv(DATA_DIR / "libero_full_trials.csv")
    assert len(trials) == 1500
    config = StudyConfig(
        study_id="libero-full",
        baseline="pi05_base",
        policies=("pi05_nas50", "pi05_noise015"),
        tasks=tuple(f"libero_10_{i}" for i in range(10)),
    )

    summary = replay_study(
        config, trials, evaluate=evaluate_sequence, order="random", n_orders=100, seed=0
    )
    assert summary.order == "random"
    assert summary.n_orders == 100
    assert summary.seed == 0
    assert len(summary.comparisons) == 20

    by_key = {(item.policy, item.task): item for item in summary.comparisons}
    for item in summary.comparisons:
        assert isinstance(item, RandomReplayResult)
        assert item.available_pairs == 50
        assert item.n_settled + item.n_undecided == 100
        assert 0.0 <= item.agreement_rate <= 1.0
        assert item.median_trials_saved >= 0.0
        if item.n_settled > 0:
            assert item.min_stopping_point is not None
            assert item.median_stopping_point is not None
            assert item.max_stopping_point is not None
            assert (
                item.min_stopping_point
                <= item.median_stopping_point
                <= item.max_stopping_point
            )
            assert len(item.stopping_points) == item.n_settled
        else:
            assert item.min_stopping_point is None
            assert item.stopping_points == ()

    # Settled comparisons from LIBERO-10 (Step 5.1 parity checks)
    noise_task4 = by_key[("pi05_noise015", "libero_10_4")]
    assert isinstance(noise_task4, RandomReplayResult)
    assert noise_task4.full_data_decision == DECISION_BASELINE_BETTER
    assert noise_task4.n_settled == 100
    assert noise_task4.agreement_rate == 1.0

    noise_task8 = by_key[("pi05_noise015", "libero_10_8")]
    assert isinstance(noise_task8, RandomReplayResult)
    assert noise_task8.full_data_decision == DECISION_BASELINE_BETTER
    assert 0 < noise_task8.n_settled < 100
    assert noise_task8.settled_agreement_rate == 1.0
    assert set(UNDECIDED_DECISIONS) & set(noise_task8.decision_counts)
