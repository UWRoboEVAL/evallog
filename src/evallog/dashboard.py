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
import re
from collections.abc import Sequence
from dataclasses import replace

import pandas as pd

from evallog.logger import LogError, log_trial
from evallog.replay import (
    DECISION_KEEP_GOING,
    DECISION_NO_DATA,
    order_trials_chronologically,
)
from evallog.report.plots import DECISION_STYLES, render_evidence_plot_png
from evallog.report.summary import (
    OPEN_DECISIONS,
    ComparisonStatus,
    build_method_summary,
    format_conclusion,
)
from evallog.schema import FIELDS, SOURCES, Trial
from evallog.status import comparison_warnings, compute_status
from evallog.status import format_interval as format_bounds
from evallog.store import StoreError, trial_to_row
from evallog.study import StudyConfig, StudyError, load_verified_study

ALL = "All"
PAGES = ("Log trial", "Status", "Trials")
FORM_FIELDS = (
    "policy",
    "task",
    "pair_id",
    "source",
    "condition_id",
    "failure_mode",
    "progress",
)
_INIT = re.compile(r"init_([0-9]+)")


def policy_choices(config: StudyConfig) -> list[str]:
    """Return the policies to choose from, the baseline first.

    Args:
        config: The settings of the study.

    Returns:
        The baseline, then the policies in study order.
    """
    return [config.baseline, *config.policies]


def _init_match(pair_id: str) -> re.Match[str] | None:
    """Match the part after the last ``-`` if it looks like ``init_07``.

    Args:
        pair_id: A pair ID, such as ``libero_10_8-init_07``.

    Returns:
        The match, whose group 1 is the number, or None.
    """
    return _INIT.fullmatch(pair_id.rpartition("-")[2])


def suggest_next(
    trials: Sequence[Trial], config: StudyConfig, task: str
) -> tuple[str, str, str]:
    """Suggest the next trial to log as ``(pair_id, condition_id, policy)``.

    This only fills in the form; ``log_trial`` still checks what is logged.

    * If a pair on this task misses a policy, suggest that pair and its
      first missing policy, the baseline first. With several such pairs,
      take the one logged to most recently.
    * Otherwise suggest the baseline on a new pair, ``<task>-init_NN``, one
      above the highest init number in the pair IDs of this task.

    ``condition_id`` is the ``init_NN`` part of the pair ID, or empty.

    Args:
        trials: The trials of the study, in file order.
        config: The settings of the study.
        task: The task to log next.

    Returns:
        ``(pair_id, condition_id, policy)``.
    """
    policies = policy_choices(config)
    done: dict[str, set[str]] = {}
    for trial in trials:
        if trial.task == task and trial.pair_id is not None:
            # Put the pair last, so the order is that of the latest trial.
            done[trial.pair_id] = done.pop(trial.pair_id, set()) | {trial.policy}

    for pair_id, seen in reversed(done.items()):
        missing = [policy for policy in policies if policy not in seen]
        if missing:
            match = _init_match(pair_id)
            return pair_id, match.group() if match else "", missing[0]

    used = [int(match.group(1)) for pair in done if (match := _init_match(pair))]
    condition_id = f"init_{max(used, default=-1) + 1:02d}"
    return f"{task}-{condition_id}", condition_id, config.baseline


def is_stopped(status: ComparisonStatus) -> bool:
    """Return True if the comparison is settled, as ``evallog status`` says.

    Args:
        status: The status of one comparison.

    Returns:
        False for "keep going" and "no data"; True otherwise.
    """
    return status.decision not in OPEN_DECISIONS


def decision_label(status: ComparisonStatus) -> str:
    """Return the decision as text, such as ``STOP: [-] baseline is better``.

    The ``[-]`` prefixes are the ones used in the evidence plots, so the
    meaning never depends on color alone (REP-10).

    Args:
        status: The status of one comparison.

    Returns:
        The label; a settled decision starts with ``STOP:``.
    """
    label = f"{DECISION_STYLES[status.decision].prefix} {status.decision}"
    return f"STOP: {label}" if is_stopped(status) else label


def format_interval(status: ComparisonStatus) -> str:
    """Return the interval as ``evallog status`` prints it.

    Args:
        status: The status of one comparison.

    Returns:
        Text such as ``[-0.100, +0.200]``, or ``no interval``.
    """
    return format_bounds(status.lower, status.upper)


def status_rows(statuses: Sequence[ComparisonStatus]) -> list[dict[str, object]]:
    """Return one table row per comparison, in study order.

    Args:
        statuses: The statuses from ``compute_status``.

    Returns:
        Rows with the keys policy, task, decision, pairs and interval.
    """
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
    """Count the stopped, keep going and no data comparisons.

    Args:
        statuses: The statuses from ``compute_status``.

    Returns:
        The counts under ``Stopped``, ``Keep going`` and ``No data``.
    """
    decisions = [status.decision for status in statuses]
    return {
        "Stopped": sum(is_stopped(status) for status in statuses),
        "Keep going": decisions.count(DECISION_KEEP_GOING),
        "No data": decisions.count(DECISION_NO_DATA),
    }


def status_warnings(statuses: Sequence[ComparisonStatus]) -> list[str]:
    """Return the warnings that ``evallog status`` prints, one string each.

    Args:
        statuses: The statuses from ``compute_status``.

    Returns:
        The warnings, each starting with its policy and task.
    """
    return [
        f"{status.policy} | {status.task}: {message}"
        for status in statuses
        for message in comparison_warnings(status)
    ]


def trial_rows(
    trials: Sequence[Trial], policy: str = ALL, task: str = ALL
) -> list[dict[str, str]]:
    """Return the trials as ``trials.csv`` rows, newest first.

    Trials with the same time are in reverse file order. ``ALL`` turns a
    filter off.

    Args:
        trials: The trials of the study, in file order.
        policy: Keep only this policy, or ``ALL``.
        task: Keep only this task, or ``ALL``.

    Returns:
        One dict per trial, with the columns of ``trials.csv``.
    """
    return [
        trial_to_row(trial)
        for trial in reversed(order_trials_chronologically(trials))
        if policy in (ALL, trial.policy) and task in (ALL, trial.task)
    ]


def rows_to_csv(rows: Sequence[dict[str, str]]) -> str:
    """Return rows as CSV text with the ``trials.csv`` header.

    Args:
        rows: The rows from ``trial_rows``.

    Returns:
        The CSV text; only the header if there are no rows.
    """
    return pd.DataFrame(rows, columns=list(FIELDS)).to_csv(index=False)


def comparison_plot(config: StudyConfig, status: ComparisonStatus) -> bytes:
    """Return a PNG of the evidence plot of one comparison.

    ``report.plots`` draws one panel per comparison of the settings it
    gets, so it gets settings with only this comparison. They are used only
    for drawing; the interval and the decision come from ``status``.

    Args:
        config: The settings of the study.
        status: The status of the comparison to draw.

    Returns:
        The bytes of the PNG image.
    """
    only_this = replace(config, policies=(status.policy,), tasks=(status.task,))
    return render_evidence_plot_png(only_this, [status])


def _show_status(st, config: StudyConfig, status: ComparisonStatus) -> None:
    """Draw the status of one comparison; a STOP gets a large heading.

    Args:
        st: The streamlit module.
        config: The settings of the study.
        status: The status to draw.

    Side effects:
        Draws on the page.
    """
    title = f"{status.policy} vs {config.baseline} on {status.task}"
    details = f"{status.pairs_used} pairs used, interval {format_interval(status)}"
    conclusion = format_conclusion(config, status)
    if is_stopped(status):
        st.success(
            f"## {decision_label(status)}\n\n**{title}**: {details}\n\n{conclusion}"
        )
    else:
        st.info(f"**{decision_label(status)}**\n\n**{title}**: {details}")


def _log_clicked(st, study_dir: str, success: bool) -> None:
    """Log the trial in the form; keep the messages for the page to show.

    Streamlit calls this on a button click, before it draws the page again.
    After a successful log the form is filled in for the next trial. After
    an error the fields stay as they are, so the user can fix them.

    Args:
        st: The streamlit module.
        study_dir: The study folder.
        success: True for the Success button, False for Failure.

    Side effects:
        Writes one trial to the study if it is valid, and changes the session
        state.
    """
    state = st.session_state
    state["last_source"] = state["source"]
    row = {field: state[field] for field in FORM_FIELDS if field in state}
    row["success"] = "1" if success else "0"
    try:
        result = log_trial(study_dir, row)
    except LogError as exc:
        messages = ["The trial was not added.", *exc.messages]
        state["messages"] = [("error", message) for message in messages]
        return
    except (StudyError, StoreError, OSError) as exc:
        state["messages"] = [("error", f"The trial was not added. {exc}")]
        return
    trial = result.trial
    outcome = "success" if trial.success else "failure"
    added = f"Added trial {trial.trial_id} ({trial.policy}, {outcome})"
    state["messages"] = [
        ("success", added),
        *(("warning", f"Warning: {warning}") for warning in result.warnings),
    ]
    state["failure_mode"] = ""
    if "progress" in state:
        state["progress"] = ""
    state["prefill"] = True


def _task_changed(st) -> None:
    """Remember the chosen task and ask for a new suggestion.

    Args:
        st: The streamlit module.

    Side effects:
        Changes the session state.
    """
    st.session_state["last_task"] = st.session_state["task"]
    st.session_state["prefill"] = True


def _prepare_form(st, config: StudyConfig, trials: list[Trial]) -> None:
    """Fill in the form when the page opens, the task changes or a trial is logged.

    Streamlit forgets the fields of a page that is not shown, so the last
    task and source are also kept under their own names.

    Args:
        st: The streamlit module.
        config: The settings of the study.
        trials: The trials of the study, in file order.

    Side effects:
        Sets the form fields in the session state.
    """
    state = st.session_state
    page_opened = "pair_id" not in state
    if page_opened:
        state["task"] = state.get("last_task", config.tasks[0])
        state["source"] = state.get("last_source", "real")
    if state.pop("prefill", False) or page_opened:
        state["pair_id"], state["condition_id"], state["policy"] = suggest_next(
            trials, config, state["task"]
        )


def _log_page(st, study_dir: str, config: StudyConfig, trials: list[Trial]) -> None:
    """Draw the page that logs one trial and shows the status of its task.

    Args:
        st: The streamlit module.
        study_dir: The study folder.
        config: The settings of the study.
        trials: The trials of the study, in file order.

    Side effects:
        Draws on the page and clears the messages it has shown.
    """
    st.header("Log trial")
    _prepare_form(st, config, trials)
    left, right = st.columns(2)
    left.selectbox("Policy", policy_choices(config), key="policy")
    task = right.selectbox(
        "Task", config.tasks, key="task", on_change=_task_changed, args=(st,)
    )
    # In a form, typed text is sent together with the button click. Enter
    # must not submit: it would log a success by accident.
    with st.form("log_trial", enter_to_submit=False):
        left, right = st.columns(2)
        left.text_input(
            "Pair ID", key="pair_id", help="Use the same one for both trials of a pair."
        )
        right.selectbox("Source", SOURCES, key="source")
        left.text_input("Condition ID (optional)", key="condition_id")
        right.text_input("Failure mode (optional)", key="failure_mode")
        if config.metric == "progress":
            left.text_input("Progress (0 to 1)", key="progress")
        for column, label, success in zip(
            st.columns(2), ("✓ Success", "✗ Failure"), (True, False), strict=True
        ):
            column.form_submit_button(
                label,
                width="stretch",
                on_click=_log_clicked,
                args=(st, study_dir, success),
            )

    for kind, message in st.session_state.pop("messages", []):
        getattr(st, kind)(message)

    st.subheader(f"Status of {task}")
    for status in compute_status(config, trials):
        if status.task == task:
            _show_status(st, config, status)


def _status_page(st, config: StudyConfig, trials: list[Trial]) -> None:
    """Draw the page with every comparison and one evidence plot.

    Args:
        st: The streamlit module.
        config: The settings of the study.
        trials: The trials of the study.

    Side effects:
        Draws on the page.
    """
    st.header("Status")
    statuses = compute_status(config, trials)
    counts = decision_counts(statuses)
    for column, (name, count) in zip(
        st.columns(len(counts)), counts.items(), strict=True
    ):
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
    """Draw the page with the trial table, its filters and the download.

    Args:
        st: The streamlit module.
        config: The settings of the study.
        trials: The trials of the study, in file order.

    Side effects:
        Draws on the page.
    """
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
    """Draw the study settings and return the chosen page.

    Args:
        st: The streamlit module.
        config: The settings of the study.

    Returns:
        The chosen page, one of ``PAGES``.

    Side effects:
        Draws in the sidebar.
    """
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
    """Draw the app for the study folder given as ``--study``.

    Streamlit runs this again after every click. A study that cannot be loaded
    is shown as an error on the page.

    Side effects:
        Reads the command line and draws the page.
    """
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
