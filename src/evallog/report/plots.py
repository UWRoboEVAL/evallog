"""Colorblind-safe evidence plots for sequential policy comparisons.

Implements REP-10 using Matplotlib's non-interactive OO Figure API so plots
render cleanly in headless CI without requiring GUI backends.
"""

from __future__ import annotations

import base64
import html
import io
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_svg import FigureCanvasSVG
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator

from evallog.replay import (
    DECISION_BASELINE_BETTER,
    DECISION_INCONCLUSIVE,
    DECISION_KEEP_GOING,
    DECISION_NEW_BETTER,
    DECISION_NO_DATA,
    DECISION_NO_DIFF,
    SingleReplayResult,
    StudyReplaySummary,
)
from evallog.report.export import _write_bytes_atomic
from evallog.report.summary import ComparisonStatus, status_from_replay
from evallog.study import StudyConfig


@dataclass(frozen=True)
class _DecisionStyle:
    """Visual styling for one decision state (color + linestyle + marker + label)."""

    color: str
    linestyle: str
    marker: str
    prefix: str


# Okabe-Ito colorblind-safe palette paired with distinct line styles and text prefixes.
DECISION_STYLES: dict[str, _DecisionStyle] = {
    DECISION_NEW_BETTER: _DecisionStyle("#0072B2", "-", "^", "[+]"),
    DECISION_BASELINE_BETTER: _DecisionStyle("#D55E00", "--", "v", "[-]"),
    DECISION_NO_DIFF: _DecisionStyle("#009E73", "-.", "s", "[=]"),
    DECISION_INCONCLUSIVE: _DecisionStyle("#E69F00", ":", "D", "[?]"),
    DECISION_KEEP_GOING: _DecisionStyle("#334155", "-", "o", "[...]"),
    DECISION_NO_DATA: _DecisionStyle("#64748B", "--", "", "[0]"),
}
_DECISION_STYLES = DECISION_STYLES  # old private name, still imported by tests


def _normalize_statuses(
    config: StudyConfig,
    items: Sequence[ComparisonStatus | SingleReplayResult],
) -> list[ComparisonStatus]:
    """Align comparison items to ``config.comparisons`` in deterministic order.

    Args:
        config: Study settings supplying the canonical ``comparisons`` list.
        items: ``ComparisonStatus`` or ``SingleReplayResult`` items; any
            missing comparison defaults to ``"no data"``.

    Returns:
        List of ``ComparisonStatus`` aligned to ``config.comparisons``.

    Raises:
        ValueError: If an item belongs to an unlisted comparison or duplicates
            a ``(policy, task)`` pair.
    """
    by_key: dict[tuple[str, str], ComparisonStatus] = {}
    expected = set(config.comparisons)
    for item in items:
        status = (
            status_from_replay(item) if isinstance(item, SingleReplayResult) else item
        )
        key = (status.policy, status.task)
        if key not in expected:
            raise ValueError(f"Comparison {key!r} is not in study comparisons.")
        if key in by_key:
            raise ValueError(f"Duplicate comparison status for {key!r}.")
        by_key[key] = status

    return [
        by_key.get(
            (policy, task),
            ComparisonStatus(
                policy=policy,
                task=task,
                decision=DECISION_NO_DATA,
                pairs_used=0,
            ),
        )
        for policy, task in config.comparisons
    ]


def _draw_reference_lines(ax: object, delta: float, x_max: float) -> None:
    """Draw the zero tie line and shaded ±delta equivalence band on ``ax``.

    Args:
        ax: Matplotlib ``Axes`` object to draw into.
        delta: Equivalence margin around zero.
        x_max: Maximum x-coordinate (pair index) displayed on the panel.

    Side effects:
        Mutates ``ax`` by adding horizontal bands/lines and setting axis limits
        and integer x-ticks.
    """
    ax.axhspan(-delta, delta, color="#E2E8F0", alpha=0.55, zorder=1)
    ax.axhline(0.0, color="#111827", linewidth=1.1, linestyle="-", zorder=2)
    ax.axhline(delta, color="#475569", linewidth=0.9, linestyle="--", zorder=2)
    ax.axhline(-delta, color="#475569", linewidth=0.9, linestyle="--", zorder=2)
    ax.set_xlim(0.5, max(1.5, x_max + 0.5))
    ax.set_ylim(-1.08, 1.08)
    if x_max <= 1.0:
        ax.set_xticks([1])
    else:
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))


def _draw_empty_panel(
    ax: object,
    status: ComparisonStatus,
    config: StudyConfig,
    style: _DecisionStyle,
) -> None:
    """Render an informative panel when no step trajectory is available.

    Args:
        ax: Matplotlib ``Axes`` object to draw into.
        status: Comparison status lacking step history.
        config: Study settings supplying ``delta``.
        style: Colorblind-safe visual style matching ``status.decision``.

    Side effects:
        Mutates ``ax`` by drawing reference lines and a centered text notice.
    """
    _draw_reference_lines(ax, config.delta, x_max=max(1, status.pairs_used))
    note = (
        "No paired trials yet"
        if status.decision == DECISION_NO_DATA
        else "No step trajectory recorded"
    )
    ax.text(
        0.5,
        0.5,
        f"{style.prefix} {note}",
        transform=ax.transAxes,
        ha="center",
        va="center",
        fontsize=10,
        fontweight="bold",
        color="#1E293B",
        bbox={
            "boxstyle": "round,pad=0.35",
            "facecolor": "#F8FAFC",
            "edgecolor": style.color,
            "linestyle": "--",
            "linewidth": 1.3,
        },
        zorder=5,
    )


def _draw_trajectory_panel(
    ax: object,
    status: ComparisonStatus,
    config: StudyConfig,
    style: _DecisionStyle,
) -> None:
    """Draw confidence bounds, midpoint curve, and stopping marker for one comparison.

    Args:
        ax: Matplotlib ``Axes`` object to draw into.
        status: Comparison status with a non-empty ``trajectory``.
        config: Study settings supplying ``delta``.
        style: Colorblind-safe visual style (color, linestyle, marker, prefix).

    Side effects:
        Mutates ``ax`` with confidence envelopes, midpoint markers, and a
        ``STOP @ N`` annotation when ``status.stopping_point`` is set.
    """
    assert status.trajectory is not None
    steps = status.trajectory.steps
    xs = [step.pair_index for step in steps]
    lowers = [step.lower for step in steps]
    uppers = [step.upper for step in steps]
    mids = [(lo + hi) / 2.0 for lo, hi in zip(lowers, uppers, strict=True)]

    _draw_reference_lines(ax, config.delta, x_max=float(xs[-1]))

    if len(steps) == 1:
        x0 = xs[0]
        ax.vlines(x0, lowers[0], uppers[0], color=style.color, linewidth=2.4, zorder=3)
        ax.scatter(
            [x0, x0, x0],
            [lowers[0], mids[0], uppers[0]],
            color=style.color,
            marker=style.marker or "o",
            s=42,
            zorder=4,
        )
    else:
        ax.fill_between(xs, lowers, uppers, color=style.color, alpha=0.20, zorder=2)
        ax.plot(
            xs,
            lowers,
            color=style.color,
            linewidth=1.1,
            linestyle=style.linestyle,
            zorder=3,
        )
        ax.plot(
            xs,
            uppers,
            color=style.color,
            linewidth=1.1,
            linestyle=style.linestyle,
            zorder=3,
        )
        mark_every = max(1, len(xs) // 10)
        ax.plot(
            xs,
            mids,
            color=style.color,
            linewidth=2.0,
            linestyle=style.linestyle,
            marker=style.marker or "o",
            markevery=mark_every,
            markersize=5,
            zorder=4,
        )

    if status.stopping_point is not None:
        stop_x = status.stopping_point
        stop_idx = next(
            (i for i, x in enumerate(xs) if x == stop_x),
            len(xs) - 1,
        )
        stop_y = mids[stop_idx]
        ax.axvline(stop_x, color=style.color, linewidth=1.4, linestyle=":", zorder=4)
        ax.scatter(
            [stop_x],
            [stop_y],
            color="#111827",
            facecolor=style.color,
            marker="*",
            s=140,
            zorder=6,
        )
        ha = "right" if stop_x > max(xs) * 0.68 else "left"
        dx = -6 if ha == "right" else 6
        ax.annotate(
            f"STOP @ {stop_x}",
            xy=(stop_x, stop_y),
            xytext=(dx, 10),
            textcoords="offset points",
            ha=ha,
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
            color="#0F172A",
            bbox={
                "boxstyle": "round,pad=0.2",
                "facecolor": "#FFFFFF",
                "edgecolor": style.color,
                "linewidth": 1.0,
            },
            zorder=7,
        )


def build_evidence_figure(
    config: StudyConfig,
    statuses: Sequence[ComparisonStatus | SingleReplayResult],
    *,
    title: str | None = None,
) -> Figure:
    """Build a Matplotlib ``Figure`` with small-multiple evidence curves (REP-10).

    Args:
        config: Verified study settings.
        statuses: Comparison outcomes or single-order replay results.
        title: Optional suptitle override; defaults to a title naming
            ``config.study_id``.

    Returns:
        Headless Matplotlib ``Figure`` (1 column for 1 comparison, 2 columns for
        2+ comparisons) using Okabe-Ito styling and redundant non-color cues.

    Raises:
        ValueError: If ``statuses`` contains unknown or duplicate comparisons.
    """
    ordered = _normalize_statuses(config, statuses)
    n_panels = len(ordered)
    ncols = 1 if n_panels == 1 else 2
    nrows = math.ceil(n_panels / ncols)
    fig_width = 7.6 if ncols == 1 else 12.2
    fig_height = max(3.9, 3.25 * nrows + 0.9)

    fig = Figure(figsize=(fig_width, fig_height), layout="constrained")
    axes = fig.subplots(nrows, ncols, squeeze=False)

    for idx, status in enumerate(ordered):
        row, col = divmod(idx, ncols)
        ax = axes[row][col]
        style = DECISION_STYLES[status.decision]

        if status.trajectory is not None and status.trajectory.steps:
            _draw_trajectory_panel(ax, status, config, style)
        else:
            _draw_empty_panel(ax, status, config, style)

        ax.set_title(
            f"{status.policy} vs {config.baseline} — {status.task}",
            fontsize=10.5,
            fontweight="bold",
            pad=8,
        )
        badge_text = f"{style.prefix} {status.decision} (n={status.pairs_used})"
        ax.text(
            0.02,
            0.95,
            badge_text,
            transform=ax.transAxes,
            ha="left",
            va="top",
            fontsize=8.5,
            fontweight="bold",
            color="#0F172A",
            bbox={
                "boxstyle": "round,pad=0.25",
                "facecolor": "#FFFFFF",
                "alpha": 0.92,
                "edgecolor": style.color,
                "linewidth": 1.2,
            },
            zorder=7,
        )
        ax.set_xlabel("Complete pairs", fontsize=9.5)
        ax.set_ylabel(f"{config.metric} diff (policy - baseline)", fontsize=9.5)
        ax.grid(True, axis="both", color="#E2E8F0", linewidth=0.6, alpha=0.8)

    for idx in range(n_panels, nrows * ncols):
        row, col = divmod(idx, ncols)
        axes[row][col].set_visible(False)

    heading = title or f"evallog Evidence Plot — {config.study_id}"
    fig.suptitle(heading, fontsize=13, fontweight="bold")
    legend_handles = [
        Line2D([0], [0], color="#111827", linewidth=1.1, label="0 (no difference)"),
        Patch(
            facecolor="#E2E8F0",
            edgecolor="#475569",
            linestyle="--",
            label=f"±delta equivalence (±{config.delta:g})",
        ),
        Line2D(
            [0],
            [0],
            color="#0072B2",
            marker="*",
            linestyle="None",
            markersize=10,
            label="Stopping point (STOP)",
        ),
    ]
    fig.legend(
        handles=legend_handles,
        loc="outside lower center",
        ncol=3,
        frameon=False,
        fontsize=9,
    )
    return fig


def render_evidence_plot_svg(
    config: StudyConfig,
    statuses: Sequence[ComparisonStatus | SingleReplayResult],
    *,
    title: str | None = None,
) -> str:
    """Render an inline-ready SVG string for the evidence plot (REP-10).

    Args:
        config: Verified study settings.
        statuses: Comparison outcomes or single-order replay results.
        title: Optional figure title override.

    Returns:
        SVG markup string starting at ``<svg`` suitable for direct HTML
        embedding or saving to ``.svg``.
    """
    fig = build_evidence_figure(config, statuses, title=title)
    buf = io.StringIO()
    FigureCanvasSVG(fig).print_svg(buf)
    raw_svg = buf.getvalue()
    start = raw_svg.find("<svg")
    return raw_svg[start:] if start != -1 else raw_svg


def render_evidence_plot_png(
    config: StudyConfig,
    statuses: Sequence[ComparisonStatus | SingleReplayResult],
    *,
    dpi: int = 150,
    title: str | None = None,
) -> bytes:
    """Render PNG bytes for the evidence plot (REP-10).

    Args:
        config: Verified study settings.
        statuses: Comparison outcomes or single-order replay results.
        dpi: Output resolution in dots per inch.
        title: Optional figure title override.

    Returns:
        Raw PNG image bytes rendered via ``FigureCanvasAgg``.
    """
    fig = build_evidence_figure(config, statuses, title=title)
    fig.set_dpi(dpi)
    buf = io.BytesIO()
    FigureCanvasAgg(fig).print_png(buf)
    return buf.getvalue()


def render_evidence_plot_html(
    config: StudyConfig,
    statuses: Sequence[ComparisonStatus | SingleReplayResult],
    *,
    fmt: Literal["svg", "png"] = "svg",
    dpi: int = 150,
    title: str | None = None,
) -> str:
    """Render self-contained HTML markup embedding the evidence plot.

    Args:
        config: Verified study settings.
        statuses: Comparison outcomes or single-order replay results.
        fmt: Embedded format, either ``"svg"`` or ``"png"`` (base64 data URI).
        dpi: Resolution used when ``fmt == "png"``.
        title: Optional figure title override.

    Returns:
        HTML fragment containing inline SVG or a self-contained ``<img>`` tag.

    Raises:
        ValueError: If ``fmt`` is not ``"svg"`` or ``"png"``.
    """
    if fmt == "svg":
        return render_evidence_plot_svg(config, statuses, title=title)
    if fmt == "png":
        png_bytes = render_evidence_plot_png(config, statuses, dpi=dpi, title=title)
        encoded = base64.b64encode(png_bytes).decode("ascii")
        alt = html.escape(
            f"Evidence plot for {config.study_id} ({len(config.comparisons)} comparisons)",
            quote=True,
        )
        return f'<img src="data:image/png;base64,{encoded}" alt="{alt}">'
    raise ValueError(f"Plot format must be 'svg' or 'png', not {fmt!r}.")


def write_evidence_plot(
    config: StudyConfig,
    statuses: Sequence[ComparisonStatus | SingleReplayResult],
    path: str | Path,
    *,
    dpi: int = 150,
    title: str | None = None,
) -> Path:
    """Atomically write an evidence plot as ``.svg`` or ``.png`` (REP-10).

    Args:
        config: Verified study settings.
        statuses: Comparison outcomes or single-order replay results.
        path: Output file path ending in ``.svg`` or ``.png``.
        dpi: Resolution used when writing ``.png``.
        title: Optional figure title override.

    Returns:
        ``Path`` of the written plot file.

    Raises:
        ValueError: If ``path`` does not end in ``.svg`` or ``.png``.
        OSError: If creating directories or replacing ``path`` fails.

    Side effects:
        Creates missing parent directories and atomically writes the plot file
        to ``path``.
    """
    target = Path(path)
    ext = target.suffix.lower()
    if ext == ".svg":
        payload = render_evidence_plot_svg(config, statuses, title=title).encode(
            "utf-8"
        )
    elif ext == ".png":
        payload = render_evidence_plot_png(config, statuses, dpi=dpi, title=title)
    else:
        raise ValueError(
            f"Unsupported plot file extension {target.suffix!r}; use '.svg' or '.png'."
        )
    return _write_bytes_atomic(target, payload)


def write_replay_evidence_plot(
    summary: StudyReplaySummary,
    path: str | Path,
    *,
    dpi: int = 150,
    title: str | None = None,
) -> Path:
    """Write the evidence plot for a single-order ``StudyReplaySummary`` (UC5/UC6).

    Args:
        summary: Replay summary produced with ``order == "original"``.
        path: Output file path ending in ``.svg`` or ``.png``.
        dpi: Resolution used when writing ``.png``.
        title: Optional figure title override.

    Returns:
        ``Path`` of the written plot file.

    Raises:
        ValueError: If ``summary.order`` is not ``"original"`` or ``path`` has
            an unsupported extension.
        OSError: If writing ``path`` fails.

    Side effects:
        Creates missing parent directories and atomically writes ``path`` on
        disk.
    """
    if summary.order != "original":
        raise ValueError(
            "Evidence trajectory plot requires a single-order ('original') replay."
        )
    statuses = [
        item for item in summary.comparisons if isinstance(item, SingleReplayResult)
    ]
    return write_evidence_plot(summary.study, statuses, path, dpi=dpi, title=title)
