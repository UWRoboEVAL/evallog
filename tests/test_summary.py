"""Tests for evallog.report.summary (REP-7, REP-8, REP-9, STA-8)."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta, timezone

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
    SingleReplayResult,
    StepRecord,
)
from evallog.report.summary import (
    ComparisonStatus,
    build_method_summary,
    build_report_data,
    format_alpha_percent,
    format_conclusion,
    status_from_replay,
    status_from_trajectory,
    summarize_failure_modes,
)
from evallog.schema import Trial
from evallog.study import StudyConfig


def _study_config(
    *,
    policies: tuple[str, ...] = ("cand",),
    tasks: tuple[str, ...] = ("t1",),
    metric: str = "success",
    alpha: float = 0.05,
    delta: float = 0.10,
    max_trials: int = 100,
    correction: str = "fwer",
) -> StudyConfig:
    """Build a StudyConfig for summary unit tests."""
    return StudyConfig(
        study_id="summary-study",
        baseline="base",
        policies=policies,
        tasks=tasks,
        metric=metric,  # type: ignore[arg-type]
        alpha=alpha,
        delta=delta,
        max_trials=max_trials,
        correction=correction,  # type: ignore[arg-type]
    )


def _trial(
    trial_id: str,
    policy: str,
    *,
    task: str = "t1",
    failure_mode: str | None = None,
) -> Trial:
    """Build a synthetic Trial for failure-mode aggregation tests."""
    return Trial(
        trial_id=trial_id,
        study_id="summary-study",
        source="sim",
        timestamp=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
        policy=policy,
        task=task,
        success=0 if failure_mode else 1,
        failure_mode=failure_mode,
    )


def _make_traj(
    bounds_per_step: list[tuple[float, float]],
    *,
    decision: str,
    stopping_point: int | None,
) -> ComparisonTrajectory:
    """Build a ComparisonTrajectory from explicit per-step bounds."""
    steps = []
    n = len(bounds_per_step)
    for idx, (lo, hi) in enumerate(bounds_per_step, start=1):
        step_dec = decision if idx == n else DECISION_KEEP_GOING
        steps.append(StepRecord(idx, lo, hi, step_dec))
    return ComparisonTrajectory(
        steps=tuple(steps),
        stopping_point=stopping_point,
        decision=decision,
        pairs_used=n,
    )


@pytest.fixture
def alpha_values():
    return [0.01, 0.05, 0.10, 0.25, 0.50, 0.99]


@pytest.fixture
def alpha_value_results():
    return ["1%", "5%", "10%", "25%", "50%", "99%"]


def test_smoke_format_alpha_percent(alpha_values):
    """
    author: 15abhishek
    reviewer: Kevinma0215
    category: smoke test
    """
    alpha = alpha_values[2]
    result = format_alpha_percent(alpha)
    assert result == f"{alpha * 100:g}%"
    assert isinstance(result, str)
    assert result.endswith("%")


def test_one_shot_format_alpha_percent(alpha_values):
    """
    author: 15abhishek
    reviewer: Kevinma0215
    category: one-shot test
    """
    alpha = alpha_values[0]
    result = format_alpha_percent(alpha)
    assert result == "1%"


@pytest.mark.parametrize(
    ("alpha", "err_type", "err_msg"),
    [
        (0, ValueError, "alpha must be finite and satisfy 0 < alpha < 1, not"),
        (1, ValueError, "alpha must be finite and satisfy 0 < alpha < 1, not"),
        (2, ValueError, "alpha must be finite and satisfy 0 < alpha < 1, not"),
        (-1, ValueError, "alpha must be finite and satisfy 0 < alpha < 1, not"),
        (
            0.00000000001,
            ValueError,
            "cannot be formatted accurately without scientific",
        ),
        (
            0.10000000001,
            ValueError,
            "cannot be formatted accurately without scientific",
        ),
        (
            0.99999999999,
            ValueError,
            "cannot be formatted accurately without scientific",
        ),
        (None, TypeError, "alpha must be a real number"),
        ("five", TypeError, "alpha must be a real number"),
        ([1, 2], TypeError, "alpha must be a real number"),
    ],
)
def test_edge_format_alpha_percent(alpha, err_type, err_msg):
    """
    author: 15abhishek
    reviewer: Kevinma0215
    category: edge test
    """
    with pytest.raises(err_type, match=err_msg):
        format_alpha_percent(alpha)


def test_pattern_format_alpha_percent(alpha_values, alpha_value_results):
    """
    author: 15abhishek
    reviewer: Kevinma0215
    category: pattern test
    """
    for alpha, result in zip(alpha_values, alpha_value_results, strict=True):
        assert format_alpha_percent(alpha) == result
        assert isinstance(result, str)
        assert result.endswith("%")


@pytest.mark.parametrize(
    ("alpha", "err_type"),
    [
        (True, TypeError),
        (False, TypeError),
        (math.nan, ValueError),
        (math.inf, ValueError),
        (-math.inf, ValueError),
    ],
)
def test_format_alpha_percent_rejects_bool_and_non_finite(alpha, err_type):
    """Booleans and non-finite floats are rejected explicitly."""
    with pytest.raises(err_type):
        format_alpha_percent(alpha)


# ============================================================================
# Group 1: ComparisonStatus validation & STA-8 conversion
# ============================================================================


def test_comparison_status_validation_and_bounds():
    """ComparisonStatus accepts valid bounds and rejects invalid counts/intervals."""
    equal = ComparisonStatus("cand", "t1", DECISION_NO_DIFF, 10, -0.05, -0.05, 10)
    assert (equal.lower, equal.upper) == (-0.05, -0.05)

    empty = ComparisonStatus("cand", "t1", DECISION_NO_DATA, 0)
    assert empty.lower is None and empty.upper is None

    with pytest.raises(ValueError, match="Unknown comparison decision"):
        ComparisonStatus("cand", "t1", "bad_decision", 0)
    with pytest.raises(ValueError, match="pairs_used"):
        ComparisonStatus("cand", "t1", DECISION_NO_DATA, -1)
    with pytest.raises(ValueError, match="unpaired_count"):
        ComparisonStatus("cand", "t1", DECISION_NO_DATA, 0, unpaired_count=-1)
    with pytest.raises(ValueError, match="duplicate_count"):
        ComparisonStatus("cand", "t1", DECISION_NO_DATA, 0, duplicate_count=-2)
    with pytest.raises(ValueError, match="both be set or both None"):
        ComparisonStatus("cand", "t1", DECISION_KEEP_GOING, 2, lower=0.1, upper=None)
    with pytest.raises(ValueError, match="cannot exceed upper bound"):
        ComparisonStatus("cand", "t1", DECISION_KEEP_GOING, 2, lower=0.4, upper=0.2)


def test_status_from_trajectory_stopping_point_bounds_and_undecided():
    """Interface STA-8: selects stopping_point step bounds and normalizes undecided."""
    # Trajectory has 15 steps while stopping_point=12 -> must pick step 12's interval.
    bounds = [(-0.5 + 0.01 * i, 0.5 + 0.01 * i) for i in range(15)]
    bounds[11] = (0.12, 0.48)
    traj_stopped = _make_traj(bounds, decision=DECISION_NEW_BETTER, stopping_point=12)

    status = status_from_trajectory(
        "cand", "t1", traj_stopped, unpaired_count=2, duplicate_count=1
    )
    assert status.decision == DECISION_NEW_BETTER
    assert status.stopping_point == 12
    assert (status.lower, status.upper) == (0.12, 0.48)
    assert (status.unpaired_count, status.duplicate_count) == (2, 1)
    assert status.trajectory is traj_stopped

    # Out-of-range stopping_point falls back to final step; undecided clears stop.
    traj_inconc = _make_traj(
        [(-0.2, 0.2), (-0.15, 0.25)],
        decision=DECISION_INCONCLUSIVE,
        stopping_point=2,
    )
    inconc_status = status_from_trajectory("cand", "t1", traj_inconc)
    assert inconc_status.stopping_point is None
    assert (inconc_status.lower, inconc_status.upper) == (-0.15, 0.25)

    for dec in UNDECIDED_DECISIONS:
        traj = _make_traj([(-0.1, 0.3)], decision=dec, stopping_point=1)
        assert status_from_trajectory("cand", "t1", traj).stopping_point is None

    for dec in CONCLUSIVE_DECISIONS:
        traj = _make_traj([(0.1, 0.4)], decision=dec, stopping_point=1)
        assert status_from_trajectory("cand", "t1", traj).stopping_point == 1

    empty_traj = ComparisonTrajectory(
        steps=(), stopping_point=None, decision=DECISION_NO_DATA, pairs_used=0
    )
    empty_status = status_from_trajectory("cand", "t1", empty_traj)
    assert empty_status.lower is None and empty_status.upper is None
    assert empty_status.pairs_used == 0


def test_status_from_replay_preserves_counts_and_bounds():
    """status_from_replay converts SingleReplayResult identically."""
    traj = _make_traj(
        [(-0.6, -0.05), (-0.55, -0.02)],
        decision=DECISION_BASELINE_BETTER,
        stopping_point=2,
    )
    replay_res = SingleReplayResult(
        policy="cand",
        task="t1",
        trajectory=traj,
        decision=DECISION_BASELINE_BETTER,
        stopping_point=2,
        pairs_used=2,
        available_pairs=10,
        trials_saved=8,
        full_data_decision=DECISION_BASELINE_BETTER,
        matches_full_data=True,
        unpaired_count=3,
        duplicate_count=4,
    )
    status = status_from_replay(replay_res)
    assert status.policy == "cand"
    assert status.task == "t1"
    assert status.decision == DECISION_BASELINE_BETTER
    assert status.stopping_point == 2
    assert (status.lower, status.upper) == (-0.55, -0.02)
    assert status.unpaired_count == 3
    assert status.duplicate_count == 4


# ============================================================================
# Group 2: format_conclusion & build_method_summary (REP-8)
# ============================================================================


def test_format_conclusion_all_decisions_with_and_without_interval():
    """REP-8: one-sentence conclusion names policies, task, decision, and alpha."""
    cfg = _study_config(alpha=0.05, delta=0.10, max_trials=100, metric="success")

    new_better = format_conclusion(
        cfg,
        ComparisonStatus("cand", "t1", DECISION_NEW_BETTER, 18, 0.1234, 0.4567, 18),
    )
    assert "On t1, cand outperforms base on success" in new_better
    assert "5% study error rate" in new_better
    assert "18 pairs; interval [+0.123, +0.457]" in new_better

    base_better = format_conclusion(
        cfg,
        ComparisonStatus("cand", "t1", DECISION_BASELINE_BETTER, 25, -0.6, -0.1, 25),
    )
    assert "On t1, base outperforms cand on success" in base_better
    assert "5% study error rate" in base_better
    assert "[-0.600, -0.100]" in base_better

    no_diff = format_conclusion(
        cfg,
        ComparisonStatus("cand", "t1", DECISION_NO_DIFF, 40, -0.04, 0.05, 40),
    )
    assert "no meaningful difference within +/-0.1 on success" in no_diff
    assert "5% study error rate" in no_diff
    assert "[-0.040, +0.050]" in no_diff

    inconc = format_conclusion(
        cfg,
        ComparisonStatus("cand", "t1", DECISION_INCONCLUSIVE, 100, None, None, None),
    )
    assert "cand vs. base on success is inconclusive after 100 pairs" in inconc
    assert "max_trials=100" in inconc
    assert "5% study error rate" in inconc
    assert "; interval" not in inconc

    keep_going = format_conclusion(
        cfg,
        ComparisonStatus("cand", "t1", DECISION_KEEP_GOING, 12, -0.2, 0.4, None),
    )
    assert "cand vs. base on success is still undecided after 12 pairs" in keep_going
    assert "5% study error rate; keep collecting trials." in keep_going

    no_data = format_conclusion(
        cfg, ComparisonStatus("cand", "t1", DECISION_NO_DATA, 0)
    )
    assert no_data == "On t1, cand vs. base has no paired trials yet."


def test_build_method_summary_fwer_and_fdr():
    """REP-8: method summary records K, alpha/K, study bounds, and citation."""
    fwer_cfg = _study_config(
        policies=("p1", "p2"),
        tasks=("t1", "t2", "t3"),
        metric="progress",
        alpha=0.05,
        delta=0.15,
        max_trials=80,
        correction="fwer",
    )
    summary = build_method_summary(fwer_cfg)
    assert summary.num_comparisons == 6
    assert summary.per_comparison_alpha == pytest.approx(0.05 / 6)
    assert summary.alpha_percent == "5%"
    assert "Bonferroni family-wise error control (FWER, alpha / K per comparison)" in (
        summary.guarantee_text
    )
    assert "K=6" in summary.guarantee_text
    assert "5%" in summary.guarantee_text
    assert "+/-0.15" in summary.guarantee_text
    assert "80." in summary.guarantee_text
    assert "Waudby-Smith, I., & Ramdas, A. (2024)" in summary.citation_text
    assert "arXiv:2010.09686" in summary.citation_text

    fdr_cfg = _study_config(correction="fdr", alpha=0.10)
    fdr_summary = build_method_summary(fdr_cfg)
    assert fdr_summary.alpha_percent == "10%"
    assert "false discovery rate control (FDR)" in fdr_summary.guarantee_text


# ============================================================================
# Group 3: summarize_failure_modes (REP-9)
# ============================================================================


def test_summarize_failure_modes_counts_sorting_and_filtering():
    """REP-9: aggregates failure_mode per policy, ignores blanks, sorts ties."""
    trials = [
        _trial("t1", "cand", failure_mode="grasp_fail"),
        _trial("t2", "cand", failure_mode="  timeout  "),
        _trial("t3", "cand", failure_mode="timeout"),
        _trial("t4", "cand", failure_mode="collision"),
        _trial("t5", "cand", failure_mode="   "),
        _trial("t6", "cand", failure_mode=None),
        _trial("t7", "base", failure_mode=""),
        _trial("t8", "extra", failure_mode="ignored"),
    ]
    filtered = summarize_failure_modes(
        trials, policies=["base", "cand", "base", "idle"]
    )
    assert filtered.has_failures is True
    assert [p.policy for p in filtered.policies] == ["base", "cand", "idle"]

    base_counts, cand_counts, idle_counts = filtered.policies
    assert (base_counts.total_trials, base_counts.recorded_failures) == (1, 0)
    assert base_counts.counts == ()
    assert (cand_counts.total_trials, cand_counts.recorded_failures) == (6, 4)
    # timeout has count 2; collision and grasp_fail tie at 1 -> alphabetical tie-break.
    assert cand_counts.counts == (("timeout", 2), ("collision", 1), ("grasp_fail", 1))
    assert (idle_counts.total_trials, idle_counts.recorded_failures) == (0, 0)

    # Without explicit policies, policies are discovered and sorted alphabetically.
    unfiltered = summarize_failure_modes(trials)
    assert [p.policy for p in unfiltered.policies] == ["base", "cand", "extra"]
    empty = summarize_failure_modes([])
    assert empty.has_failures is False
    assert empty.policies == ()


def test_summarize_failure_modes_all_blank_has_no_failures():
    """REP-9: study with all blank/None failure_mode entries sets has_failures=False."""
    trials = [
        _trial("t1", "base", failure_mode=None),
        _trial("t2", "cand", failure_mode=""),
        _trial("t3", "cand", failure_mode="   \t  "),
    ]
    summary = summarize_failure_modes(trials, policies=("base", "cand"))
    assert summary.has_failures is False
    assert all(p.recorded_failures == 0 and p.counts == () for p in summary.policies)


# ============================================================================
# Group 4: build_report_data (REP-7, REP-8, REP-9)
# ============================================================================


def test_build_report_data_settled_open_nodata_and_policy_overviews():
    """REP-7: keeps settled, keep going, inconclusive, and omitted no-data visible."""
    cfg = _study_config(policies=("p1", "p2"), tasks=("t1", "t2"), max_trials=50)
    statuses = [
        # Supply intentionally out of config.comparisons order and omit (p2, t2).
        ComparisonStatus("p2", "t1", DECISION_INCONCLUSIVE, 50, -0.05, 0.25, None),
        ComparisonStatus(
            "p1",
            "t1",
            DECISION_NEW_BETTER,
            18,
            0.12,
            0.55,
            18,
            unpaired_count=2,
            duplicate_count=1,
        ),
        ComparisonStatus("p1", "t2", DECISION_KEEP_GOING, 10, -0.1, 0.3, None),
    ]
    trials = [
        _trial("b1", "base", failure_mode=None),
        _trial("a1", "p1", failure_mode="timeout"),
    ]
    pst = timezone(timedelta(hours=-8))
    ts = datetime(2026, 12, 13, 12, 30, tzinfo=pst)

    data = build_report_data(cfg, statuses, trials, generated_at=ts)
    assert data.generated_at == datetime(2026, 12, 13, 20, 30, tzinfo=UTC)
    assert [(r.policy, r.task) for r in data.rows] == list(cfg.comparisons)

    r_p1_t1, r_p1_t2, r_p2_t1, r_p2_t2 = data.rows
    assert (r_p1_t1.decision, r_p1_t1.status_kind, r_p1_t1.stopping_point) == (
        DECISION_NEW_BETTER,
        "settled",
        18,
    )
    assert (r_p1_t1.unpaired_count, r_p1_t1.duplicate_count) == (2, 1)
    assert (r_p1_t2.decision, r_p1_t2.status_kind, r_p1_t2.stopping_point) == (
        DECISION_KEEP_GOING,
        "open",
        None,
    )
    assert (r_p2_t1.decision, r_p2_t1.status_kind) == (DECISION_INCONCLUSIVE, "settled")
    assert (r_p2_t2.decision, r_p2_t2.status_kind, r_p2_t2.pairs_used) == (
        DECISION_NO_DATA,
        "open",
        0,
    )

    ov_p1, ov_p2 = data.policy_overviews
    assert (ov_p1.policy, ov_p1.total_comparisons, ov_p1.new_better_count) == (
        "p1",
        2,
        1,
    )
    assert (ov_p1.keep_going_count, ov_p1.total_pairs_used) == (1, 28)
    assert (ov_p2.policy, ov_p2.inconclusive_count, ov_p2.no_data_count) == ("p2", 1, 1)
    assert ov_p2.total_pairs_used == 50

    assert [p.policy for p in data.failure_summary.policies] == ["base", "p1", "p2"]
    assert data.failure_summary.has_failures is True


def test_build_report_data_rejects_unknown_and_duplicate_comparisons():
    """Unknown or duplicate comparisons in statuses raise ValueError."""
    cfg = _study_config(policies=("cand",), tasks=("t1",))
    with pytest.raises(ValueError, match="not in study comparisons"):
        build_report_data(cfg, [ComparisonStatus("other", "t1", DECISION_NO_DATA, 0)])
    with pytest.raises(ValueError, match="Duplicate comparison status"):
        build_report_data(
            cfg,
            [
                ComparisonStatus("cand", "t1", DECISION_NO_DATA, 0),
                ComparisonStatus("cand", "t1", DECISION_NO_DATA, 0),
            ],
        )
