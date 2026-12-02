"""Tests for evallog.io.csv_import."""

from pathlib import Path

import pandas as pd
import pytest

from evallog.io.csv_import import import_csv

LIBERO = Path(__file__).parent.parent / "data" / "libero_full_trials.csv"


def write_csv(tmp_path, text):
    path = tmp_path / "trials.csv"
    path.write_text(text)
    return path


def test_libero_file():
    result = import_csv(LIBERO)
    assert len(result.valid) == 1500
    assert len(result.rejected) == 0


def test_keeps_file_order():
    result = import_csv(LIBERO)
    in_file = pd.read_csv(LIBERO, dtype=str)["trial_id"]
    assert list(result.valid["trial_id"]) == list(in_file)


def test_rejecting_failures_leaves_successes_in_order():
    in_file = pd.read_csv(LIBERO, dtype=str)
    successes = in_file[in_file["success"] == "1"]["trial_id"]
    failures = in_file[in_file["success"] == "0"]["trial_id"]

    def reject_failures(row):
        return "failed" if row["success"] == "0" else None

    result = import_csv(LIBERO, check_row=reject_failures)
    assert list(result.valid["trial_id"]) == list(successes)
    assert list(result.rejected["trial_id"]) == list(failures)


def test_empty_file(tmp_path):
    path = write_csv(tmp_path, "")
    with pytest.raises(ValueError, match="empty"):
        import_csv(path)


def test_header_only(tmp_path):
    path = write_csv(tmp_path, "source,policy,task,success\n")
    with pytest.raises(ValueError, match="empty"):
        import_csv(path)


def test_missing_column(tmp_path):
    path = write_csv(tmp_path, "source,policy,success\nsim,a,1\n")
    with pytest.raises(ValueError, match="task"):
        import_csv(path)


def test_metric_column_required(tmp_path):
    path = write_csv(tmp_path, "source,policy,task,success\nsim,a,t,1\n")
    with pytest.raises(ValueError, match="progress"):
        import_csv(path, metric="progress")


def test_unknown_metric(tmp_path):
    path = write_csv(tmp_path, "source,policy,task,success\nsim,a,t,1\n")
    with pytest.raises(ValueError, match="success or progress"):
        import_csv(path, metric="sucess")


def test_rename_to_existing_column(tmp_path):
    path = write_csv(tmp_path, "source,policy,task,success,result\nsim,a,t,1,0\n")
    with pytest.raises(ValueError, match="twice"):
        import_csv(path, renames={"result": "success"})


def test_renames(tmp_path):
    path = write_csv(tmp_path, "source,policy,task,result\nsim,a,t,1\n")
    result = import_csv(path, renames={"result": "success"})
    assert list(result.valid["success"]) == ["1"]


def test_aliases(tmp_path):
    path = write_csv(tmp_path, "source,policy,task,success\nsim,pi0.5,t,1\n")
    result = import_csv(path, aliases={"pi0.5": "pi05_base"})
    assert list(result.valid["policy"]) == ["pi05_base"]


def test_rejected_rows_keep_reason_and_order(tmp_path):
    rows = "sim,a,t,1\nsim,b,t,1\nsim,c,t,0\n"
    path = write_csv(tmp_path, "source,policy,task,success\n" + rows)

    def reject_b(row):
        return "policy b is not allowed" if row["policy"] == "b" else None

    result = import_csv(path, check_row=reject_b)
    assert list(result.valid["policy"]) == ["a", "c"]
    assert list(result.rejected["policy"]) == ["b"]
    assert list(result.rejected["reason"]) == ["policy b is not allowed"]
