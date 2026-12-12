"""Tests for evallog.io.study_import and the evallog import command."""

import shutil
from pathlib import Path

import pandas as pd
import pytest
from click.testing import CliRunner

from evallog.cli import main
from evallog.io.study_import import import_to_study
from evallog.store import CsvTrialStore, StoreError, load_trials_from_csv
from evallog.study import StudyError, create_study

DATA = Path(__file__).parent.parent / "data"
HEADER = "source,policy,task,success\n"
ID_HEADER = "trial_id,source,policy,task,success\n"


def make_study(tmp_path):
    """Make a study: baseline pi05_base, policy pi05_nas50, tasks t1 and t2."""
    folder, _, _ = create_study(
        tmp_path, "s", "pi05_base", ["pi05_nas50"], ["t1", "t2"]
    )
    return folder


def write_csv(tmp_path, rows, header=HEADER):
    """Write the header and rows to trials_in.csv; return the path."""
    path = tmp_path / "trials_in.csv"
    path.write_text(header + rows, encoding="utf-8")
    return path


def read_trials(study):
    """Return the trials in the study, in file order."""
    return load_trials_from_csv(study / "trials.csv")


def refuse_rows(self, rows):
    """Stand in for CsvTrialStore.append_many when a write fails.

    It replaces a method in the test, so it takes self.
    """
    raise StoreError(["the disk is full"])


def run_import(*args):
    """Run ``evallog import`` with the arguments; return the result."""
    return CliRunner().invoke(main, ["import"] + [str(arg) for arg in args])


def test_adds_valid_rows_in_order(tmp_path):
    """Valid rows are added to the study in file order."""
    study = make_study(tmp_path)
    path = write_csv(tmp_path, "sim,pi05_base,t1,1\nsim,pi05_nas50,t2,0\n")
    counts = import_to_study(path, study)
    assert (counts.imported, counts.rejected, counts.rejected_file) == (2, 0, None)
    trials = read_trials(study)
    assert [trial.policy for trial in trials] == ["pi05_base", "pi05_nas50"]
    assert [trial.study_id for trial in trials] == ["s", "s"]


@pytest.mark.parametrize(
    "row, reason",
    [
        ("sim,pi05_base,t1,yes", "success must be 0 or 1"),
        ("sim,pi0,t1,1", "policy 'pi0' is not in this study"),
        ("sim,pi05_base,t9,1", "task 't9' is not in this study"),
    ],
)
def test_rejects_bad_row(tmp_path, row, reason):
    """A bad row is saved with its reason, and the good row is still added."""
    study = make_study(tmp_path)
    path = write_csv(tmp_path, "sim,pi05_base,t1,1\n" + row + "\n")
    counts = import_to_study(path, study)
    assert (counts.imported, counts.rejected) == (1, 1)
    assert counts.rejected_file == tmp_path / "trials_in.rejected.csv"
    rejected = pd.read_csv(counts.rejected_file, dtype=str)
    assert rejected.loc[0, "reason"].startswith(reason)


@pytest.mark.parametrize(
    "text, renames, message",
    [
        ("", None, "The file is empty"),
        ("source,policy,task,success\n", None, "The file is empty"),
        (
            "source,policy,task,success,result\nsim,pi05_base,t1,1,0\n",
            {"result": "success"},
            "These columns appear twice: success",
        ),
    ],
)
def test_refuses_bad_file(tmp_path, text, renames, message):
    """An empty file, or a file with a column twice, adds nothing."""
    study = make_study(tmp_path)
    path = tmp_path / "trials_in.csv"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        import_to_study(path, study, renames=renames)
    assert read_trials(study) == []


def test_unknown_format(tmp_path):
    """A format other than csv or roboarena is refused."""
    study = make_study(tmp_path)
    path = write_csv(tmp_path, "sim,pi05_base,t1,1\n")
    with pytest.raises(ValueError, match="The format must be csv or roboarena"):
        import_to_study(path, study, file_format="xlsx")


def test_progress_study_needs_progress(tmp_path):
    """In a study that compares progress, a row without progress is rejected."""
    folder, _, _ = create_study(
        tmp_path, "p", "pi05_base", ["pi05_nas50"], ["t1"], metric="progress"
    )
    rows = "sim,pi05_base,t1,1,0.5\nsim,pi05_nas50,t1,0,\n"
    path = write_csv(tmp_path, rows, header="source,policy,task,success,progress\n")
    counts = import_to_study(path, folder)
    assert (counts.imported, counts.rejected) == (1, 1)
    rejected = pd.read_csv(counts.rejected_file, dtype=str)
    assert rejected.loc[0, "reason"].startswith("progress is missing")


def test_progress_study_still_needs_success(tmp_path):
    """A file without a success column is refused, even in a progress study."""
    folder, _, _ = create_study(
        tmp_path, "p", "pi05_base", ["pi05_nas50"], ["t1"], metric="progress"
    )
    path = write_csv(
        tmp_path, "sim,pi05_base,t1,0.5\n", header="source,policy,task,progress\n"
    )
    with pytest.raises(ValueError, match="The file is missing: success"):
        import_to_study(path, folder)
    assert read_trials(folder) == []


def test_aliases(tmp_path):
    """An alias is replaced before the policy is checked against the study."""
    study = make_study(tmp_path)
    path = write_csv(tmp_path, "sim,pi0.5,t1,1\n")
    counts = import_to_study(path, study, aliases={"pi0.5": "pi05_base"})
    assert counts.imported == 1
    assert read_trials(study)[0].policy == "pi05_base"


def test_same_file_twice(tmp_path):
    """The same file cannot be imported twice, even under another name."""
    study = make_study(tmp_path)
    path = write_csv(tmp_path, "sim,pi05_base,t1,1\n")
    import_to_study(path, study)
    copy = shutil.copy(path, tmp_path / "copy.csv")
    with pytest.raises(ValueError, match="already imported"):
        import_to_study(path, study)
    with pytest.raises(ValueError, match="already imported"):
        import_to_study(copy, study)
    assert len(read_trials(study)) == 1


def test_no_valid_rows_can_be_imported_again(tmp_path):
    """A file whose rows were all rejected can be imported again."""
    study = make_study(tmp_path)
    path = write_csv(tmp_path, "sim,pi0.5,t1,1\n")
    assert import_to_study(path, study).imported == 0
    counts = import_to_study(path, study, aliases={"pi0.5": "pi05_base"})
    assert counts.imported == 1


def test_changed_study(tmp_path):
    """A study whose settings changed after it was created is refused."""
    study = make_study(tmp_path)
    settings = study / "study.yaml"
    settings.write_text(settings.read_text().replace("alpha: 0.05", "alpha: 0.1"))
    path = write_csv(tmp_path, "sim,pi05_base,t1,1\n")
    with pytest.raises(StudyError, match="changed"):
        import_to_study(path, study)


def test_used_trial_id_rejects_only_that_row(tmp_path):
    """A trial_id already in the study or in an earlier row is rejected."""
    study = make_study(tmp_path)
    first = write_csv(tmp_path, "x1,sim,pi05_base,t1,1\n", header=ID_HEADER)
    import_to_study(first, study)

    rows = "x1,sim,pi05_base,t2,1\nx2,sim,pi05_base,t1,0\nx2,sim,pi05_base,t2,0\n"
    path = tmp_path / "more.csv"
    path.write_text(ID_HEADER + rows, encoding="utf-8")
    counts = import_to_study(path, study)

    assert (counts.imported, counts.rejected) == (1, 2)
    reasons = pd.read_csv(counts.rejected_file, dtype=str)["reason"].tolist()
    assert reasons == [
        "trial_id 'x1' is already in the study or an earlier row",
        "trial_id 'x2' is already in the study or an earlier row",
    ]
    assert [trial.trial_id for trial in read_trials(study)] == ["x1", "x2"]


def test_write_failure_adds_nothing(tmp_path, monkeypatch):
    """If TrialStore cannot write the rows, nothing is added or remembered."""
    study = make_study(tmp_path)
    path = write_csv(tmp_path, "sim,pi05_base,t1,1\n")
    monkeypatch.setattr(CsvTrialStore, "append_many", refuse_rows)
    with pytest.raises(StoreError):
        import_to_study(path, study)
    assert read_trials(study) == []
    assert not (study / "imports.txt").exists()


def test_real_libero_file(tmp_path):
    """All 1,500 LIBERO trials are imported, in file order."""
    tasks = [f"libero_10_{number}" for number in range(10)]
    study, _, _ = create_study(
        tmp_path, "libero", "pi05_base", ["pi05_nas50", "pi05_noise015"], tasks
    )
    path = shutil.copy(DATA / "libero_full_trials.csv", tmp_path)
    counts = import_to_study(path, study)
    assert (counts.imported, counts.rejected) == (1500, 0)
    expected = pd.read_csv(path, dtype=str)["trial_id"].tolist()
    assert [trial.trial_id for trial in read_trials(study)] == expected


def test_command_prints_counts(tmp_path):
    """The command prints the counts and exits with 0."""
    study = make_study(tmp_path)
    path = write_csv(tmp_path, "sim,pi05_base,t1,1\nsim,pi0,t1,1\n")
    result = run_import(path, "--study", study)
    assert result.exit_code == 0
    assert "Imported: 1" in result.output
    assert "Rejected: 1" in result.output


def test_command_aliases(tmp_path):
    """--aliases reads an alias file."""
    study = make_study(tmp_path)
    aliases = tmp_path / "aliases.csv"
    aliases.write_text("alias,name\npi0.5,pi05_base\n", encoding="utf-8")
    path = write_csv(tmp_path, "sim,pi0.5,t1,1\n")
    result = run_import(path, "--study", study, "--aliases", aliases)
    assert result.exit_code == 0
    assert "Imported: 1" in result.output


@pytest.mark.parametrize(
    "text, message",
    [
        ("", "The alias file is empty"),
        ("alias,standard\npi0.5,pi05_base\n", "The alias file is missing: name"),
    ],
)
def test_command_bad_alias_file(tmp_path, text, message):
    """A bad alias file adds nothing and exits with 1."""
    study = make_study(tmp_path)
    aliases = tmp_path / "aliases.csv"
    aliases.write_text(text, encoding="utf-8")
    path = write_csv(tmp_path, "sim,pi0.5,t1,1\n")
    result = run_import(path, "--study", study, "--aliases", aliases)
    assert result.exit_code == 1
    assert message in result.output
    assert read_trials(study) == []


def test_command_rename(tmp_path):
    """--rename renames a column before the rows are checked."""
    study = make_study(tmp_path)
    header = "source,policy,task,result\n"
    path = write_csv(tmp_path, "sim,pi05_base,t1,1\n", header=header)
    result = run_import(path, "--study", study, "--rename", "result=success")
    assert result.exit_code == 0
    assert "Imported: 1" in result.output


def test_command_bad_rename(tmp_path):
    """A --rename without = is a usage error, with exit code 2."""
    study = make_study(tmp_path)
    path = write_csv(tmp_path, "sim,pi05_base,t1,1\n")
    result = run_import(path, "--study", study, "--rename", "result")
    assert result.exit_code == 2


def test_command_second_import(tmp_path):
    """Importing the same file again exits with 1 and says why."""
    study = make_study(tmp_path)
    path = write_csv(tmp_path, "sim,pi05_base,t1,1\n")
    assert run_import(path, "--study", study).exit_code == 0
    result = run_import(path, "--study", study)
    assert result.exit_code == 1
    assert "already imported" in result.output
    assert "Nothing was added." in result.output
