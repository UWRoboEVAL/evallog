"""Tests for evallog.io.csv_import."""

import pytest

from evallog.io.csv_import import import_csv
from evallog.schema import check_row


def test_import_csv_run(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: smoke test

    input: csv with 1 correct row
    expected: no error
    """
    path = tmp_path / "tmp_trials.csv"
    # write example data to csv
    path.write_text("source,policy,task,success\nsim,pi05_base,libero_10_0,1\n")
    import_csv(path)


def test_import_csv_read(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: one-shot test

    input: 2 correct rows, 1 use alias pi0.5
    expected: 2 valid and 0 rejected rows, both policies be
    pi05_base, task and success values in file order
    """
    path = tmp_path / "tmp_trials.csv"
    path.write_text(
        "source,policy,task,success\n"
        "sim,pi05_base,libero_10_0,1\n"
        "real,pi0.5,roboarena_pick_cup,0\n"
    )
    result = import_csv(path, aliases={"pi0.5": "pi05_base"})
    assert len(result.valid) == 2
    assert len(result.rejected) == 0
    assert list(result.valid["policy"]) == ["pi05_base", "pi05_base"]
    assert list(result.valid["task"]) == ["libero_10_0", "roboarena_pick_cup"]
    assert list(result.valid["success"]) == ["1", "0"]


def test_import_csv_raise(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: edge test

    input: 1 correct row, with metric="accuracy"
    expected: ValueError saying the metric must be success or progress
    """
    path = tmp_path / "tmp_trials.csv"
    path.write_text("source,policy,task,success\nsim,pi05_base,libero_10_0,1\n")
    with pytest.raises(ValueError, match="success or progress"):
        import_csv(path, metric="accuracy")


@pytest.mark.parametrize("n_rows", [1, 3, 5])
def test_import_csv_total(tmp_path, n_rows):
    """
    author: HangSensei
    reviewer: Haollll
    category: pattern test

    input: csv file with 1, 3 and 5 rows
    expected: each time, valid + rejected rows = the row count
    tasks stay in file order
    """
    all_rows = [
        "sim,pi05_base,task_a,1",
        "sim,pi05_base,task_b,0",
        "sim,pi05_base,task_c,1",
        "sim,pi05_base,task_d,0",
        "sim,pi05_base,task_e,1",
    ]
    all_tasks = ["task_a", "task_b", "task_c", "task_d", "task_e"]
    rows = all_rows[:n_rows]
    path = tmp_path / "tmp_trials.csv"
    path.write_text("source,policy,task,success\n" + "\n".join(rows) + "\n")
    result = import_csv(path)
    assert len(result.valid) + len(result.rejected) == n_rows
    assert list(result.valid["task"]) == all_tasks[:n_rows]


def test_import_csv_reject(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: one-shot test

    input: 3 rows, middle has success "yes".
    expected: row is rejected with "success must be 0 or 1"
    other two rows in file order
    """
    path = tmp_path / "tmp_trials.csv"
    path.write_text(
        "source,policy,task,success\n"
        "sim,pi05_base,task_a,1\n"
        "sim,pi05_base,task_b,yes\n"
        "sim,pi05_base,task_c,0\n"
    )
    result = import_csv(path, check_row=check_row)
    assert list(result.valid["task"]) == ["task_a", "task_c"]
    assert list(result.rejected["task"]) == ["task_b"]
    reasons = list(result.rejected["reason"])
    assert "success must be 0 or 1" in reasons[0]


def test_import_csv_missing(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: edge test

    input: csv without task column
    expected: ValueError name the missing column, task
    """
    path = tmp_path / "tmp_trials.csv"
    path.write_text("source,policy,success\nsim,pi05_base,1\n")
    with pytest.raises(ValueError, match="The file is missing: task"):
        import_csv(path)


@pytest.mark.parametrize(
    "text, renames, message",
    [
        ("", None, "The file is empty"),
        ("source,policy,task,success\n", None, "The file is empty"),
        (
            "source,policy,task,success,success\nsim,pi05_base,t1,1,0\n",
            None,
            "These columns appear twice: success",
        ),
        (
            "source,policy,task,success,result\nsim,pi05_base,t1,1,0\n",
            {"result": "success"},
            "These columns appear twice: success",
        ),
    ],
)
def test_import_csv_bad_file(tmp_path, text, renames, message):
    """An empty file, or a file with a column twice, is an error."""
    path = tmp_path / "tmp_trials.csv"
    path.write_text(text)
    with pytest.raises(ValueError, match=message):
        import_csv(path, renames=renames)


def test_import_csv_missing_progress(tmp_path):
    """With metric="progress", a file without a progress column is an error."""
    path = tmp_path / "tmp_trials.csv"
    path.write_text("source,policy,task,success\nsim,pi05_base,libero_10_0,1\n")
    with pytest.raises(ValueError, match="The file is missing: progress"):
        import_csv(path, metric="progress")
