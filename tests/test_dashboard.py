"""Tests for the dashboard helpers, ``evallog dashboard`` and the demo study."""

import importlib.util
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from evallog import cli, dashboard
from evallog.logger import log_trial
from evallog.report.summary import ComparisonStatus
from evallog.schema import FIELDS, Trial
from evallog.status import compute_status
from evallog.study import create_study, load_verified_study

DEMO_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "make_demo_study.py"


@pytest.fixture
def study(tmp_path):
    """Create a study with two policies, two tasks and no trials."""
    folder, _, _ = create_study(tmp_path, "demo", "base", ["p1", "p2"], ["t1", "t2"])
    return folder


@pytest.fixture
def demo():
    """Load scripts/make_demo_study.py as a module."""
    spec = importlib.util.spec_from_file_location("make_demo_study", DEMO_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def open_app(monkeypatch):
    """Return a function that opens the app on a study, without a browser."""
    testing = pytest.importorskip("streamlit.testing.v1")

    def _open(folder):
        monkeypatch.setattr(sys, "argv", ["dashboard.py", "--study", str(folder)])
        return testing.AppTest.from_file(dashboard.__file__, default_timeout=60).run()

    return _open


def make_trial(trial_id, minute, policy="base", task="t1", pair_id=None):
    """Build a trial that finished at the given minute."""
    return Trial(
        trial_id=trial_id,
        study_id="demo",
        source="sim",
        timestamp=datetime(2026, 12, 1, 12, minute, tzinfo=UTC),
        policy=policy,
        task=task,
        success=1,
        pair_id=pair_id,
    )


def widget(items, label):
    """Return the widget whose label starts with ``label``."""
    return next(item for item in items if item.label.startswith(label))


def test_policy_choices_puts_baseline_first(study):
    """The baseline comes before the policies."""
    config, _, _ = load_verified_study(study)
    assert dashboard.policy_choices(config) == ["base", "p1", "p2"]


@pytest.mark.parametrize(
    ("decision", "label"),
    [
        ("new policy is better", "STOP: [+] new policy is better"),
        ("baseline is better", "STOP: [-] baseline is better"),
        ("no meaningful difference", "STOP: [=] no meaningful difference"),
        ("inconclusive", "STOP: [?] inconclusive"),
        ("keep going", "[...] keep going"),
        ("no data", "[0] no data"),
    ],
)
def test_decision_label(decision, label):
    """Every decision has a text label, and settled ones say STOP."""
    assert dashboard.decision_label(ComparisonStatus("p", "t", decision, 5)) == label


@pytest.mark.parametrize(
    ("logged", "expected"),
    [
        ([], ("t1-init_00", "init_00", "base")),
        ([("t1-init_04", "base")], ("t1-init_04", "init_04", "p1")),
        ([("t1-init_04", "p2")], ("t1-init_04", "init_04", "base")),
        (
            [("t1-init_04", "base"), ("t1-init_04", "p1")],
            ("t1-init_04", "init_04", "p2"),
        ),
        (
            [("t1-init_09", p) for p in ("base", "p1", "p2")]
            + [("t1-init_02", p) for p in ("p2", "p1", "base")],
            ("t1-init_10", "init_10", "base"),
        ),
        ([("kitchen-7", "base")], ("kitchen-7", "", "p1")),
        (
            [("kitchen-7", p) for p in ("base", "p1", "p2")],
            ("t1-init_00", "init_00", "base"),
        ),
        ([(None, "base")], ("t1-init_00", "init_00", "base")),
    ],
    ids=[
        "empty task",
        "half-done pair",
        "baseline missing",
        "last policy missing",
        "finished pairs",
        "other pattern, half-done",
        "other pattern, finished",
        "no pair_id",
    ],
)
def test_suggest_next(study, logged, expected):
    """Finish a half-done pair first, then start the next init number."""
    config, _, _ = load_verified_study(study)
    trials = [
        make_trial(f"x{i}", i, policy=policy, pair_id=pair_id)
        for i, (pair_id, policy) in enumerate(logged)
    ]
    trials.append(make_trial("other", 50, task="t2", pair_id="t2-init_30"))
    assert dashboard.suggest_next(trials, config, "t1") == expected


def test_suggest_next_takes_the_latest_half_done_pair(study):
    """An old unfinished pair does not interrupt the one being logged."""
    config, _, _ = load_verified_study(study)
    trials = [
        make_trial("a", 1, pair_id="t1-init_00"),
        make_trial("b", 2, pair_id="t1-init_01"),
    ]
    assert dashboard.suggest_next(trials, config, "t1")[0] == "t1-init_01"


def test_status_rows_and_counts():
    """Rows keep the order and show intervals; counts cover every decision."""
    statuses = [
        ComparisonStatus("p1", "t1", "baseline is better", 26, -0.7384, -0.0141),
        ComparisonStatus("p1", "t2", "keep going", 3, -1.0, 1.0),
        ComparisonStatus("p2", "t1", "no data", 0),
    ]
    rows = dashboard.status_rows(statuses)
    assert rows[0] == {
        "policy": "p1",
        "task": "t1",
        "decision": "STOP: [-] baseline is better",
        "pairs": 26,
        "interval": "[-0.738, -0.014]",
    }
    assert rows[2]["interval"] == "no interval"
    assert dashboard.decision_counts(statuses) == {
        "Stopped": 1,
        "Keep going": 1,
        "No data": 1,
    }


def test_status_warnings_name_the_comparison():
    """Unpaired trials are reported with their policy and task."""
    status = ComparisonStatus("p1", "t1", "no data", 0, unpaired_count=2)
    (warning,) = dashboard.status_warnings([status])
    assert warning.startswith("p1 | t1: 2 unpaired trials")


def test_trial_rows_newest_first_and_filtered():
    """Trials are newest first, ties in reverse file order, and filters apply."""
    trials = [
        make_trial("a", 1),
        make_trial("b", 3, policy="p1"),
        make_trial("c", 2),
        make_trial("d", 2, task="t2"),
    ]

    def ids(**filters):
        return [row["trial_id"] for row in dashboard.trial_rows(trials, **filters)]

    assert ids() == ["b", "d", "c", "a"]
    assert ids(policy="base") == ["d", "c", "a"]
    assert ids(policy="base", task="t1") == ["c", "a"]


def test_rows_to_csv_keeps_the_header():
    """The CSV has the trials.csv header, also when there are no rows."""
    header = ",".join(FIELDS)
    assert dashboard.rows_to_csv([]).splitlines() == [header]
    rows = dashboard.trial_rows([make_trial("a", 1)])
    lines = dashboard.rows_to_csv(rows).splitlines()
    assert lines[0] == header
    assert lines[1].startswith("a,demo,sim,2026-12-01T12:01:00+00:00,base,t1,1,")


def test_comparison_plot_draws_one_comparison_of_many(study):
    """One comparison of a larger study gives a PNG."""
    config, trials, _ = load_verified_study(study)
    png = dashboard.comparison_plot(config, compute_status(config, trials)[-1])
    assert png.startswith(b"\x89PNG")


def test_command_without_streamlit(study, monkeypatch):
    """Without Streamlit the command says what to install and exits 1."""
    monkeypatch.setitem(sys.modules, "streamlit", None)
    result = CliRunner().invoke(cli.main, ["dashboard", "--study", str(study)])
    assert result.exit_code == 1
    assert result.stderr == (
        "Install the dashboard extra: pip install 'evallog[dashboard]'\n"
    )


def test_command_refuses_a_missing_study(tmp_path):
    """A study that does not load is refused before Streamlit starts."""
    args = ["dashboard", "--study", str(tmp_path / "none")]
    result = CliRunner().invoke(cli.main, args)
    assert result.exit_code == 1
    assert "does not exist" in result.stderr


def test_command_runs_streamlit(study, monkeypatch):
    """The command starts Streamlit on dashboard.py with the study folder."""
    calls = []

    def fake_run(command, check):
        calls.append(command)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    result = CliRunner().invoke(cli.main, ["dashboard", "--study", str(study)])
    assert result.exit_code == 0
    assert calls == [
        [sys.executable, "-m", "streamlit", "run", dashboard.__file__]
        + ["--server.address", "localhost", "--", "--study", str(study)]
    ]


def test_demo_study_stops_after_two_more_pairs(demo, tmp_path):
    """The demo says keep going until its second extra pair is logged."""
    folder = demo.make_demo_study(tmp_path, "demo")

    def status():
        config, trials, _ = load_verified_study(folder)
        return compute_status(config, trials)[0]

    assert (status().decision, status().pairs_used) == ("keep going", 24)
    _, to_log = demo.read_demo_rows()
    by_pair = sorted(to_log, key=lambda row: row["pair_id"])
    for row in by_pair[:2]:
        log_trial(folder, {**row, "timestamp": ""})
    assert (status().decision, status().pairs_used) == ("keep going", 25)
    for row in by_pair[2:]:
        log_trial(folder, {**row, "timestamp": ""})
    assert (status().decision, status().stopping_point) == ("baseline is better", 26)


def test_app_pages_render(study, open_app):
    """Every page opens on an empty study without an exception."""
    app = open_app(study)
    assert not app.exception
    for page in dashboard.PAGES:
        widget(app.sidebar.radio, "Page").set_value(page).run()
        assert not app.exception
        assert app.header[0].value == page


def test_app_logs_a_trial_with_its_warning(study, open_app):
    """The Failure button logs success=0 and shows the missing pair_id warning."""
    app = open_app(study)
    widget(app.text_input, "Pair ID").set_value("")
    widget(app.button, "✗").click().run()
    _, trials, _ = load_verified_study(study)
    assert [(t.policy, t.success, t.source) for t in trials] == [("base", 0, "real")]
    assert trials[0].trial_id in app.success[0].value
    assert "pair_id is missing" in app.warning[0].value


def test_app_shows_errors_and_writes_nothing(tmp_path, open_app):
    """An invalid trial shows its errors and adds no row."""
    folder, _, _ = create_study(tmp_path, "s", "b", ["p"], ["t"], metric="progress")
    app = open_app(folder)
    widget(app.button, "✓").click().run()
    assert any("progress is missing" in error.value for error in app.error)
    assert load_verified_study(folder)[1] == []


def test_app_demo_needs_only_four_clicks(demo, tmp_path, open_app):
    """Success, Failure, Success, Failure reaches STOP without typing."""
    folder = demo.make_demo_study(tmp_path, "demo")
    app = open_app(folder)
    for button in "✓✗✓":
        widget(app.button, button).click().run()
        assert not app.exception
        assert "keep going" in app.info[0].value
    widget(app.button, "✗").click().run()
    assert any("STOP" in message.value for message in app.success)
    assert not app.warning
    _, trials, _ = load_verified_study(folder)
    _, to_log = demo.read_demo_rows()
    fields = ("policy", "pair_id", "condition_id")
    assert [
        (*(getattr(t, f) for f in fields), str(t.success)) for t in trials[-4:]
    ] == [
        (*(row[f] for f in fields), row["success"])
        for row in sorted(to_log, key=lambda row: row["pair_id"])
    ]


def test_app_keeps_task_source_and_edits(study, open_app):
    """Task and source survive a log and a page change; edits are logged."""
    app = open_app(study)
    widget(app.selectbox, "Task").set_value("t2").run()
    assert widget(app.text_input, "Pair ID").value == "t2-init_00"
    widget(app.selectbox, "Policy").set_value("p2").run()
    assert widget(app.selectbox, "Policy").value == "p2"
    widget(app.text_input, "Pair ID").set_value("mine")
    widget(app.selectbox, "Source").set_value("sim")
    widget(app.text_input, "Failure mode").set_value("slip")
    widget(app.button, "✗").click().run()
    _, trials, _ = load_verified_study(study)
    assert [(t.policy, t.task, t.pair_id, t.source) for t in trials] == [
        ("p2", "t2", "mine", "sim")
    ]

    for page in ("Log trial", "Status", "Log trial"):
        widget(app.sidebar.radio, "Page").set_value(page).run()
    assert not app.exception
    assert widget(app.selectbox, "Task").value == "t2"
    assert widget(app.selectbox, "Source").value == "sim"
    assert widget(app.selectbox, "Policy").value == "base"
    assert widget(app.text_input, "Pair ID").value == "mine"
    assert widget(app.text_input, "Failure mode").value == ""


def test_app_keeps_the_fields_after_an_error(tmp_path, open_app):
    """A rejected trial leaves the typed values in the form."""
    folder, _, _ = create_study(tmp_path, "s", "b", ["p"], ["t"], metric="progress")
    app = open_app(folder)
    widget(app.text_input, "Pair ID").set_value("mine")
    widget(app.text_input, "Progress").set_value("7")
    widget(app.button, "✓").click().run()
    assert app.error
    assert widget(app.text_input, "Pair ID").value == "mine"
    assert widget(app.text_input, "Progress").value == "7"
