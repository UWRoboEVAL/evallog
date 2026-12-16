"""Tests for checking and logging one trial (evallog.logger, evallog add)."""

import pytest
from click.testing import CliRunner

from evallog.cli import main
from evallog.logger import LogError, log_trial
from evallog.study import create_study


@pytest.fixture
def study(tmp_path):
    folder, _, _ = create_study(
        tmp_path, "demo", "pi05_base", ["pi05_nas50"], ["libero_10_0"]
    )
    return folder


def row(**overrides):
    base = {
        "source": "sim",
        "policy": "pi05_base",
        "task": "libero_10_0",
        "success": "1",
        "pair_id": "p1",
        "condition_id": "init_00",
    }
    return {**base, **overrides}


def test_logs_valid_trial_without_warnings(study):
    """A valid, paired trial is written and has no warnings."""
    result = log_trial(study, row())
    assert result.warnings == ()
    assert result.trial.trial_id in (study / "trials.csv").read_text()


def test_rejects_policy_not_in_study(study):
    """A policy outside the study is rejected, naming the allowed ones."""
    before = (study / "trials.csv").read_bytes()
    with pytest.raises(LogError) as info:
        log_trial(study, row(policy="pi0"))
    expected = (
        "policy 'pi0' is not in this study. Use the baseline pi05_base "
        "or one of the policies: pi05_nas50."
    )
    assert info.value.messages == [expected]
    assert (study / "trials.csv").read_bytes() == before


def test_reports_every_problem_at_once(study):
    """Schema errors and study errors come back together."""
    with pytest.raises(LogError) as info:
        log_trial(study, row(policy="pi0", task="t9", success="yes", progress="1.3"))
    assert len(info.value.messages) == 4


def test_progress_required_when_metric_is_progress(tmp_path):
    """A progress study rejects a trial without progress."""
    folder, _, _ = create_study(tmp_path, "prog", "b", ["p"], ["t"], metric="progress")
    with pytest.raises(LogError, match="progress is missing"):
        log_trial(folder, row(policy="b", task="t"))


def test_warns_on_missing_pair_id(study):
    """A trial without pair_id is saved with a warning."""
    result = log_trial(study, row(pair_id=None))
    assert len(result.warnings) == 1
    assert "pair_id is missing" in result.warnings[0]


def test_warns_on_repeat(study):
    """A second trial of the same policy in a pair is saved with a warning."""
    first = log_trial(study, row())
    result = log_trial(study, row())
    assert len(result.warnings) == 1
    assert "repeat" in result.warnings[0]
    assert first.trial.trial_id in result.warnings[0]


def test_warns_on_mismatched_condition(study):
    """Trials in one pair with different condition_id give a warning."""
    log_trial(study, row())
    result = log_trial(study, row(policy="pi05_nas50", condition_id="init_01"))
    assert len(result.warnings) == 1
    assert "do not match" in result.warnings[0]


def test_mismatch_ignores_same_policy(study):
    """A repeat with another condition warns only as a repeat."""
    log_trial(study, row())
    result = log_trial(study, row(condition_id="init_01"))
    assert len(result.warnings) == 1
    assert "repeat" in result.warnings[0]


def test_add_exit_codes(study):
    """evallog add exits 0 when added, 2 when invalid, 1 for a bad study."""
    runner = CliRunner()
    args = ["--policy", "pi05_base", "--task", "libero_10_0", "--success", "1"]

    added = runner.invoke(main, ["add", str(study), *args, "--pair-id", "p1"])
    assert added.exit_code == 0
    assert added.stdout.startswith("Added trial demo-")

    warned = runner.invoke(main, ["add", str(study), *args])
    assert warned.exit_code == 0
    assert "Warning: pair_id is missing" in warned.stderr

    invalid = runner.invoke(main, ["add", str(study), *args[:4], "--success", "yes"])
    assert invalid.exit_code == 2
    assert "success must be 0 or 1" in invalid.stderr

    missing = runner.invoke(main, ["add", str(study.parent / "none"), *args])
    assert missing.exit_code == 1

    (study / "study.yaml.sha256").write_text("0" * 64 + "\n")
    changed = runner.invoke(main, ["add", str(study), *args])
    assert changed.exit_code == 1
    assert "changed after the study was created" in changed.stderr
