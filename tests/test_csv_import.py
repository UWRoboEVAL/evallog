from evallog.io.csv_import import import_csv
from evallog.schema import check_row

import pytest


def test_import_csv_run(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: smoke test

    import CSV without error
    """
    path = tmp_path / "tmp_trials.csv"
    # write example data to csv
    path.write_text("source,policy,task,success\n"
                    "sim,pi05_base,libero_10_0,1\n")
    import_csv(path)


def test_import_csv_read(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: one-shot test

    import csv  with correct format trials, check count, order, policy alias
    """
    path = tmp_path / "tmp_trials.csv"
    path.write_text("source,policy,task,success\n"
                    "sim,pi05_base,libero_10_0,1\n"
                    "real,pi0.5,roboarena_pick_cup,0\n")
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

    import csv with unknown metric and check error raise
    """
    path = tmp_path / "tmp_trials.csv"
    path.write_text("source,policy,task,success\n"
                    "sim,pi05_base,libero_10_0,1\n")
    # try:
    #     import_csv(path, metric="accuracy")
    # except ValueError as error:
    #     assert "success or progress" in str(error)
    # else:
    #     raise AssertionError("import_csv did not raise an error")
    with pytest.raises(ValueError, match="success or progress"):
        import_csv(path, metric="accuracy")


def test_import_csv_total(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: pattern test

    for files of 1, 3 and 5 rows, every row comes back once, in file order
    """
    path = tmp_path / "one_row.csv"
    path.write_text("source,policy,task,success\n"
                    "sim,pi05_base,task_a,1\n")
    result = import_csv(path)
    assert len(result.valid) + len(result.rejected) == 1
    assert list(result.valid["task"]) == ["task_a"]

    path = tmp_path / "three_rows.csv"
    path.write_text("source,policy,task,success\n"
                    "sim,pi05_base,task_a,1\n"
                    "sim,pi05_base,task_b,0\n"
                    "sim,pi05_base,task_c,1\n")
    result = import_csv(path)
    assert len(result.valid) + len(result.rejected) == 3
    assert list(result.valid["task"]) == ["task_a", "task_b", "task_c"]

    path = tmp_path / "five_rows.csv"
    path.write_text("source,policy,task,success\n"
                    "sim,pi05_base,task_a,1\n"
                    "sim,pi05_base,task_b,0\n"
                    "sim,pi05_base,task_c,1\n"
                    "sim,pi05_base,task_d,0\n"
                    "sim,pi05_base,task_e,1\n")
    result = import_csv(path)
    assert len(result.valid) + len(result.rejected) == 5
    assert list(result.valid["task"]) == ["task_a", "task_b", "task_c",
                                          "task_d", "task_e"]

def test_import_csv_reject(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: one-shot test

    import csv with one wrong success value, check if row rejected with reason
    """
    path = tmp_path / "tmp_trials.csv"
    path.write_text("source,policy,task,success\n"
                    "sim,pi05_base,task_a,1\n"
                    "sim,pi05_base,task_b,yes\n"
                    "sim,pi05_base,task_c,0\n")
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

    import csv without the task column and check error raise
    """
    path = tmp_path / "tmp_trials.csv"
    path.write_text("source,policy,success\n"
                    "sim,pi05_base,1\n")
    # try:
    #     import_csv(path)
    # except ValueError as error:
    #     assert "The file is missing: task" in str(error)
    # else:
    #     raise AssertionError("import_csv did not raise an error")
    with pytest.raises(ValueError, match="The file is missing: task"):
        import_csv(path)
