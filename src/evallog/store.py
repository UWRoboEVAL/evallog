"""Read the trials of a study from ``trials.csv``."""

from __future__ import annotations

import csv
from pathlib import Path

from evallog.schema import Trial, parse_trial


def load_trials_from_csv(path: str | Path) -> list[Trial]:
    """Load complete rows from ``trials.csv`` using ``schema.parse_trial``."""
    trials: list[Trial] = []
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"The trial file is empty: {path}")
        for row_num, row in enumerate(reader, start=2):
            trial, problems = parse_trial(row)
            errors = [p.message for p in problems if p.severity == "error"]
            if errors or trial is None:
                joined = "; ".join(errors)
                raise ValueError(f"Row {row_num} in {path} is invalid: {joined}")
            trials.append(trial)
    return trials
