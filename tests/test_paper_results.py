"""Tests for evallog.io.paper_results."""

import pytest

from evallog.io.paper_results import read_paper_results

HEADER = "paper,policy,task,successes,trials,source\n"


def write_csv(tmp_path, text):
    path = tmp_path / "papers.csv"
    path.write_text(text, encoding="utf-8")
    return path


def test_valid_rows(tmp_path):
    rows = "P1,pi0,t,45,50,Table 2\nP2,pi0,t,0,20,Table 1\n"
    result = read_paper_results(write_csv(tmp_path, HEADER + rows))
    assert list(result.valid["successes"]) == [45, 0]
    assert list(result.valid["trials"]) == [50, 20]
    assert len(result.rejected) == 0


def test_keeps_extra_columns(tmp_path):
    header = "paper,policy,task,successes,trials,source,note\n"
    row = "P1,pi0,t,45,50,Table 2,from text\n"
    result = read_paper_results(write_csv(tmp_path, header + row))
    assert result.valid.loc[0, "note"] == "from text"


def test_spaces_around_numbers(tmp_path):
    row = "P1,pi0,t, 45 , 50 ,Table 2\n"
    result = read_paper_results(write_csv(tmp_path, HEADER + row))
    assert result.valid.loc[0, "successes"] == 45
    assert result.valid.loc[0, "trials"] == 50


@pytest.mark.parametrize(
    "successes, trials, source, reason",
    [
        ("", "50", "Table 2", "successes is empty"),
        ("45", "50", "", "source is empty"),
        ("90%", "50", "Table 2", "successes must be a whole number"),
        ("45.5", "50", "Table 2", "successes must be a whole number"),
        ("-1", "50", "Table 2", "successes must be a whole number"),
        ("45", "fifty", "Table 2", "trials must be a whole number"),
        ("0", "0", "Table 2", "trials must be more than 0"),
        ("30", "25", "Table 2", "successes (30) is more than trials (25)"),
    ],
)
def test_rejects_bad_row(tmp_path, successes, trials, source, reason):
    row = f"P1,pi0,t,{successes},{trials},{source}\n"
    result = read_paper_results(write_csv(tmp_path, HEADER + row))
    assert len(result.valid) == 0
    assert result.rejected.loc[0, "reason"].startswith(reason)


def test_rejected_rows_keep_file_order(tmp_path):
    rows = "A,pi0,t,1,0,T1\nB,pi0,t,5,10,T1\nC,pi0,t,9,5,T1\n"
    result = read_paper_results(write_csv(tmp_path, HEADER + rows))
    assert list(result.valid["paper"]) == ["B"]
    assert list(result.rejected["paper"]) == ["A", "C"]


def test_repeated_result_keeps_the_first(tmp_path):
    rows = "P1,pi0,t,45,50,Table 2\nP1,pi0,t,40,50,Table 3\n"
    result = read_paper_results(write_csv(tmp_path, HEADER + rows))
    assert list(result.valid["successes"]) == [45]
    assert result.rejected.loc[0, "reason"].startswith("same paper, policy and task")


def test_repeat_of_a_rejected_row_is_kept(tmp_path):
    rows = "P1,pi0,t,4S,50,Table 2\nP1,pi0,t,45,50,Table 2\n"
    result = read_paper_results(write_csv(tmp_path, HEADER + rows))
    assert list(result.valid["successes"]) == [45]
    assert result.rejected.loc[0, "reason"].startswith("successes must be")


def test_file_saved_from_excel(tmp_path):
    # Excel's "CSV UTF-8" adds a byte order mark and Windows line endings.
    path = tmp_path / "papers.csv"
    text = "﻿" + HEADER + "P1,π0,t,45,50,Table 2\n"
    path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    result = read_paper_results(path)
    assert list(result.valid["paper"]) == ["P1"]
    assert list(result.valid["policy"]) == ["π0"]


def test_aliases_before_repeat_check(tmp_path):
    rows = "P1,π0,t,45,50,Table 2\nP1,pi0,t,40,50,Table 3\n"
    path = write_csv(tmp_path, HEADER + rows)
    result = read_paper_results(path, aliases={"π0": "pi0"})
    assert list(result.valid["policy"]) == ["pi0"]
    assert len(result.rejected) == 1


def test_empty_file(tmp_path):
    with pytest.raises(ValueError, match="empty"):
        read_paper_results(write_csv(tmp_path, ""))


def test_header_only(tmp_path):
    with pytest.raises(ValueError, match="empty"):
        read_paper_results(write_csv(tmp_path, HEADER))


def test_missing_column(tmp_path):
    text = "paper,policy,task,successes,source\nP1,pi0,t,45,Table 2\n"
    with pytest.raises(ValueError, match="trials"):
        read_paper_results(write_csv(tmp_path, text))
