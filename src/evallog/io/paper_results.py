"""Read success counts that papers report.

People fill in a CSV file by hand from each paper's tables. Each row is one
result, such as 45 successes in 50 trials. A row that breaks a rule is
rejected with a reason, so it can be fixed in the file.

``join_with_trials`` then puts each paper result next to our own count for
the same policy.
"""

from pathlib import Path

import pandas as pd

from evallog.io.aliases import apply_aliases
from evallog.io.csv_import import ImportResult, read_csv_as_text

REQUIRED_COLUMNS = ("paper", "policy", "task", "successes", "trials", "source")


def to_count(text: str) -> int | None:
    """Turn text such as ``"45"`` into a whole number.

    Args:
        text: One cell from the file.

    Returns:
        The number (0 or more), or None if the text is not a whole number.
    """
    if text.isdecimal():
        return int(text)
    return None


def check_counts(row: dict) -> str | None:
    """Check one row of paper results.

    No cell may be empty, both counts must be whole numbers, trials must be
    more than 0, and successes must be at most trials.

    Args:
        row: One row from the file, as text.

    Returns:
        None if the row is valid, or the reason it is not.
    """
    for column in REQUIRED_COLUMNS:
        if row[column] == "":
            return f"{column} is empty"

    successes = to_count(row["successes"])
    trials = to_count(row["trials"])
    if successes is None:
        return f"successes must be a whole number, not {row['successes']!r}"
    if trials is None:
        return f"trials must be a whole number, not {row['trials']!r}"
    if trials == 0:
        return "trials must be more than 0"
    if successes > trials:
        return f"successes ({successes}) is more than trials ({trials})"
    return None


def check_paper_rows(rows: list[dict]) -> list[str | None]:
    """Check every row, and reject a row that repeats an earlier valid row.

    Two rows repeat each other when they have the same paper, policy and task.

    Args:
        rows: All rows from the file, in file order.

    Returns:
        One entry per row, in the same order: None if the row is valid, or
        the reason it is not.
    """
    reasons = []
    seen = set()  # paper, policy and task of every valid row so far
    for row in rows:
        reason = check_counts(row)
        key = (row["paper"], row["policy"], row["task"])
        if reason is None and key in seen:
            reason = "same paper, policy and task as an earlier row"
        if reason is None:
            seen.add(key)
        reasons.append(reason)
    return reasons


def read_paper_results(
    path: str | Path,
    aliases: dict[str, str] | None = None,
) -> ImportResult:
    """Read a CSV file of results that papers report.

    The file has the columns paper, policy, task, successes, trials and
    source. Other columns, such as note, are kept. Spaces around column
    names and values are removed, since the file is typed by hand.

    Args:
        path: The CSV file.
        aliases: Policy aliases, from ``read_aliases``. They are applied
            before the check for repeated results.

    Returns:
        The valid and rejected rows, in file order. In the valid rows,
        successes and trials are whole numbers.

    Raises:
        ValueError: The file is empty, a column name appears twice, or a
            required column is missing.
    """
    table = read_csv_as_text(path)

    # "P1, pi0, 45" becomes "P1", "pi0", "45".
    table.columns = table.columns.str.strip()
    table = table.map(str.strip)

    repeated = table.columns[table.columns.duplicated()].tolist()
    if repeated:
        raise ValueError(f"These columns appear twice: {', '.join(repeated)}")

    missing = [col for col in REQUIRED_COLUMNS if col not in table.columns]
    if missing:
        raise ValueError(f"The file is missing: {', '.join(missing)}")

    if aliases:
        table["policy"] = apply_aliases(table["policy"], aliases)

    table["reason"] = check_paper_rows(table.to_dict("records"))
    is_valid = table["reason"].isna()
    valid = table[is_valid].drop(columns="reason").reset_index(drop=True)
    rejected = table[~is_valid].reset_index(drop=True)
    valid["successes"] = valid["successes"].astype(int)
    valid["trials"] = valid["trials"].astype(int)
    return ImportResult(valid=valid, rejected=rejected)


def join_with_trials(paper: pd.DataFrame, trials: pd.DataFrame) -> pd.DataFrame:
    """Put each paper result next to our own count for the same policy.

    Our count adds up all of our trials of that policy, over every task.

    Args:
        paper: Valid rows from ``read_paper_results``.
        trials: Valid rows from ``import_csv``, with a ``success`` column.

    Returns:
        The paper rows in the same order, plus ``our_successes`` and
        ``our_trials``. A policy we did not run gets 0 and 0.

    Raises:
        ValueError: The trials have no success column, or a success value
            is not 0 or 1.
    """
    if "success" not in trials.columns:
        raise ValueError("The trials have no success column")
    success = trials["success"].astype(str).str.strip()
    if not success.isin(["0", "1"]).all():
        raise ValueError("Every success value must be 0 or 1")

    # Our totals for each policy.
    our_successes = success.astype(int).groupby(trials["policy"]).sum()
    our_trials = trials["policy"].value_counts()

    # Look up the totals for the policy in each paper row; 0 if we have none.
    joined = paper.copy()
    joined["our_successes"] = joined["policy"].map(our_successes).fillna(0).astype(int)
    joined["our_trials"] = joined["policy"].map(our_trials).fillna(0).astype(int)
    return joined
