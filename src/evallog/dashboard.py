"""Streamlit dashboard: log trials and see which comparisons can stop.

Start it with ``evallog dashboard --study DIR``.

The dashboard has no checking or statistics of its own. It only shows what
the rest of evallog returns:

* reading a study: ``study.load_verified_study``
* logging a trial: ``logger.log_trial``
* decisions and intervals: ``status.compute_status``

Streamlit is an optional dependency (``pip install 'evallog[dashboard]'``).
It is imported inside the functions that draw the page, so the helper
functions at the top can be used and tested without it.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import replace

import pandas as pd

from evallog.logger import LogError, LogResult, log_trial
from evallog.replay import (
    DECISION_KEEP_GOING,
    DECISION_NO_DATA,
    order_trials_chronologically,
)
from evallog.report.plots import _DECISION_STYLES, render_evidence_plot_png
from evallog.report.summary import (
    OPEN_DECISIONS,
    ComparisonStatus,
    build_method_summary,
    format_conclusion,
)
from evallog.schema import FIELDS, SOURCES, Trial
from evallog.status import _interval_cell, _warnings, compute_status
from evallog.store import StoreError, trial_to_row
from evallog.study import StudyConfig, StudyError, load_verified_study

ALL = "All"
PAGES = ("Log trial", "Status", "Trials")


def policy_choices(config: StudyConfig) -> list[str]:
    """Return the policies to choose from, the baseline first."""
    return [config.baseline, *config.policies]


def is_stopped(status: ComparisonStatus) -> bool:
    """Return True if the comparison is settled, as ``evallog status`` says."""
    return status.decision not in OPEN_DECISIONS


def decision_label(status: ComparisonStatus) -> str:
    """Return the decision as text, such as ``STOP: [-] baseline is better``.

    The ``[-]`` prefixes are the ones used in the evidence plots, so the
    meaning never depends on color alone (REP-10).
    """
    label = f"{_DECISION_STYLES[status.decision].prefix} {status.decision}"
    return f"STOP: {label}" if is_stopped(status) else label


def format_interval(status: ComparisonStatus) -> str:
    """Return the interval as ``evallog status`` prints it."""
    return _interval_cell(status.lower, status.upper)


def status_rows(statuses: Sequence[ComparisonStatus]) -> list[dict[str, object]]:
    """Return one table row per comparison, in study order."""
    return [
        {
            "policy": status.policy,
            "task": status.task,
            "decision": decision_label(status),
            "pairs": status.pairs_used,
            "interval": format_interval(status),
        }
        for status in statuses
    ]


def decision_counts(statuses: Sequence[ComparisonStatus]) -> dict[str, int]:
    """Count the stopped, keep going and no data comparisons."""
    decisions = [status.decision for status in statuses]
    return {
        "Stopped": sum(is_stopped(status) for status in statuses),
        "Keep going": decisions.count(DECISION_KEEP_GOING),
        "No data": decisions.count(DECISION_NO_DATA),
    }


def status_warnings(statuses: Sequence[ComparisonStatus]) -> list[str]:
    """Return the warnings that ``evallog status`` prints, one string each."""
    return [
        f"{status.policy} | {status.task}: {message}"
        for status in statuses
        for message in _warnings(status)
    ]


def trial_rows(
    trials: Sequence[Trial], policy: str = ALL, task: str = ALL
) -> list[dict[str, str]]:
    """Return the trials as ``trials.csv`` rows, newest first.

    Trials with the same time are in reverse file order. ``ALL`` turns a
    filter off.
    """
    return [
        trial_to_row(trial)
        for trial in reversed(order_trials_chronologically(trials))
        if policy in (ALL, trial.policy) and task in (ALL, trial.task)
    ]


def rows_to_csv(rows: Sequence[dict[str, str]]) -> str:
    """Return rows as CSV text with the ``trials.csv`` header."""
    return pd.DataFrame(rows, columns=list(FIELDS)).to_csv(index=False)


def comparison_plot(config: StudyConfig, status: ComparisonStatus) -> bytes:
    """Return a PNG of the evidence plot of one comparison.

    ``report.plots`` draws one panel per comparison of the settings it
    gets, so it gets settings with only this comparison. They are used only
    for drawing; the interval and the decision come from ``status``.
    """
    only_this = replace(config, policies=(status.policy,), tasks=(status.task,))
    return render_evidence_plot_png(only_this, [status])


def _show_status(st, config: StudyConfig, status: ComparisonStatus) -> None:
    """Draw the status of one comparison; a STOP gets a large heading."""
    title = f"{status.policy} vs {config.baseline} on {status.task}"
    details = f"{status.pairs_used} pairs used, interval {format_interval(status)}"
    conclusion = format_conclusion(config, status)
    if is_stopped(status):
        st.success(
            f"## {decision_label(status)}\n\n**{title}**: {details}\n\n{conclusion}"
        )
    else:
        st.info(f"**{decision_label(status)}**\n\n**{title}**: {details}")


def _log_from_form(st, study_dir: str, row: dict[str, str]) -> LogResult | None:
    """Log one trial and show its ID and warnings, or every error."""
    try:
        result = log_trial(study_dir, row)
    except LogError as exc:
        st.error("The trial was not added.")
        for message in exc.messages:
            st.error(message)
        return None
    except (StudyError, StoreError, OSError) as exc:
        st.error(f"The trial was not added. {exc}")
        return None
    outcome = "success" if result.trial.success else "failure"
    st.success(
        f"Added trial {result.trial.trial_id} ({result.trial.policy}, {outcome})"
    )
    for warning in result.warnings:
        st.warning(f"Warning: {warning}")
    return result


def _log_page(st, study_dir: str, config: StudyConfig, trials: list[Trial]) -> None:
    """Draw the page that logs one trial and shows the status of its task."""
    st.header("Log trial")
    left, right = st.columns(2)
    row = {
        "policy": left.selectbox("Policy", policy_choices(config)),
        "task": right.selectbox("Task", config.tasks),
    }
    # In a form, typed text is sent together with the button click. Enter
    # must not submit: it would log a success by accident.
    with st.form("log_trial", enter_to_submit=False):
        left, right = st.columns(2)
        row["pair_id"] = left.text_input(
            "Pair ID", help="Use the same one for both trials of a pair."
        )
        row["source"] = right.selectbox("Source", SOURCES, index=SOURCES.index("real"))
        row["condition_id"] = left.text_input("Condition ID (optional)")
        row["failure_mode"] = right.text_input("Failure mode (optional)")
        if config.metric == "progress":
            row["progress"] = left.text_input("Progress (0 to 1)")
        left, right = st.columns(2)
        success = left.form_submit_button("✓ Success", width="stretch")
        failure = right.form_submit_button("✗ Failure", width="stretch")

    if success or failure:
        row["success"] = "1" if success else "0"
        if _log_from_form(st, study_dir, row) is not None:
            config, trials, _ = load_verified_study(study_dir)

    st.subheader(f"Status of {row['task']}")
    for status in compute_status(config, trials):
        if status.task == row["task"]:
            _show_status(st, config, status)


def _status_page(st, config: StudyConfig, trials: list[Trial]) -> None:
    """Draw the page with every comparison and one evidence plot."""
    st.header("Status")
    statuses = compute_status(config, trials)
    counts = decision_counts(statuses)
    for column, (name, count) in zip(st.columns(len(counts)), counts.items()):
        column.metric(name, count)
    st.dataframe(status_rows(statuses), hide_index=True)
    for warning in status_warnings(statuses):
        st.warning(f"Warning: {warning}")

    st.subheader("Evidence plot")
    chosen = st.selectbox(
        "Comparison",
        range(len(statuses)),
        format_func=lambda i: f"{statuses[i].policy} on {statuses[i].task}",
    )
    st.image(
        comparison_plot(config, statuses[chosen]),
        caption=format_conclusion(config, statuses[chosen]),
    )


def _trials_page(st, config: StudyConfig, trials: list[Trial]) -> None:
    """Draw the page with the trial table, its filters and the download."""
    st.header("Trials")
    left, right = st.columns(2)
    policy = left.selectbox("Policy", [ALL, *policy_choices(config)])
    task = right.selectbox("Task", [ALL, *config.tasks])
    rows = trial_rows(trials, policy, task)
    st.write(f"{len(rows)} of {len(trials)} trials, newest first")
    st.dataframe(pd.DataFrame(rows, columns=list(FIELDS)), hide_index=True)
    st.download_button(
        "Download these trials as CSV",
        rows_to_csv(rows),
        file_name=f"{config.study_id}-trials.csv",
        mime="text/csv",
    )


def _sidebar(st, config: StudyConfig) -> str:
    """Draw the study settings and return the chosen page."""
    summary = build_method_summary(config)
    side = st.sidebar
    side.title(config.study_id)
    page = side.radio("Page", PAGES)
    side.markdown(f"**Baseline:** {config.baseline}")
    side.markdown(f"**Policies:** {', '.join(config.policies)}")
    side.markdown(f"**Tasks:** {', '.join(config.tasks)}")
    side.markdown(f"**Comparisons (K):** {summary.num_comparisons}")
    side.markdown(
        f"**Error rate per comparison (alpha / K):** {summary.per_comparison_alpha:.4g}"
    )
    return page


def main() -> None:
    """Draw the app for the study folder given as ``--study``."""
    import streamlit as st

    parser = argparse.ArgumentParser(description="evallog dashboard")
    parser.add_argument("--study", default=".", help="The study folder.")
    study_dir = parser.parse_args().study

    st.set_page_config(page_title="evallog", layout="wide")
    try:
        config, trials, _ = load_verified_study(study_dir)
        page = _sidebar(st, config)
        if page == "Log trial":
            _log_page(st, study_dir, config, trials)
        elif page == "Status":
            _status_page(st, config, trials)
        else:
            _trials_page(st, config, trials)
    except StudyError as exc:
        st.error(str(exc))


if __name__ == "__main__":
    main()
