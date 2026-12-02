"""Read trial results from a CSV file.

The rows come back in file order, split into valid and rejected rows.

TODO(Hao, TrialStore): this module does not write the valid rows to the
study yet. That step will go through TrialStore, and will fill in
trial_id, study_id and any missing timestamp.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from evallog.io.aliases import apply_aliases

REQUIRED_COLUMNS = ("source", "policy", "task")
METRICS = ("success", "progress")

RowCheck = Callable[[dict], str | None]


def accept_all(row: dict) -> str | None:
    """Accept every row.

    TODO(Hao, schema.py): replace with the shared row check.
    """
    return None


@dataclass
class ImportResult:
    """Rows read from a file, in file order."""

    valid: pd.DataFrame
    rejected: pd.DataFrame  # the same columns, plus "reason"


def import_csv(
    path: str | Path,
    metric: str = "success",
    renames: dict[str, str] | None = None,
    aliases: dict[str, str] | None = None,
    check_row: RowCheck = accept_all,
) -> ImportResult:
    """Read a CSV file of trial results.

    Args:
        path: The CSV file.
        metric: The study metric, ``success`` or ``progress``. This column
            is required.
        renames: Column renames, such as ``{"result": "success"}``.
        aliases: Policy aliases, from ``read_aliases``.
        check_row: Returns None for a valid row, or the reason it is invalid.

    Returns:
        The valid and rejected rows, in file order.

    Raises:
        ValueError: The metric is unknown, the file is empty, a column name
            appears twice, or a required column is missing.
    """
    if metric not in METRICS:
        raise ValueError(f"The metric must be success or progress, not {metric!r}")

    try:
        table = pd.read_csv(path, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError:
        raise ValueError(f"The file is empty: {path}") from None
    if table.empty:
        raise ValueError(f"The file is empty: {path}")

    if renames:
        table = table.rename(columns=renames)
    repeated = table.columns[table.columns.duplicated()].tolist()
    if repeated:
        raise ValueError(f"These columns appear twice: {', '.join(repeated)}")

    needed = (*REQUIRED_COLUMNS, metric)
    missing = [col for col in needed if col not in table.columns]
    if missing:
        raise ValueError(f"The file is missing: {', '.join(missing)}")

    if aliases:
        table["policy"] = apply_aliases(table["policy"], aliases)

    table["reason"] = [check_row(row) for row in table.to_dict("records")]
    is_valid = table["reason"].isna()
    valid = table[is_valid].drop(columns="reason").reset_index(drop=True)
    rejected = table[~is_valid].reset_index(drop=True)
    return ImportResult(valid=valid, rejected=rejected)
