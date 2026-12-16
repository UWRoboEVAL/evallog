"""Rules for one row of the trial table.

One row is one trial of one policy. A row comes in as ``dict[str, str]``,
as read from a CSV file with ``dtype=str`` and ``keep_default_na=False``,
so a missing value is usually an empty string, not an absent key.

This module checks one row on its own. Checks that need ``study.yaml``
(policy or task not in the study, metric column present) or other rows
(duplicate trials, mismatched ``condition_id`` in a pair) belong to the
logger and TrialStore, not here. TrialStore also decides what happens to
the IDs: it sets ``study_id`` to the study's own ID, and it rejects a
``trial_id`` that is already in the study.

Two kinds of row are checked:

* A complete row, as stored in ``trials.csv``. Every field in ``REQUIRED``
  must be present. ``parse_trial`` checks this kind.
* An entry, before TrialStore has filled in the fields in
  ``FILLED_BY_STORE``. Those fields may be missing, but are checked if
  present. ``check_row`` (used by Data import) checks this kind.

The examples in the docstrings show behavior; they are shortened and are
not meant to run as doctests.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

# Column order of the CSV header (doc/project_description.md, trial table).
FIELDS: tuple[str, ...] = (
    "trial_id",
    "study_id",
    "source",
    "timestamp",
    "policy",
    "task",
    "success",
    "progress",
    "pair_id",
    "condition_id",
    "failure_mode",
    "evaluator",
    "seed",
    "machine",
    "software_version",
)

# Fields that a complete row must have.
REQUIRED: tuple[str, ...] = (
    "trial_id",
    "study_id",
    "source",
    "timestamp",
    "policy",
    "task",
    "success",
)

# Required fields that TrialStore fills in when an entry does not have them.
FILLED_BY_STORE: tuple[str, ...] = ("trial_id", "study_id", "timestamp")

OPTIONAL: tuple[str, ...] = tuple(f for f in FIELDS if f not in REQUIRED)

SOURCES: tuple[str, ...] = ("real", "sim", "roboarena")

Severity = Literal["error", "warning"]

# What to write when a required field is missing.
_MISSING_HINTS: dict[str, str] = {
    "trial_id": "Give each trial an ID that no other trial in the study has.",
    "study_id": "Give the ID of the study.",
    "source": "Use real, sim or roboarena.",
    "timestamp": (
        "Use an ISO 8601 time with a time zone, such as 2026-11-14T03:41:48+00:00."
    ),
    "policy": "Give the name of the policy.",
    "task": "Give the name of the task.",
    "success": "Use 0 or 1.",
}

_EXAMPLE_TIME = "2026-11-14T03:41:48+00:00"


@dataclass(frozen=True)
class Problem:
    """One problem with one field of a row.

    Attributes:
        field: The column the problem is about, such as ``"progress"``.
        message: Plain English that says what is wrong and what is allowed.
            It ends with a period.
        severity: ``"error"`` rejects the row; ``"warning"`` keeps it.

    Example:
        ``Problem("progress", "progress must be a number from 0 to 1,
        not '1.3'.", "error")``
    """

    field: str
    message: str
    severity: Severity = "error"


@dataclass(frozen=True)
class Trial:
    """One valid trial, with converted types.

    Fields are in ``FIELDS`` order. An optional field that is missing or
    blank in the row is ``None`` here. Text fields keep the text from the
    row, with surrounding spaces removed.
    """

    trial_id: str
    study_id: str
    source: str
    timestamp: datetime  # timezone-aware, in UTC
    policy: str
    task: str
    success: int  # 0 or 1
    progress: float | None = None  # from 0 to 1
    pair_id: str | None = None
    condition_id: str | None = None
    failure_mode: str | None = None
    evaluator: str | None = None
    seed: int | None = None
    machine: str | None = None
    software_version: str | None = None


def find_problems(row: dict[str, str], *, complete: bool = True) -> list[Problem]:
    """Return every problem in one row, errors and warnings, in FIELDS order.

    Checks, field by field (see the ``_parse_*`` helpers for each rule):

    * A field in ``REQUIRED`` that is missing or blank is an error. When
      ``complete`` is False, the fields in ``FILLED_BY_STORE`` may be
      missing, but if present they are checked like any other value.
    * ``source`` is one of ``SOURCES``.
    * ``timestamp`` is an ISO 8601 time with a time zone.
    * ``success`` is ``"0"`` or ``"1"``.
    * ``progress``, if present, is a finite number from 0 to 1.
    * ``seed``, if present, is a whole number.
    * A missing or blank ``pair_id`` is a warning.

    Keys that are not in ``FIELDS`` are ignored. A field has at most one
    problem. The row is not changed.

    Args:
        row: One row, all values strings.
        complete: True for a row from ``trials.csv``; False for an entry
            that TrialStore has not filled in yet.

    Returns:
        All problems; an empty list if the row is valid with no warnings.

    Examples:
        >>> row = {"trial_id": "t1", "study_id": "s", "source": "sim",
        ...        "timestamp": "2026-11-14T03:41:48+00:00",
        ...        "policy": "pi05_base", "task": "libero_10_0",
        ...        "success": "1", "pair_id": "p1"}
        >>> find_problems(row)
        []
        >>> find_problems({**row, "pair_id": ""})
        [Problem(field='pair_id', message='pair_id is missing, ...',
                 severity='warning')]
        >>> bad = {"source": "Sim", "policy": "a", "task": "t",
        ...        "success": "yes", "progress": "1.3", "pair_id": "p1"}
        >>> [p.field for p in find_problems(bad, complete=False)]
        ['source', 'success', 'progress']
        >>> [p.field for p in find_problems(bad, complete=True)]
        ['trial_id', 'study_id', 'source', 'timestamp', 'success', 'progress']
    """
    _, problems = _parse_fields(row, complete=complete)
    return problems


def parse_trial(row: dict[str, str]) -> tuple[Trial | None, list[Problem]]:
    """Check a complete row and convert it to a Trial.

    Uses the same checks as ``find_problems(row, complete=True)``, so every
    field in ``REQUIRED`` must be present, including ``trial_id``,
    ``study_id`` and ``timestamp``. TrialStore calls this after it fills
    those fields in, and when it reads ``trials.csv``.

    Args:
        row: One row, all values strings.

    Returns:
        ``(trial, problems)``. ``trial`` is None if any problem is an
        error. ``problems`` holds every error and warning, in FIELDS order,
        so a valid row may still come back with warnings.

    Examples:
        >>> row = {"trial_id": "t1", "study_id": "s", "source": "sim",
        ...        "timestamp": "2026-11-14T03:41:48+00:00",
        ...        "policy": "pi05_base", "task": "libero_10_0",
        ...        "success": "1", "progress": "", "pair_id": "p1"}
        >>> parse_trial(row)
        (Trial(trial_id='t1', study_id='s', source='sim',
               timestamp=datetime(2026, 11, 14, 3, 41, 48, tzinfo=UTC),
               policy='pi05_base', task='libero_10_0', success=1,
               progress=None, pair_id='p1', ...), [])
        >>> parse_trial({**row, "pair_id": ""})
        (Trial(..., pair_id=None, ...), [Problem('pair_id', ..., 'warning')])
        >>> parse_trial({**row, "success": "2"})
        (None, [Problem('success', "success must be 0 or 1, not '2'.",
                        'error')])
    """
    values, problems = _parse_fields(row, complete=True)
    if any(p.severity == "error" for p in problems):
        return None, problems
    return Trial(**values), problems


def check_row(row: dict) -> str | None:
    """Check one entry for Data import (``csv_import.import_csv``).

    A thin wrapper over ``find_problems(row, complete=False)``: Data import
    calls it before TrialStore fills in ``trial_id``, ``study_id`` and
    ``timestamp``, so those may be missing. Warnings are dropped; to count
    them, call ``find_problems`` instead.

    Args:
        row: One row from ``import_csv``, all values strings.

    Returns:
        None if the row has no errors. Otherwise the error messages in
        FIELDS order, joined with ``"; "``.

    Examples:
        >>> check_row({"source": "sim", "policy": "a", "task": "t",
        ...            "success": "1"})  # pair_id missing: warning only
        >>> check_row({"source": "sim", "policy": "a", "task": "t",
        ...            "success": "1", "progress": "1.3"})
        "progress must be a number from 0 to 1, not '1.3'."
        >>> check_row({"source": "lab", "policy": "a", "task": "t",
        ...            "success": "yes"})
        "source must be real, sim or roboarena, not 'lab'.; success must
        be 0 or 1, not 'yes'."
    """
    problems = find_problems(row, complete=False)
    errors = [p.message for p in problems if p.severity == "error"]
    return "; ".join(errors) if errors else None


def _parse_fields(
    row: dict[str, str], *, complete: bool
) -> tuple[dict[str, object], list[Problem]]:
    """Check and convert every field of a row in one pass, in FIELDS order.

    This is the shared work behind ``find_problems`` and ``parse_trial``,
    so both always apply the same rules.

    Args:
        row: One row, all values strings.
        complete: False if the fields in ``FILLED_BY_STORE`` may be missing.

    Returns:
        ``(values, problems)``. ``values`` maps each field in ``FIELDS`` to
        its converted value, or None if it is missing or invalid; when
        there are no errors it holds exactly the arguments of ``Trial``.

    Example:
        >>> _parse_fields({"source": "sim", "success": "1"}, complete=False)
        ({'trial_id': None, ..., 'source': 'sim', ..., 'success': 1, ...},
         [Problem('policy', ...), Problem('task', ...),
          Problem('pair_id', ..., 'warning')])
    """
    values: dict[str, object] = {}
    problems: list[Problem] = []
    for field in FIELDS:
        text = _value(row, field)
        values[field] = None
        if text is None:
            may_be_missing = not complete and field in FILLED_BY_STORE
            if field in REQUIRED and not may_be_missing:
                message = f"{field} is missing. {_MISSING_HINTS[field]}"
                problems.append(Problem(field, message))
            elif field == "pair_id":
                problems.append(Problem(field, _PAIR_WARNING, "warning"))
            continue
        parser = _PARSERS.get(field)
        if parser is None:
            values[field] = text
            continue
        value, problem = parser(text)
        values[field] = value
        if problem is not None:
            problems.append(problem)
    return values, problems


def _value(row: dict[str, str], field: str) -> str | None:
    """Return the value of a field with surrounding spaces removed.

    Returns None if the key is absent, its value is None, or the value is
    empty or only spaces.

    Args:
        row: One row, all values strings.
        field: The column to read.

    Returns:
        The text without surrounding spaces, or None.

    Examples:
        >>> _value({"pair_id": " p1 "}, "pair_id")
        'p1'
        >>> _value({"pair_id": ""}, "pair_id") is None
        True
        >>> _value({}, "pair_id") is None
        True
    """
    text = row.get(field)
    if text is None:
        return None
    text = text.strip()
    return text or None


def _parse_source(text: str) -> tuple[str | None, Problem | None]:
    """Check that the source is one of ``SOURCES`` (exact, lower case).

    Args:
        text: The value from the row, not blank.

    Returns:
        ``(source, None)`` if valid, else ``(None, error)``.

    Examples:
        >>> _parse_source("sim")
        ('sim', None)
        >>> _parse_source("Sim")
        (None, Problem('source', "source must be real, sim or roboarena,
        not 'Sim'.", 'error'))
    """
    if text in SOURCES:
        return text, None
    message = f"source must be real, sim or roboarena, not {text!r}."
    return None, Problem("source", message)


def _parse_timestamp(text: str) -> tuple[datetime | None, Problem | None]:
    """Parse an ISO 8601 time that has a time zone, and convert it to UTC.

    A time without a time zone is an error, because the moment it names is
    unknown. ``Z`` counts as UTC.

    Args:
        text: The value from the row, not blank.

    Returns:
        ``(timestamp, None)`` if valid, else ``(None, error)``.

    Examples:
        >>> _parse_timestamp("2026-11-14T03:41:48+00:00")
        (datetime(2026, 11, 14, 3, 41, 48, tzinfo=UTC), None)
        >>> _parse_timestamp("2026-11-13T19:41:48-08:00")
        (datetime(2026, 11, 14, 3, 41, 48, tzinfo=UTC), None)
        >>> _parse_timestamp("2026-11-14T03:41:48")
        (None, Problem('timestamp', "timestamp '2026-11-14T03:41:48' has
        no time zone. Add one, such as +00:00 for UTC.", 'error'))
        >>> _parse_timestamp("yesterday")
        (None, Problem('timestamp', "timestamp must be an ISO 8601 time
        with a time zone, such as 2026-11-14T03:41:48+00:00, not
        'yesterday'.", 'error'))
    """
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        message = (
            "timestamp must be an ISO 8601 time with a time zone, "
            f"such as {_EXAMPLE_TIME}, not {text!r}."
        )
        return None, Problem("timestamp", message)
    if moment.utcoffset() is None:
        message = (
            f"timestamp {text!r} has no time zone. Add one, such as +00:00 for UTC."
        )
        return None, Problem("timestamp", message)
    return moment.astimezone(UTC), None


def _parse_success(text: str) -> tuple[int | None, Problem | None]:
    """Parse success, which must be exactly ``"0"`` or ``"1"``.

    ``"1.0"``, ``"true"`` and ``"yes"`` are errors.

    Args:
        text: The value from the row, not blank.

    Returns:
        ``(0 or 1, None)`` if valid, else ``(None, error)``.

    Examples:
        >>> _parse_success("1")
        (1, None)
        >>> _parse_success("yes")
        (None, Problem('success', "success must be 0 or 1, not 'yes'.",
        'error'))
    """
    if text in ("0", "1"):
        return int(text), None
    return None, Problem("success", f"success must be 0 or 1, not {text!r}.")


def _parse_progress(text: str) -> tuple[float | None, Problem | None]:
    """Parse progress, which must be a finite number from 0 to 1, inclusive.

    ``"nan"`` and ``"inf"`` are errors, even though ``float`` accepts them.

    Args:
        text: The value from the row, not blank.

    Returns:
        ``(progress, None)`` if valid, else ``(None, error)``.

    Examples:
        >>> _parse_progress("0.5")
        (0.5, None)
        >>> _parse_progress("1")
        (1.0, None)
        >>> _parse_progress("1.3")
        (None, Problem('progress', "progress must be a number from 0 to 1,
        not '1.3'.", 'error'))
        >>> _parse_progress("nan")
        (None, Problem('progress', "progress must be a number from 0 to 1,
        not 'nan'.", 'error'))
    """
    problem = Problem(
        "progress", f"progress must be a number from 0 to 1, not {text!r}."
    )
    try:
        progress = float(text)
    except ValueError:
        return None, problem
    if not math.isfinite(progress) or not 0 <= progress <= 1:
        return None, problem
    return progress, None


def _parse_seed(text: str) -> tuple[int | None, Problem | None]:
    """Parse seed, which must be a whole number.

    Args:
        text: The value from the row, not blank.

    Returns:
        ``(seed, None)`` if valid, else ``(None, error)``.

    Examples:
        >>> _parse_seed("42")
        (42, None)
        >>> _parse_seed("4.2")
        (None, Problem('seed', "seed must be a whole number, not '4.2'.",
        'error'))
    """
    try:
        return int(text), None
    except ValueError:
        return None, Problem("seed", f"seed must be a whole number, not {text!r}.")


_PAIR_WARNING = (
    "pair_id is missing, so this trial cannot be paired and will not be used "
    "in any comparison. Give both trials of a pair the same pair_id."
)

# Fields whose text is checked and converted. Other fields stay as text.
_PARSERS: dict[str, Callable[[str], tuple[object, Problem | None]]] = {
    "source": _parse_source,
    "timestamp": _parse_timestamp,
    "success": _parse_success,
    "progress": _parse_progress,
    "seed": _parse_seed,
}
