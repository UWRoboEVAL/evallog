"""Tests for evallog.io.roboarena and importing a RoboArena dump."""

import pandas as pd
import pytest
from click.testing import CliRunner

from evallog.cli import main
from evallog.io.roboarena import read_roboarena
from evallog.io.study_import import import_to_study
from evallog.store import load_trials_from_csv
from evallog.study import create_study

# A session file shaped like the ones in the public RoboArena dumps.
SESSION = """\
evaluation_location: berkeley
evaluator_name: someone@example.com
session_creation_timestamp: '2025-10-17T08:40:00.000000Z'
session_completion_timestamp: '{time}'
language_instruction: put the cup in the sink
preference: A
longform_feedback: A put the cup in the sink. B only touched it.
policies:
  B:
    policy_name: {b}
    binary_success: 0
    partial_success: 0.5
    duration: 399
  A:
    policy_name: {a}
    binary_success: 1
    partial_success: 1.0
    duration: 399
"""


def write_session(dump, name, time, a="pi0_droid", b="pi0_fast_droid"):
    """Write one session file into the dump folder."""
    folder = dump / "evaluation_sessions" / name
    folder.mkdir(parents=True)
    text = SESSION.format(time=time, a=a, b=b)
    (folder / "metadata.yaml").write_text(text, encoding="utf-8")


def write_bad_session(dump, text):
    """Write a session file with the given text into the dump folder."""
    folder = dump / "evaluation_sessions" / "bad"
    folder.mkdir(parents=True)
    (folder / "metadata.yaml").write_text(text, encoding="utf-8")


def make_study(tmp_path):
    """Make a study: baseline pi0_droid, policy pi0_fast_droid, task roboarena."""
    folder, _, _ = create_study(
        tmp_path, "arena", "pi0_droid", ["pi0_fast_droid"], ["roboarena"]
    )
    return folder


def test_one_trial_per_policy(tmp_path):
    """Each policy in a session becomes one trial, paired by the session."""
    write_session(tmp_path, "s1", "2025-10-17T08:52:23.273819Z")
    table = read_roboarena(tmp_path, "roboarena")
    assert table.to_dict("records") == [
        {
            "source": "roboarena",
            "policy": "pi0_droid",
            "task": "roboarena",
            "success": "1",
            "progress": "1.0",
            "pair_id": "s1",
            "evaluator": "berkeley",
            "timestamp": "2025-10-17T08:52:23.273819Z",
        },
        {
            "source": "roboarena",
            "policy": "pi0_fast_droid",
            "task": "roboarena",
            "success": "0",
            "progress": "0.5",
            "pair_id": "s1",
            "evaluator": "berkeley",
            "timestamp": "2025-10-17T08:52:23.273819Z",
        },
    ]


def test_email_is_not_copied(tmp_path):
    """The evaluator's email address is not in the trials."""
    write_session(tmp_path, "s1", "2025-10-17T08:52:23.273819Z")
    table = read_roboarena(tmp_path, "roboarena")
    assert "example.com" not in table.to_csv()


def test_oldest_session_first(tmp_path):
    """Sessions are ordered by the time they were completed."""
    write_session(tmp_path, "a_late", "2025-10-18T09:00:00.000000Z")
    write_session(tmp_path, "b_early", "2025-10-17T09:00:00.000000Z")
    table = read_roboarena(tmp_path, "roboarena")
    assert table["pair_id"].tolist() == ["b_early", "b_early", "a_late", "a_late"]


def test_empty_folder(tmp_path):
    """A folder without session files is refused."""
    with pytest.raises(ValueError, match="No RoboArena trials"):
        read_roboarena(tmp_path, "roboarena")


def test_missing_field_is_empty(tmp_path):
    """A field that a session does not have becomes empty text."""
    write_bad_session(tmp_path, "policies:\n  A:\n    policy_name: pi0_droid\n")
    table = read_roboarena(tmp_path, "roboarena")
    assert table.loc[0, "policy"] == "pi0_droid"
    assert table.loc[0, "success"] == ""
    assert table.loc[0, "evaluator"] == ""


@pytest.mark.parametrize(
    "text",
    [
        "policies: [",
        "",
        "evaluation_location: berkeley\n",
        "policies:\n  A: pi0_droid\n",
    ],
)
def test_bad_session_file(tmp_path, text):
    """A session file that cannot be read as trials is refused."""
    write_bad_session(tmp_path, text)
    with pytest.raises(ValueError, match="not a valid RoboArena session file"):
        read_roboarena(tmp_path, "roboarena")


def test_import_to_study(tmp_path):
    """Trials of policies in the study are added; the others are rejected."""
    study = make_study(tmp_path)
    dump = tmp_path / "dump"
    write_session(dump, "s1", "2025-10-17T09:00:00.000000Z")
    write_session(dump, "s2", "2025-10-18T09:00:00.000000Z", b="paligemma_droid")

    counts = import_to_study(dump, study, file_format="roboarena", task="roboarena")

    assert (counts.imported, counts.rejected) == (3, 1)
    assert counts.rejected_file == tmp_path / "dump.rejected.csv"
    rejected = pd.read_csv(counts.rejected_file, dtype=str)
    reason = rejected.loc[0, "reason"]
    assert reason.startswith("policy 'paligemma_droid' is not in this study")
    trials = load_trials_from_csv(study / "trials.csv")
    assert [trial.pair_id for trial in trials] == ["s1", "s1", "s2"]


def test_import_current_folder(tmp_path, monkeypatch):
    """A dump given as "." is imported, with the rejected file next to it."""
    study = make_study(tmp_path)
    dump = tmp_path / "dump"
    write_session(dump, "s1", "2025-10-17T09:00:00.000000Z", b="paligemma_droid")
    monkeypatch.chdir(dump)

    counts = import_to_study(".", study, file_format="roboarena", task="roboarena")

    assert (counts.imported, counts.rejected) == (1, 1)
    assert counts.rejected_file == tmp_path / "dump.rejected.csv"
    assert (study / "imports.txt").read_text(encoding="utf-8").endswith("  dump\n")


def test_import_needs_a_task(tmp_path):
    """A RoboArena import without a task name is refused."""
    study = make_study(tmp_path)
    write_session(tmp_path / "dump", "s1", "2025-10-17T09:00:00.000000Z")
    with pytest.raises(ValueError, match="task name"):
        import_to_study(tmp_path / "dump", study, file_format="roboarena")


def test_same_dump_twice(tmp_path):
    """The same dump cannot be imported twice."""
    study = make_study(tmp_path)
    dump = tmp_path / "dump"
    write_session(dump, "s1", "2025-10-17T09:00:00.000000Z")
    import_to_study(dump, study, file_format="roboarena", task="roboarena")
    with pytest.raises(ValueError, match="already imported"):
        import_to_study(dump, study, file_format="roboarena", task="roboarena")


def test_command(tmp_path):
    """The command imports a dump with --format roboarena and --task NAME."""
    study = make_study(tmp_path)
    dump = tmp_path / "dump"
    write_session(dump, "s1", "2025-10-17T09:00:00.000000Z")
    args = [str(dump), "--format", "roboarena", "--task", "roboarena"]
    result = CliRunner().invoke(main, ["import", *args, "--study", str(study)])
    assert result.exit_code == 0
    assert "Imported: 2" in result.output
