"""Read trial results from a CSV file, and check trial rows.

``read_trial_csv`` reads the file. ``check_rows`` splits the rows of any
trial table into valid and rejected rows, in their order.
``evallog.io.study_import`` adds the valid rows to a study.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from evallog.io.aliases import apply_aliases

# schema.py needs success in every row, even when the study compares progress.
REQUIRED_COLUMNS = ("source", "policy", "task", "success")
METRICS = ("success", "progress")

RowCheck = Callable[[dict], str | None]


def accept_all(row: dict) -> str | None:
    """Accept every row. This is the default when no row check is given.

    Args:
        row: One row, as text. It is not used.

    Returns:
        Always None, which means the row is valid.
    """
    return None


@dataclass
class ImportResult:
    """Rows read from a file, in file order.

    Attributes:
        valid: The rows that passed the checks.
        rejected: The rows that did not, with one more column, ``reason``.
    """

    valid: pd.DataFrame
    rejected: pd.DataFrame


def read_csv_as_text(path: str | Path) -> pd.DataFrame:
    """Read a CSV file with every value as text.

    A column name that appears twice is kept twice, so the caller can
    refuse the file. pandas would rename the second one, such as
    ``success`` to ``success.1``.

    Args:
        path: The CSV file.

    Returns:
        One row per line after the header, in file order.

    Raises:
        ValueError: The file is empty, or has only the header.
    """
    try:
        # header=None reads the header as the first row, names unchanged.
        table = pd.read_csv(path, dtype=str, keep_default_na=False, header=None)
    except pd.errors.EmptyDataError:
        raise ValueError(f"The file is empty: {path}") from None
    # Make the first row the column names, then drop it.
    table.columns = table.iloc[0].tolist()
    table = table.iloc[1:].reset_index(drop=True)
    if table.empty:
        raise ValueError(f"The file is empty: {path}")
    return table


def read_trial_csv(
    path: str | Path,
    renames: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Read a CSV file of trial results.

    Args:
        path: The CSV file.
        renames: Column renames, such as ``{"result": "success"}``.

    Returns:
        One row per trial, in file order. Every value is text.

    Raises:
        ValueError: The file is empty, or a column name appears twice,
            before or after the renames.
    """
    table = read_csv_as_text(path)
    if renames:
        table = table.rename(columns=renames)
    repeated = table.columns[table.columns.duplicated()].tolist()
    if repeated:
        raise ValueError(f"These columns appear twice: {', '.join(repeated)}")
    return table


def check_rows(
    table: pd.DataFrame,
    metric: str = "success",
    aliases: dict[str, str] | None = None,
    check_row: RowCheck = accept_all,
) -> ImportResult:
    """Check each row of a trial table.

    Args:
        table: One row per trial, as text, such as from ``read_trial_csv``.
        metric: The study metric, ``success`` or ``progress``. The file must
            have this column, and also source, policy, task and success.
        aliases: Policy aliases, from ``read_aliases``.
        check_row: A function that gets one row and returns None if it is
            valid, or the reason it is not.

    Returns:
        The valid and rejected rows, in the order of the table.

    Raises:
        ValueError: The metric is unknown, or a required column is missing.
    """
    if metric not in METRICS:
        raise ValueError(f"The metric must be success or progress, not {metric!r}")

    needed = list(REQUIRED_COLUMNS)
    if metric not in needed:
        needed.append(metric)
    missing = [col for col in needed if col not in table.columns]
    if missing:
        raise ValueError(f"The file is missing: {', '.join(missing)}")

    if aliases:
        table = table.assign(policy=apply_aliases(table["policy"], aliases))

    reasons = [check_row(row) for row in table.to_dict("records")]
    table = table.assign(reason=reasons)
    is_valid = table["reason"].isna()
    valid = table[is_valid].drop(columns="reason").reset_index(drop=True)
    rejected = table[~is_valid].reset_index(drop=True)
    return ImportResult(valid=valid, rejected=rejected)


def import_csv(
    path: str | Path,
    metric: str = "success",
    renames: dict[str, str] | None = None,
    aliases: dict[str, str] | None = None,
    check_row: RowCheck = accept_all,
) -> ImportResult:
    """Read a CSV file of trial results and check each row.

    Args:
        path: The CSV file.
        metric: The study metric, ``success`` or ``progress``. The file must
            have this column, and also source, policy, task and success.
        renames: Column renames, such as ``{"result": "success"}``.
        aliases: Policy aliases, from ``read_aliases``.
        check_row: A function that gets one row and returns None if it is
            valid, or the reason it is not.

    Returns:
        The valid and rejected rows, in file order.

    Raises:
        ValueError: The metric is unknown, the file is empty, a column name
            appears twice, or a required column is missing.
    """
    table = read_trial_csv(path, renames)
    return check_rows(table, metric, aliases, check_row)
