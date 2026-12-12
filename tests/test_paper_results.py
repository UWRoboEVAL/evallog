"""Tests for evallog.io.paper_results."""

from pathlib import Path

import pandas as pd
import pytest

from evallog.io.aliases import read_aliases
from evallog.io.csv_import import import_csv
from evallog.io.paper_results import join_with_trials, read_paper_results

DATA = Path(__file__).parent.parent / "data"
HEADER = "paper,policy,task,successes,trials,source\n"


def write_csv(tmp_path, text):
    """Write the text to papers.csv in a temporary folder; return the path."""
    path = tmp_path / "papers.csv"
    path.write_text(text, encoding="utf-8")
    return path


def test_valid_rows(tmp_path):
    """Valid rows come back with successes and trials as numbers."""
    rows = "P1,pi0,t,45,50,Table 2\nP2,pi0,t,0,20,Table 1\n"
    result = read_paper_results(write_csv(tmp_path, HEADER + rows))
    assert list(result.valid["successes"]) == [45, 0]
    assert list(result.valid["trials"]) == [50, 20]
    assert len(result.rejected) == 0


def test_keeps_extra_columns(tmp_path):
    """Extra columns, such as note, are kept."""
    header = "paper,policy,task,successes,trials,source,note\n"
    row = "P1,pi0,t,45,50,Table 2,from text\n"
    result = read_paper_results(write_csv(tmp_path, header + row))
    assert result.valid.loc[0, "note"] == "from text"


def test_spaces_after_commas(tmp_path):
    """A file typed as "P1, pi0, t" reads the same as "P1,pi0,t"."""
    header = "paper, policy, task, successes, trials, source\n"
    row = "P1, pi0 , t, 45, 50, Table 2\n"
    path = write_csv(tmp_path, header + row)
    result = read_paper_results(path, aliases={"pi0": "pi05_base"})
    assert list(result.valid["policy"]) == ["pi05_base"]
    assert list(result.valid["source"]) == ["Table 2"]
    assert list(result.valid["successes"]) == [45]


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
    """A row that breaks a rule is rejected with the right reason."""
    row = f"P1,pi0,t,{successes},{trials},{source}\n"
    result = read_paper_results(write_csv(tmp_path, HEADER + row))
    assert len(result.valid) == 0
    assert result.rejected.loc[0, "reason"].startswith(reason)


def test_rejected_rows_keep_file_order(tmp_path):
    """Valid and rejected rows each stay in file order."""
    rows = "A,pi0,t,1,0,T1\nB,pi0,t,5,10,T1\nC,pi0,t,9,5,T1\n"
    result = read_paper_results(write_csv(tmp_path, HEADER + rows))
    assert list(result.valid["paper"]) == ["B"]
    assert list(result.rejected["paper"]) == ["A", "C"]


def test_repeated_result_keeps_the_first(tmp_path):
    """When a result appears twice, the first is kept."""
    rows = "P1,pi0,t,45,50,Table 2\nP1,pi0,t,40,50,Table 3\n"
    result = read_paper_results(write_csv(tmp_path, HEADER + rows))
    assert list(result.valid["successes"]) == [45]
    assert result.rejected.loc[0, "reason"].startswith("same paper, policy and task")


def test_repeat_of_a_rejected_row_is_kept(tmp_path):
    """A fixed copy of a rejected row is not a repeat."""
    # The first row has a typo, 4S for 45, and the second row fixes it.
    rows = "P1,pi0,t,4S,50,Table 2\nP1,pi0,t,45,50,Table 2\n"
    result = read_paper_results(write_csv(tmp_path, HEADER + rows))
    assert list(result.valid["successes"]) == [45]
    assert result.rejected.loc[0, "reason"].startswith("successes must be")


def test_file_saved_from_excel(tmp_path):
    """A file saved from Excel reads like any other file."""
    # Excel's "CSV UTF-8" adds a byte order mark and Windows line endings.
    path = tmp_path / "papers.csv"
    text = "\ufeff" + HEADER + "P1,π0,t,45,50,Table 2\n"
    path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    result = read_paper_results(path)
    assert list(result.valid["paper"]) == ["P1"]
    assert list(result.valid["policy"]) == ["π0"]


def test_aliases_before_repeat_check(tmp_path):
    """Aliases come first, so π0 and pi0 are the same policy."""
    rows = "P1,π0,t,45,50,Table 2\nP1,pi0,t,40,50,Table 3\n"
    path = write_csv(tmp_path, HEADER + rows)
    result = read_paper_results(path, aliases={"π0": "pi0"})
    assert list(result.valid["policy"]) == ["pi0"]
    assert len(result.rejected) == 1


def test_empty_file(tmp_path):
    """An empty file is an error."""
    with pytest.raises(ValueError, match="empty"):
        read_paper_results(write_csv(tmp_path, ""))


def test_header_only(tmp_path):
    """A file with only the header is an error."""
    with pytest.raises(ValueError, match="empty"):
        read_paper_results(write_csv(tmp_path, HEADER))


def test_missing_column(tmp_path):
    """A file without the trials column is an error."""
    text = "paper,policy,task,successes,source\nP1,pi0,t,45,Table 2\n"
    with pytest.raises(ValueError, match="trials"):
        read_paper_results(write_csv(tmp_path, text))


def test_repeated_column(tmp_path):
    """A file with the trials column twice is an error."""
    text = HEADER.replace("\n", ",trials\n") + "P1,pi0,t,5,10,Table 2,20\n"
    with pytest.raises(ValueError, match="These columns appear twice: trials"):
        read_paper_results(write_csv(tmp_path, text))


def make_paper(policies):
    """Make paper rows, one per policy, each 45 of 50."""
    return pd.DataFrame(
        {"paper": "P1", "policy": policies, "task": "t", "successes": 45, "trials": 50}
    )


def make_trials(policies, successes):
    """Make our trials, one per policy in the list."""
    return pd.DataFrame({"policy": policies, "task": "t", "success": successes})


def test_join_adds_our_counts():
    """Our counts are added per policy, in the paper's row order."""
    paper = make_paper(["pi1", "pi0"])
    trials = make_trials(["pi0", "pi0", "pi0"], ["1", "0", "1"])
    joined = join_with_trials(paper, trials)
    assert list(joined["policy"]) == ["pi1", "pi0"]
    assert list(joined["our_successes"]) == [0, 2]
    assert list(joined["our_trials"]) == [0, 3]
    assert list(joined["successes"]) == [45, 45]


def test_join_rejects_bad_success():
    """A success value other than 0 or 1 is an error."""
    trials = make_trials(["pi0"], ["yes"])
    with pytest.raises(ValueError, match="0 or 1"):
        join_with_trials(make_paper(["pi0"]), trials)


def test_join_needs_success_column():
    """Trials without a success column are an error."""
    trials = make_trials(["pi0"], ["1"]).drop(columns="success")
    with pytest.raises(ValueError, match="no success column"):
        join_with_trials(make_paper(["pi0"]), trials)


def test_join_real_files():
    """Our paper table and LIBERO trials join with no problems."""
    aliases = read_aliases(DATA / "policy_aliases.csv")
    papers = read_paper_results(DATA / "paper_results.csv", aliases=aliases)
    trials = import_csv(DATA / "libero_full_trials.csv").valid
    joined = join_with_trials(papers.valid, trials)
    assert len(papers.rejected) == 0
    assert len(joined) == len(papers.valid)
    # Two paper rows are about pi05_base; we ran it 500 times.
    ours = joined[joined["policy"] == "pi05_base"]
    assert list(ours["our_successes"]) == [480, 480]
    assert list(ours["our_trials"]) == [500, 500]
