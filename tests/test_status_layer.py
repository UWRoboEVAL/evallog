"""Tests that the status types live below the report package.

``ComparisonStatus`` and the functions that build and describe it used to
live in ``evallog.report.summary``. They moved to ``evallog.status`` so that
the status module no longer imports the report package: ``import
evallog.status`` now loads neither ``evallog.report`` nor matplotlib. (The
``evallog`` command still loads both, because ``cli.py`` imports the report
package for its other commands.) ``evallog.report.summary`` still exports each
of them, as the same object.
"""

import importlib
import subprocess
import sys

import pytest

MOVED_TO_STATUS = (
    "ComparisonStatus",
    "MethodSummary",
    "format_alpha_percent",
    "format_conclusion",
    "status_from_trajectory",
    "status_from_replay",
    "build_method_summary",
)
# The public names of evallog.report.summary before the move.
SUMMARY_PUBLIC = (
    *MOVED_TO_STATUS,
    "ComparisonRow",
    "FailureModeSummary",
    "PolicyFailureCounts",
    "PolicyOverview",
    "ReportData",
    "build_report_data",
    "summarize_failure_modes",
    "OPEN_DECISIONS",
)


@pytest.mark.parametrize("name", MOVED_TO_STATUS)
def test_summary_exports_the_status_object(name):
    status = importlib.import_module("evallog.status")
    summary = importlib.import_module("evallog.report.summary")
    assert getattr(summary, name) is getattr(status, name)
    assert getattr(status, name).__module__ == "evallog.status"


def test_open_decisions_is_defined_in_model():
    from evallog import model, status
    from evallog.report import summary

    assert model.OPEN_DECISIONS == {model.DECISION_KEEP_GOING, model.DECISION_NO_DATA}
    assert status.OPEN_DECISIONS is model.OPEN_DECISIONS
    assert summary.OPEN_DECISIONS is model.OPEN_DECISIONS


@pytest.mark.parametrize("name", SUMMARY_PUBLIC)
def test_summary_all_lists_public_name(name):
    summary = importlib.import_module("evallog.report.summary")
    assert name in summary.__all__
    assert hasattr(summary, name)


def test_importing_status_does_not_load_the_report_package():
    code = (
        "import sys, evallog.status; "
        "print(sorted(m for m in sys.modules "
        "if m == 'matplotlib' or m.startswith('evallog.report')))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "[]"


@pytest.mark.parametrize(
    ("lower", "upper", "kwargs", "expected"),
    [
        (-0.1, 0.2, {}, "[-0.100, +0.200]"),
        (0.0, 0.0, {}, "[+0.000, +0.000]"),
        (None, None, {}, "no interval"),
        (None, 0.2, {}, "no interval"),
        (-0.1, None, {}, "no interval"),
        (None, None, {"missing": "—"}, "—"),
        (None, None, {"missing": ""}, ""),
        (-0.1, 0.2, {"missing": "—"}, "[-0.100, +0.200]"),
    ],
)
def test_format_interval(lower, upper, kwargs, expected):
    from evallog.status import format_interval

    assert format_interval(lower, upper, **kwargs) == expected


def test_comparison_warnings_reports_unpaired_and_duplicate_trials():
    from evallog.model import DECISION_KEEP_GOING
    from evallog.status import ComparisonStatus, comparison_warnings

    quiet = ComparisonStatus("p", "t", DECISION_KEEP_GOING, 3, -0.5, 0.5)
    noisy = ComparisonStatus(
        "p", "t", DECISION_KEEP_GOING, 3, -0.5, 0.5, unpaired_count=2, duplicate_count=1
    )
    assert comparison_warnings(quiet) == []
    unpaired, duplicate = comparison_warnings(noisy)
    assert unpaired.startswith("2 unpaired trials")
    assert duplicate.startswith("1 duplicate trial not used")


def test_decision_styles_has_a_public_name():
    from evallog.report import plots

    assert plots.DECISION_STYLES is plots._DECISION_STYLES


def test_report_table_interval_cell_is_unchanged():
    """The HTML table shows an em dash for a missing interval."""
    from evallog.report.export import _format_interval_cell
    from evallog.report.summary import ComparisonRow

    def row(lower, upper):
        return ComparisonRow(
            study_id="s",
            baseline="b",
            policy="p",
            task="t",
            metric="success",
            decision="keep going",
            status_kind="open",
            pairs_used=0,
            stopping_point=None,
            lower=lower,
            upper=upper,
            unpaired_count=0,
            duplicate_count=0,
            conclusion="",
        )

    assert _format_interval_cell(row(None, None)) == "—"
    assert _format_interval_cell(row(0.1, 0.2)) == "[+0.100, +0.200]"


def test_conclusion_interval_text_is_unchanged():
    """A conclusion names the interval only when there is one."""
    from evallog.model import DECISION_NEW_BETTER
    from evallog.report.summary import ComparisonStatus, format_conclusion
    from evallog.study import StudyConfig

    config = StudyConfig(
        study_id="s",
        baseline="b",
        policies=("p",),
        tasks=("t",),
        metric="success",
        alpha=0.05,
        delta=0.1,
        max_trials=10,
        correction="fwer",
    )
    with_interval = ComparisonStatus("p", "t", DECISION_NEW_BETTER, 5, 0.1, 0.2)
    without = ComparisonStatus("p", "t", DECISION_NEW_BETTER, 5)
    assert format_conclusion(config, with_interval).endswith(
        "(5 pairs; interval [+0.100, +0.200])."
    )
    assert format_conclusion(config, without).endswith("(5 pairs).")
