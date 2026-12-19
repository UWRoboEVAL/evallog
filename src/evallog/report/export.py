"""Render and atomically write self-contained HTML and CSV reports.

Implements REP-11 and REP-12 from ``ReportData``.
"""

from __future__ import annotations

import csv
import html
import io
import os
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from evallog.replay import (
    DECISION_BASELINE_BETTER,
    DECISION_INCONCLUSIVE,
    DECISION_KEEP_GOING,
    DECISION_NEW_BETTER,
    DECISION_NO_DATA,
    DECISION_NO_DIFF,
)
from evallog.report.summary import (
    ComparisonRow,
    ComparisonStatus,
    ReportData,
    build_report_data,
)
from evallog.schema import Trial
from evallog.study import StudyConfig

CSV_FIELDS: tuple[str, ...] = (
    "study_id",
    "baseline",
    "policy",
    "task",
    "metric",
    "decision",
    "status_kind",
    "pairs_used",
    "stopping_point",
    "lower",
    "upper",
    "unpaired_count",
    "duplicate_count",
    "conclusion",
)

# Colorblind-safe badge styles paired with explicit text prefixes (never color alone).
_BADGE_META: dict[str, tuple[str, str]] = {
    DECISION_NEW_BETTER: ("[+] New policy better", "badge-new"),
    DECISION_BASELINE_BETTER: ("[-] Baseline better", "badge-base"),
    DECISION_NO_DIFF: ("[=] No meaningful difference", "badge-nodiff"),
    DECISION_INCONCLUSIVE: ("[?] Inconclusive", "badge-inconclusive"),
    DECISION_KEEP_GOING: ("[...] Keep going", "badge-keepgoing"),
    DECISION_NO_DATA: ("[0] No data", "badge-nodata"),
}

_CSS = """
:root {
  color-scheme: light;
  --fg: #111827;
  --muted: #374151;
  --bg: #ffffff;
  --surface: #f8fafc;
  --border: #cbd5e1;
}
html { font-size: 100%; }
body {
  margin: 0;
  padding: 1.5rem 1.25rem 3rem;
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  font-size: 1rem;
  line-height: 1.55;
  color: var(--fg);
  background: var(--bg);
}
main {
  max-width: 74rem;
  margin: 0 auto;
}
h1 { font-size: 1.85rem; margin: 0 0 0.4rem; }
h2 {
  font-size: 1.35rem;
  margin: 2rem 0 0.75rem;
  border-bottom: 2px solid var(--border);
  padding-bottom: 0.3rem;
}
.meta { color: var(--muted); margin: 0 0 1.25rem; font-size: 0.95rem; }
.callout {
  background: var(--surface);
  border: 1px solid var(--border);
  border-left: 5px solid #0072B2;
  padding: 0.9rem 1.1rem;
  border-radius: 0.25rem;
  margin: 1rem 0 1.5rem;
}
.callout ul { margin: 0.4rem 0 0; padding-left: 1.25rem; }
.callout li { margin: 0.3rem 0; }
.table-scroll {
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: 0.25rem;
}
table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
  font-size: 0.95rem;
}
th, td {
  padding: 0.6rem 0.75rem;
  border-bottom: 1px solid var(--border);
  vertical-align: top;
}
th {
  background: var(--surface);
  font-weight: 700;
  white-space: nowrap;
}
tr:last-child td { border-bottom: none; }
.num {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.badge {
  display: inline-block;
  padding: 0.15rem 0.5rem;
  border-radius: 0.25rem;
  font-weight: 700;
  font-size: 0.88rem;
  white-space: nowrap;
  color: #0f172a;
  border: 2px solid #475569;
  background: #f1f5f9;
}
.badge-new { border-color: #0072B2; background: #e6f2fa; }
.badge-base { border-color: #D55E00; background: #fdf0e6; }
.badge-nodiff { border-color: #009E73; background: #e6f7f2; }
.badge-inconclusive { border-color: #E69F00; background: #fef7e6; }
.badge-keepgoing { border-color: #475569; background: #f1f5f9; }
.badge-nodata { border-style: dashed; border-color: #64748b; background: #f8fafc; }
.plot-container {
  background: var(--bg);
  border: 1px solid var(--border);
  padding: 0.75rem;
  border-radius: 0.25rem;
  overflow-x: auto;
}
.plot-container img, .plot-container svg {
  max-width: 100%;
  height: auto;
  display: block;
}
blockquote.citation {
  margin: 0.75rem 0 0;
  padding: 0.75rem 1rem;
  background: var(--surface);
  border-left: 4px solid #009E73;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.9rem;
}
.muted { color: var(--muted); }
@media print {
  body { padding: 0; }
  .table-scroll { overflow: visible; border: none; }
}
""".strip()


@dataclass(frozen=True)
class ReportFiles:
    """Paths and underlying structured data for a generated report."""

    html_path: Path
    csv_path: Path
    data: ReportData


def _esc(value: object) -> str:
    """HTML-escape any value as a safe string.

    Args:
        value: Arbitrary Python value converted via ``str`` and escaped.

    Returns:
        HTML-escaped text with quotes escaped.
    """
    return html.escape(str(value), quote=True)


def _format_interval_cell(row: ComparisonRow) -> str:
    """Format interval bounds for the HTML status table.

    Args:
        row: Comparison summary row containing optional ``lower`` and ``upper``.

    Returns:
        Formatted interval ``"[+0.100, +0.200]"`` or an em-dash ``"—"`` when
        no bounds exist.
    """
    if row.lower is None or row.upper is None:
        return "—"
    return f"[{row.lower:+.3f}, {row.upper:+.3f}]"


def _format_csv_float(value: float | None) -> str:
    """Format an optional float consistently for CSV cells.

    Args:
        value: Float bound to format, or ``None``.

    Returns:
        Six-decimal string when ``value`` is present, or ``""`` when ``None``.
    """
    return "" if value is None else f"{value:.6f}"


def _write_bytes_atomic(path: Path, payload: bytes) -> Path:
    """Write ``payload`` to ``path`` via a temporary file in the same directory.

    Args:
        path: Destination file path.
        payload: Raw bytes to write atomically.

    Returns:
        Resolved ``Path`` written to disk.

    Raises:
        OSError: If directory creation, temporary write, or ``os.replace``
            fails.

    Side effects:
        Creates missing parent directories, writes a temporary file beside
        ``path``, atomically replaces ``path`` via ``os.replace``, and deletes
        the temporary file if an error occurs before replacement.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target.parent,
            prefix=f".{target.stem}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(payload)
        os.replace(tmp_path, target)
    except BaseException:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return target


def _write_text_atomic(path: Path, content: str) -> Path:
    """Write UTF-8 text atomically to ``path``.

    Args:
        path: Destination file path.
        content: UTF-8 string payload.

    Returns:
        ``Path`` to the written file.

    Raises:
        OSError: If creating directories or replacing the file fails.

    Side effects:
        Creates parent directories if missing and atomically replaces ``path``
        on disk.
    """
    return _write_bytes_atomic(Path(path), content.encode("utf-8"))


def render_csv_summary(data: ReportData) -> str:
    """Render the machine-readable CSV summary table (REP-12).

    Args:
        data: Structured report payload.

    Returns:
        UTF-8 CSV text with ``CSV_FIELDS`` header and one row per comparison.
    """
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_FIELDS, lineterminator="\n")
    writer.writeheader()
    for row in data.rows:
        writer.writerow(
            {
                "study_id": row.study_id,
                "baseline": row.baseline,
                "policy": row.policy,
                "task": row.task,
                "metric": row.metric,
                "decision": row.decision,
                "status_kind": row.status_kind,
                "pairs_used": row.pairs_used,
                "stopping_point": (
                    "" if row.stopping_point is None else row.stopping_point
                ),
                "lower": _format_csv_float(row.lower),
                "upper": _format_csv_float(row.upper),
                "unpaired_count": row.unpaired_count,
                "duplicate_count": row.duplicate_count,
                "conclusion": row.conclusion,
            }
        )
    return buf.getvalue()


def write_csv_summary(data: ReportData, path: str | Path) -> Path:
    """Atomically write the CSV summary table to ``path`` (REP-12).

    Args:
        data: Structured report payload.
        path: Destination ``.csv`` file path.

    Returns:
        ``Path`` of the written CSV file.

    Side effects:
        Creates parent directories if missing and atomically writes ``path``.
    """
    return _write_text_atomic(Path(path), render_csv_summary(data))


def _render_takeaways_section(data: ReportData) -> str:
    """Render plain-language one-sentence conclusions for every comparison.

    Args:
        data: Structured report payload.

    Returns:
        HTML ``<section>`` snippet summarizing study guarantees and conclusions.
    """
    items = "\n".join(f"      <li>{_esc(row.conclusion)}</li>" for row in data.rows)
    return (
        '  <section aria-labelledby="conclusions-heading">\n'
        '    <h2 id="conclusions-heading">Conclusions</h2>\n'
        '    <div class="callout">\n'
        f"      <p><strong>Study error guarantee:</strong> "
        f"{_esc(data.method_summary.alpha_percent)} across "
        f"{data.method_summary.num_comparisons} comparison(s) "
        f"({_esc(data.method_summary.correction)}).</p>\n"
        "      <ul>\n"
        f"{items}\n"
        "      </ul>\n"
        "    </div>\n"
        "  </section>"
    )


def _render_policy_overview_section(data: ReportData) -> str:
    """Render descriptive per-policy totals across all study tasks.

    Args:
        data: Structured report payload.

    Returns:
        HTML ``<section>`` containing the per-policy decision counts table.
    """
    rows_html = []
    for item in data.policy_overviews:
        rows_html.append(
            "          <tr>"
            f"<td>{_esc(item.policy)}</td>"
            f'<td class="num">{item.total_comparisons}</td>'
            f'<td class="num">{item.new_better_count}</td>'
            f'<td class="num">{item.baseline_better_count}</td>'
            f'<td class="num">{item.no_diff_count}</td>'
            f'<td class="num">{item.inconclusive_count}</td>'
            f'<td class="num">{item.keep_going_count}</td>'
            f'<td class="num">{item.no_data_count}</td>'
            f'<td class="num">{item.total_pairs_used}</td>'
            "</tr>"
        )
    body = "\n".join(rows_html)
    return (
        '  <section aria-labelledby="overall-heading">\n'
        '    <h2 id="overall-heading">Overall Summary by Policy</h2>\n'
        '    <div class="table-scroll">\n'
        "      <table>\n"
        "        <thead>\n"
        "          <tr>"
        '<th scope="col">Policy</th>'
        '<th scope="col">Comparisons</th>'
        '<th scope="col">New Better</th>'
        '<th scope="col">Baseline Better</th>'
        '<th scope="col">No Diff</th>'
        '<th scope="col">Inconclusive</th>'
        '<th scope="col">Keep Going</th>'
        '<th scope="col">No Data</th>'
        '<th scope="col">Pairs Used</th>'
        "</tr>\n"
        "        </thead>\n"
        "        <tbody>\n"
        f"{body}\n"
        "        </tbody>\n"
        "      </table>\n"
        "    </div>\n"
        "  </section>"
    )


def _render_comparison_table_section(data: ReportData) -> str:
    """Render one row per comparison, keeping undecided and no-data rows visible.

    Args:
        data: Structured report payload.

    Returns:
        HTML ``<section>`` containing the full comparison status table.
    """
    rows_html = []
    for row in data.rows:
        label, css_class = _BADGE_META[row.decision]
        stop_text = "—" if row.stopping_point is None else str(row.stopping_point)
        rows_html.append(
            "          <tr>"
            f"<td>{_esc(row.policy)}</td>"
            f"<td>{_esc(row.task)}</td>"
            f'<td><span class="badge {css_class}">{_esc(label)}</span></td>'
            f'<td class="num">{row.pairs_used}</td>'
            f'<td class="num">{_esc(stop_text)}</td>'
            f'<td class="num">{_esc(_format_interval_cell(row))}</td>'
            f'<td class="num">{row.unpaired_count}</td>'
            f'<td class="num">{row.duplicate_count}</td>'
            f"<td>{_esc(row.conclusion)}</td>"
            "</tr>"
        )
    body = "\n".join(rows_html)
    return (
        '  <section aria-labelledby="comparisons-heading">\n'
        '    <h2 id="comparisons-heading">Comparison Status Table</h2>\n'
        '    <div class="table-scroll">\n'
        "      <table>\n"
        "        <thead>\n"
        "          <tr>"
        '<th scope="col">Policy</th>'
        '<th scope="col">Task</th>'
        '<th scope="col">Decision</th>'
        '<th scope="col">Pairs Used</th>'
        '<th scope="col">Stopping Point</th>'
        '<th scope="col">Interval (Policy - Baseline)</th>'
        '<th scope="col">Unpaired</th>'
        '<th scope="col">Duplicates</th>'
        '<th scope="col">Conclusion</th>'
        "</tr>\n"
        "        </thead>\n"
        "        <tbody>\n"
        f"{body}\n"
        "        </tbody>\n"
        "      </table>\n"
        "    </div>\n"
        "  </section>"
    )


def _render_plot_section(embedded_plot_html: str | None) -> str:
    """Render the inline evidence plot block when provided.

    Args:
        embedded_plot_html: Inline SVG markup or ``<img>`` tag, or ``None`` when
            omitted.

    Returns:
        HTML ``<section>`` wrapping the embedded plot or a fallback notice.
    """
    inner = (
        embedded_plot_html
        if embedded_plot_html is not None
        else '<p class="muted">No evidence plot included in this report.</p>'
    )
    return (
        '  <section aria-labelledby="plot-heading">\n'
        '    <h2 id="plot-heading">Evidence Plot</h2>\n'
        f'    <div class="plot-container">{inner}</div>\n'
        "  </section>"
    )


def _render_failure_modes_section(data: ReportData) -> str:
    """Render failure-mode counts per policy or 'None recorded' when empty.

    Args:
        data: Structured report payload.

    Returns:
        HTML ``<section>`` listing failure-mode frequencies per policy.
    """
    if not data.failure_summary.has_failures:
        return (
            '  <section aria-labelledby="failures-heading">\n'
            '    <h2 id="failures-heading">Failure Modes by Policy</h2>\n'
            "    <p>None recorded</p>\n"
            "  </section>"
        )

    rows_html = []
    for pol in data.failure_summary.policies:
        if not pol.counts:
            rows_html.append(
                "          <tr>"
                f"<td>{_esc(pol.policy)}</td>"
                "<td>None recorded</td>"
                '<td class="num">0</td>'
                f'<td class="num">{pol.total_trials}</td>'
                "</tr>"
            )
            continue
        for reason, count in pol.counts:
            rows_html.append(
                "          <tr>"
                f"<td>{_esc(pol.policy)}</td>"
                f"<td>{_esc(reason)}</td>"
                f'<td class="num">{count}</td>'
                f'<td class="num">{pol.total_trials}</td>'
                "</tr>"
            )
    body = "\n".join(rows_html)
    return (
        '  <section aria-labelledby="failures-heading">\n'
        '    <h2 id="failures-heading">Failure Modes by Policy</h2>\n'
        '    <div class="table-scroll">\n'
        "      <table>\n"
        "        <thead>\n"
        "          <tr>"
        '<th scope="col">Policy</th>'
        '<th scope="col">Failure Mode</th>'
        '<th scope="col">Count</th>'
        '<th scope="col">Total Trials</th>'
        "</tr>\n"
        "        </thead>\n"
        "        <tbody>\n"
        f"{body}\n"
        "        </tbody>\n"
        "      </table>\n"
        "    </div>\n"
        "  </section>"
    )


def _render_method_section(data: ReportData) -> str:
    """Render study rules and citable statistical method details.

    Args:
        data: Structured report payload.

    Returns:
        HTML ``<section>`` detailing study parameters, guarantee, and citation.
    """
    m = data.method_summary
    rules = [
        ("Study ID", m.study_id),
        ("Baseline", m.baseline),
        ("Candidate policies", ", ".join(m.policies)),
        ("Tasks", ", ".join(m.tasks)),
        ("Metric", m.metric),
        ("Study alpha", f"{m.alpha:g} ({m.alpha_percent})"),
        ("Equivalence margin (delta)", f"+/-{m.delta:g}"),
        ("Maximum pairs (max_trials)", str(m.max_trials)),
        ("Multiple comparisons", f"{m.correction} (K={m.num_comparisons})"),
        ("Per-comparison alpha", f"{m.per_comparison_alpha:.6g}"),
    ]
    rows_html = "\n".join(
        f'          <tr><th scope="row">{_esc(k)}</th><td>{_esc(v)}</td></tr>'
        for k, v in rules
    )
    return (
        '  <section aria-labelledby="method-heading">\n'
        '    <h2 id="method-heading">Study Rules and Methodology</h2>\n'
        f"    <p>{_esc(m.guarantee_text)}</p>\n"
        '    <div class="table-scroll">\n'
        "      <table>\n"
        "        <tbody>\n"
        f"{rows_html}\n"
        "        </tbody>\n"
        "      </table>\n"
        "    </div>\n"
        f'    <blockquote class="citation">{_esc(m.citation_text)}</blockquote>\n'
        "  </section>"
    )


def render_html_report(
    data: ReportData,
    *,
    embedded_plot_html: str | None = None,
) -> str:
    """Render a self-contained, accessible HTML report (REP-11).

    Args:
        data: Structured report payload.
        embedded_plot_html: Optional inline SVG or base64 PNG markup for the
            evidence plot section.

    Returns:
        Complete self-contained HTML5 document string with inline CSS and no
        external asset references.
    """
    generated_iso = data.generated_at.isoformat(timespec="seconds")
    sections = "\n".join(
        [
            _render_takeaways_section(data),
            _render_policy_overview_section(data),
            _render_comparison_table_section(data),
            _render_plot_section(embedded_plot_html),
            _render_failure_modes_section(data),
            _render_method_section(data),
        ]
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"  <title>evallog Report — {_esc(data.study.study_id)}</title>\n"
        f"  <style>\n{_CSS}\n  </style>\n"
        "</head>\n"
        "<body>\n"
        "<main>\n"
        "  <header>\n"
        f"    <h1>evallog Evaluation Report: {_esc(data.study.study_id)}</h1>\n"
        f'    <p class="meta">Baseline: <strong>{_esc(data.study.baseline)}</strong>'
        f" | Metric: <strong>{_esc(data.study.metric)}</strong>"
        f" | Generated: {_esc(generated_iso)}</p>\n"
        "  </header>\n"
        f"{sections}\n"
        "</main>\n"
        "</body>\n"
        "</html>\n"
    )


def write_html_report(
    data: ReportData,
    path: str | Path,
    *,
    embedded_plot_html: str | None = None,
) -> Path:
    """Atomically write the self-contained HTML report to ``path`` (REP-11).

    Args:
        data: Structured report payload.
        path: Destination ``.html`` file path.
        embedded_plot_html: Optional inline plot markup passed to
            ``render_html_report``.

    Returns:
        ``Path`` of the written HTML file.

    Side effects:
        Creates parent directories if missing and atomically writes ``path``.
    """
    content = render_html_report(data, embedded_plot_html=embedded_plot_html)
    return _write_text_atomic(Path(path), content)


def generate_report(
    config: StudyConfig,
    statuses: Sequence[ComparisonStatus],
    trials: Iterable[Trial] = (),
    *,
    output_dir: str | Path,
    html_filename: str = "report.html",
    csv_filename: str = "summary.csv",
    embedded_plot_html: str | None = None,
    include_plot: bool = True,
    generated_at: datetime | None = None,
) -> ReportFiles:
    """Build report data and write both HTML and CSV outputs atomically.

    Args:
        config: Verified study settings.
        statuses: Comparison outcomes (including trajectories when plotting).
        trials: Recorded ``Trial`` records for failure-mode aggregation.
        output_dir: Destination folder for HTML and CSV files.
        html_filename: Output HTML filename inside ``output_dir``.
        csv_filename: Output CSV filename inside ``output_dir``.
        embedded_plot_html: Optional caller-provided inline plot markup.
        include_plot: When ``True`` and step trajectories exist, renders and
            embeds an inline SVG evidence plot if ``embedded_plot_html`` is
            ``None``.
        generated_at: Optional generation timestamp (defaults to UTC now).

    Returns:
        ``ReportFiles`` pointing to the written HTML/CSV paths and ``ReportData``.

    Raises:
        ValueError: If ``statuses`` has invalid or duplicate comparisons.
        OSError: If creating ``output_dir`` or writing either file fails.

    Side effects:
        Creates ``output_dir`` if missing and atomically writes both
        ``html_filename`` and ``csv_filename`` on disk.
    """
    data = build_report_data(config, statuses, trials, generated_at=generated_at)
    plot_html = embedded_plot_html
    if (
        plot_html is None
        and include_plot
        and any(s.trajectory is not None and s.trajectory.steps for s in statuses)
    ):
        from evallog.report.plots import render_evidence_plot_html

        plot_html = render_evidence_plot_html(config, statuses, fmt="svg")

    out_dir = Path(output_dir)
    html_path = write_html_report(
        data,
        out_dir / html_filename,
        embedded_plot_html=plot_html,
    )
    csv_path = write_csv_summary(data, out_dir / csv_filename)
    return ReportFiles(html_path=html_path, csv_path=csv_path, data=data)
