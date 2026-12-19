"""Tests for evallog.report.plots (REP-10, STA-8 interface)."""

from __future__ import annotations

import base64
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from evallog.replay import (
    DECISION_BASELINE_BETTER,
    DECISION_INCONCLUSIVE,
    DECISION_KEEP_GOING,
    DECISION_NEW_BETTER,
    DECISION_NO_DATA,
    DECISION_NO_DIFF,
    ComparisonTrajectory,
    SingleReplayResult,
    StepRecord,
    load_sample_study,
    replay_study,
)
from evallog.report.plots import (
    _DECISION_STYLES,
    build_evidence_figure,
    render_evidence_plot_html,
    render_evidence_plot_png,
    render_evidence_plot_svg,
    write_evidence_plot,
    write_replay_evidence_plot,
)
from evallog.report.summary import ComparisonStatus
from evallog.stats import evaluate_sequence
from evallog.store import load_trials_from_csv
from evallog.study import StudyConfig

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _study_config(
    *,
    study_id: str = "plot-study",
    policies: tuple[str, ...] = ("cand",),
    tasks: tuple[str, ...] = ("t1",),
    delta: float = 0.10,
) -> StudyConfig:
    """Build a StudyConfig for plot tests."""
    return StudyConfig(
        study_id=study_id,
        baseline="base",
        policies=policies,
        tasks=tasks,
        metric="success",
        alpha=0.05,
        delta=delta,
        max_trials=100,
        correction="fwer",
    )


def _make_traj(
    n_pairs: int,
    *,
    decision: str,
    stopping_point: int | None,
    low_base: float = 0.05,
    high_base: float = 0.45,
) -> ComparisonTrajectory:
    """Build a synthetic ComparisonTrajectory of ``n_pairs`` steps."""
    steps = []
    for idx in range(1, n_pairs + 1):
        step_dec = decision if idx == n_pairs else DECISION_KEEP_GOING
        steps.append(StepRecord(idx, low_base, high_base, step_dec))
    return ComparisonTrajectory(
        steps=tuple(steps),
        stopping_point=stopping_point,
        decision=decision,
        pairs_used=n_pairs,
    )


# ============================================================================
# Group 1: Palette, layout geometry & panel states (REP-10)
# ============================================================================


def test_decision_styles_okabe_ito_and_non_color_cues():
    """REP-10: each decision pairs Okabe-Ito color with distinct style/prefix."""
    colors = {style.color for style in _DECISION_STYLES.values()}
    prefixes = {style.prefix for style in _DECISION_STYLES.values()}
    assert len(prefixes) == 6
    assert len(colors) == 6
    assert {
        _DECISION_STYLES[DECISION_NEW_BETTER].color,
        _DECISION_STYLES[DECISION_BASELINE_BETTER].color,
        _DECISION_STYLES[DECISION_NO_DIFF].color,
        _DECISION_STYLES[DECISION_INCONCLUSIVE].color,
    } == {"#0072B2", "#D55E00", "#009E73", "#E69F00"}
    assert _DECISION_STYLES[DECISION_NEW_BETTER].linestyle != (
        _DECISION_STYLES[DECISION_BASELINE_BETTER].linestyle
    )
    assert _DECISION_STYLES[DECISION_NO_DIFF].linestyle != (
        _DECISION_STYLES[DECISION_INCONCLUSIVE].linestyle
    )


def test_build_evidence_figure_zero_pair_one_pair_and_odd_grid():
    """REP-10: renders 0-pair, 1-pair, and odd-count panels without GUI backend."""
    # Single comparison with 0 pairs: 1x1 layout and empty-panel note.
    cfg_one = _study_config(policies=("cand",), tasks=("t1",))
    fig_empty = build_evidence_figure(cfg_one, [])
    axes_empty = fig_empty.get_axes()
    assert len(axes_empty) == 1
    assert list(axes_empty[0].get_xticks()) == [1]
    texts_empty = [t.get_text() for t in axes_empty[0].texts]
    assert any("No paired trials yet" in txt for txt in texts_empty)
    assert any("[0] no data (n=0)" in txt for txt in texts_empty)

    # Single-pair trajectory (len(steps) == 1) and odd 3-panel grid hiding slot 4.
    cfg_three = _study_config(policies=("p1", "p2", "p3"), tasks=("t1",), delta=0.15)
    one_step_traj = _make_traj(1, decision=DECISION_KEEP_GOING, stopping_point=None)
    statuses = [
        ComparisonStatus(
            "p1",
            "t1",
            DECISION_KEEP_GOING,
            1,
            0.05,
            0.45,
            None,
            trajectory=one_step_traj,
        ),
        ComparisonStatus("p2", "t1", DECISION_INCONCLUSIVE, 10, -0.1, 0.2, None),
        # p3 omitted -> defaults to no data
    ]
    fig_three = build_evidence_figure(cfg_three, statuses, title="Custom Title")
    axes_three = fig_three.get_axes()
    assert len(axes_three) == 4
    assert sum(1 for ax in axes_three if ax.get_visible()) == 3
    assert axes_three[3].get_visible() is False
    assert list(axes_three[0].get_xticks()) == [1]
    assert any(
        "No step trajectory recorded" in t.get_text() for t in axes_three[1].texts
    )
    assert any("No paired trials yet" in t.get_text() for t in axes_three[2].texts)
    assert fig_three._suptitle is not None
    assert fig_three._suptitle.get_text() == "Custom Title"
    assert len(fig_three.legends) == 1


def test_build_evidence_figure_stopping_markers_and_reference_lines():
    """Interface STA-8: marks STOP @ 12, early-left vs late-right stop, and ±delta."""
    cfg = _study_config(policies=("p_early", "p_late"), tasks=("t1",), delta=0.12)
    early_traj = _make_traj(12, decision=DECISION_NEW_BETTER, stopping_point=12)
    # Force an early stopping_point relative to xs max (e.g., 4 out of 20) vs late (19/20)
    mixed_early = ComparisonStatus(
        "p_early",
        "t1",
        DECISION_NEW_BETTER,
        20,
        0.1,
        0.4,
        4,
        trajectory=_make_traj(20, decision=DECISION_NEW_BETTER, stopping_point=4),
    )
    mixed_late = ComparisonStatus(
        "p_late",
        "t1",
        DECISION_BASELINE_BETTER,
        20,
        -0.5,
        -0.1,
        19,
        trajectory=_make_traj(
            20,
            decision=DECISION_BASELINE_BETTER,
            stopping_point=19,
            low_base=-0.5,
            high_base=-0.1,
        ),
    )
    fig = build_evidence_figure(cfg, [mixed_late, mixed_early])
    ax_early, ax_late = fig.get_axes()
    assert ax_early.get_title() == "p_early vs base — t1"
    assert ax_late.get_title() == "p_late vs base — t1"
    assert any("STOP @ 4" in t.get_text() for t in ax_early.texts)
    assert any("STOP @ 19" in t.get_text() for t in ax_late.texts)

    # Exact STA-8 stopping_point=12 check in SVG output
    cfg_single = _study_config(policies=("cand",), tasks=("t1",))
    svg = render_evidence_plot_svg(
        cfg_single,
        [
            ComparisonStatus(
                "cand",
                "t1",
                DECISION_NEW_BETTER,
                12,
                0.05,
                0.45,
                12,
                trajectory=early_traj,
            )
        ],
    )
    assert svg.startswith("<svg")
    assert "STOP @ 12" in svg
    assert "#0072b2" in svg.lower()
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")


def test_normalize_statuses_rejects_unknown_and_duplicate():
    """Plot helpers reject unknown or duplicate comparisons cleanly."""
    cfg = _study_config(policies=("cand",), tasks=("t1",))
    with pytest.raises(ValueError, match="not in study comparisons"):
        build_evidence_figure(
            cfg, [ComparisonStatus("unknown", "t1", DECISION_NO_DATA, 0)]
        )
    with pytest.raises(ValueError, match="Duplicate comparison status"):
        build_evidence_figure(
            cfg,
            [
                ComparisonStatus("cand", "t1", DECISION_NO_DATA, 0),
                ComparisonStatus("cand", "t1", DECISION_NO_DATA, 0),
            ],
        )


# ============================================================================
# Group 2: SVG, PNG, HTML rendering and atomic file writes (REP-10)
# ============================================================================


def test_render_svg_png_html_and_validation():
    """SVG, PNG, and HTML outputs format properly and reject invalid formats."""
    cfg = _study_config(
        study_id='study "<xss>" & ok', policies=("cand",), tasks=("t1",)
    )
    traj = _make_traj(
        8, decision=DECISION_NO_DIFF, stopping_point=8, low_base=-0.04, high_base=0.05
    )
    replay_item = SingleReplayResult(
        policy="cand",
        task="t1",
        trajectory=traj,
        decision=DECISION_NO_DIFF,
        stopping_point=8,
        pairs_used=8,
        available_pairs=8,
        trials_saved=0,
        full_data_decision=DECISION_NO_DIFF,
        matches_full_data=True,
        unpaired_count=0,
        duplicate_count=0,
    )

    svg_html = render_evidence_plot_html(cfg, [replay_item], fmt="svg")
    assert svg_html.startswith("<svg")
    assert "STOP @ 8" in svg_html

    png_low = render_evidence_plot_png(cfg, [replay_item], dpi=72)
    png_high = render_evidence_plot_png(cfg, [replay_item], dpi=180)
    assert png_low.startswith(b"\x89PNG\r\n\x1a\n")
    assert png_high.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(png_high) > len(png_low)

    png_html = render_evidence_plot_html(cfg, [replay_item], fmt="png", dpi=96)
    assert png_html.startswith('<img src="data:image/png;base64,')
    assert "&lt;xss&gt;" in png_html
    assert "<xss>" not in png_html
    b64_payload = png_html.split("base64,", 1)[1].split('"', 1)[0]
    assert base64.b64decode(b64_payload).startswith(b"\x89PNG\r\n\x1a\n")

    with pytest.raises(ValueError, match="Plot format must be 'svg' or 'png'"):
        render_evidence_plot_html(cfg, [replay_item], fmt="pdf")  # type: ignore[arg-type]


def test_write_evidence_plot_and_write_replay_evidence_plot(tmp_path):
    """Writes .svg/.png atomically, creates parents, and rejects invalid inputs."""
    cfg, trials = load_sample_study()
    orig_summary = replay_study(
        cfg, trials, evaluate=evaluate_sequence, order="original"
    )

    svg_out = tmp_path / "nested" / "sample6.SVG"
    png_out = tmp_path / "nested" / "sample6.png"

    written_svg = write_replay_evidence_plot(orig_summary, svg_out)
    written_png = write_replay_evidence_plot(orig_summary, png_out, dpi=100)
    assert written_svg == svg_out
    assert written_png == png_out
    assert svg_out.read_text(encoding="utf-8").startswith("<svg")
    assert png_out.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert not list((tmp_path / "nested").glob(".*.tmp"))

    bad_out = tmp_path / "bad.pdf"
    with pytest.raises(ValueError, match="Unsupported plot file extension"):
        write_evidence_plot(cfg, [], bad_out)
    assert not bad_out.exists()

    rand_summary = replay_study(
        cfg, trials, evaluate=evaluate_sequence, order="random", n_orders=3, seed=1
    )
    with pytest.raises(ValueError, match="single-order"):
        write_replay_evidence_plot(rand_summary, tmp_path / "rand.svg")


# ============================================================================
# Group 3: 6-panel sample & 20-panel LIBERO-10 small multiples (REP-10)
# ============================================================================


def test_sample_6_panel_and_libero_20_panel_plots(tmp_path):
    """REP-10: renders 6-panel sample and 20-comparison LIBERO-10 SVG/PNG cleanly."""
    sample_cfg, sample_trials = load_sample_study()
    sample_summary = replay_study(
        sample_cfg, sample_trials, evaluate=evaluate_sequence, order="original"
    )
    sample_fig = build_evidence_figure(sample_cfg, sample_summary.comparisons)
    assert len([ax for ax in sample_fig.get_axes() if ax.get_visible()]) == 6
    sample_svg = render_evidence_plot_svg(sample_cfg, sample_summary.comparisons)
    assert "STOP @ 41" in sample_svg
    assert "STOP @ 37" in sample_svg

    libero_trials = load_trials_from_csv(DATA_DIR / "libero_full_trials.csv")
    libero_cfg = StudyConfig(
        study_id="libero-full",
        baseline="pi05_base",
        policies=("pi05_nas50", "pi05_noise015"),
        tasks=tuple(f"libero_10_{i}" for i in range(10)),
    )
    libero_summary = replay_study(
        libero_cfg, libero_trials, evaluate=evaluate_sequence, order="original"
    )
    libero_fig = build_evidence_figure(libero_cfg, libero_summary.comparisons)
    visible_axes = [ax for ax in libero_fig.get_axes() if ax.get_visible()]
    assert len(visible_axes) == 20

    libero_svg = tmp_path / "libero20.svg"
    write_replay_evidence_plot(libero_summary, libero_svg)
    svg_text = libero_svg.read_text(encoding="utf-8")
    assert "STOP @ 42" in svg_text
    assert "STOP @ 38" in svg_text
    assert ET.fromstring(svg_text).tag.endswith("svg")
