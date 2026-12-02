"""Read success counts that papers report.

People fill in a CSV file by hand from each paper's tables. Each row is one
result, such as 45 successes in 50 trials. A row that breaks a rule is
rejected with a reason, so it can be fixed in the file.
"""

from pathlib import Path

import pandas as pd

from evallog.io.aliases import apply_aliases
from evallog.io.csv_import import ImportResult

REQUIRED_COLUMNS = ("paper", "policy", "task", "successes", "trials", "source")


def to_count(text: str) -> int | None:
    """Return the text as a whole number (0 or more), or None if it is not one."""
    text = text.strip()
    if text.isdecimal():
        return int(text)
    return None


def check_counts(row: dict) -> str | None:
    """Return None for a valid row, or the reason it is invalid."""
    for column in REQUIRED_COLUMNS:
        if row[column].strip() == "":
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


def check_rows(rows: list[dict]) -> list[str | None]:
    """Check each row, and reject a row that repeats an earlier valid row.

    Two rows repeat each other when they have the same paper, policy and task.
    """
    reasons = []
    seen = set()
    for row in rows:
        reason = check_counts(row)
        result = (row["paper"], row["policy"], row["task"])
        if reason is None and result in seen:
            reason = "same paper, policy and task as an earlier row"
        if reason is None:
            seen.add(result)
        reasons.append(reason)
    return reasons


def read_paper_results(
    path: str | Path,
    aliases: dict[str, str] | None = None,
) -> ImportResult:
    """Read a CSV file of results that papers report.

    The file has the columns paper, policy, task, successes, trials and
    source. Other columns, such as note, are kept.

    Args:
        path: The CSV file.
        aliases: Policy aliases, from ``read_aliases``. They are applied
            before the check for repeated results.

    Returns:
        The valid and rejected rows, in file order. In the valid rows,
        successes and trials are whole numbers.

    Raises:
        ValueError: The file is empty or a required column is missing.
    """
    try:
        table = pd.read_csv(path, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError:
        raise ValueError(f"The file is empty: {path}") from None
    if table.empty:
        raise ValueError(f"The file is empty: {path}")

    missing = [col for col in REQUIRED_COLUMNS if col not in table.columns]
    if missing:
        raise ValueError(f"The file is missing: {', '.join(missing)}")

    if aliases:
        table["policy"] = apply_aliases(table["policy"], aliases)

    table["reason"] = check_rows(table.to_dict("records"))
    is_valid = table["reason"].isna()
    valid = table[is_valid].drop(columns="reason").reset_index(drop=True)
    rejected = table[~is_valid].reset_index(drop=True)
    for column in ("successes", "trials"):
        valid[column] = valid[column].str.strip().astype(int)
    return ImportResult(valid=valid, rejected=rejected)
