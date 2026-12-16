"""Check one trial against its study and log it (LOG-1, LOG-5, LOG-6, LOG-7).

``log_trial`` is the one way to record a trial, used by both ``evallog
add`` and Python scripts, so the CLI and the API check and write a trial
in exactly the same way (LOG-7).

Checks come in two kinds:

* Errors reject the trial and nothing is written: the row rules in
  ``schema.py`` (``find_problems``) and the study rules here
  (``check_against_study``, LOG-1).
* Warnings keep the trial: a missing ``pair_id`` (from ``schema.py``), and
  a repeated trial or mismatched conditions in a pair (``pair_warnings``,
  LOG-5 and LOG-6). The Statistics engine decides which trials it uses.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from evallog.schema import Trial, find_problems
from evallog.store import CsvTrialStore
from evallog.study import TRIALS_FILE, StudyConfig, load_verified_study


@dataclass(frozen=True)
class LogResult:
    """A logged trial and the warnings about it."""

    trial: Trial
    warnings: tuple[str, ...]


class LogError(Exception):
    """The trial is invalid and was not logged.

    Attributes:
        messages: Every problem with the trial, one string each.
    """

    def __init__(self, messages: Iterable[str]) -> None:
        """Store every problem and join them into the error text.

        Args:
            messages: Every problem with the trial, one string each.
        """
        self.messages: list[str] = list(messages)
        super().__init__("\n".join(self.messages))


def _text(row: Mapping[str, object], field: str) -> str | None:
    """Return a field as stripped text, or None if it is missing or blank.

    Args:
        row: One trial.
        field: The column to read.

    Returns:
        The text without surrounding spaces, or None.
    """
    value = row.get(field)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def check_against_study(row: Mapping[str, object], config: StudyConfig) -> list[str]:
    """Return every way a trial does not fit its study (LOG-1).

    * The policy must be the baseline or one of ``config.policies``.
    * The task must be one of ``config.tasks``.
    * If the study's metric is ``progress``, ``progress`` must be present.

    A missing policy or task is not reported here; ``schema.find_problems``
    already reports it. Each message says what is allowed.

    Args:
        row: One trial. Values may be text or numbers.
        config: The settings of the study.

    Returns:
        One message per problem; an empty list if the trial fits.
    """
    problems: list[str] = []

    policy = _text(row, "policy")
    allowed_policies = (config.baseline, *config.policies)
    if policy is not None and policy not in allowed_policies:
        problems.append(
            f"policy {policy!r} is not in this study. Use the baseline "
            f"{config.baseline} or one of the policies: {', '.join(config.policies)}."
        )

    task = _text(row, "task")
    if task is not None and task not in config.tasks:
        problems.append(
            f"task {task!r} is not in this study. "
            f"Use one of: {', '.join(config.tasks)}."
        )

    if config.metric == "progress" and _text(row, "progress") is None:
        problems.append(
            "progress is missing. This study's metric is progress, "
            "so give a number from 0 to 1."
        )
    return problems


def pair_warnings(trial: Trial, existing: list[Trial]) -> list[str]:
    """Return warnings about a trial's pair, given the study's earlier trials.

    Only trials with the same task and ``pair_id`` are compared. A trial
    without ``pair_id`` gets no warning here (``schema.py`` already warns).

    * LOG-5: the same policy already has a trial in this pair. It is a
      repeat; the Statistics engine uses the first one.
    * LOG-6: a trial of another policy in this pair has a different
      ``condition_id``. The same policy's own repeats are covered by LOG-5.

    Args:
        trial: The new trial.
        existing: The trials that were in the study before it.

    Returns:
        At most two messages: the repeat, then the mismatched conditions.
    """
    if trial.pair_id is None:
        return []
    same_pair = [
        other
        for other in existing
        if other.task == trial.task and other.pair_id == trial.pair_id
    ]
    warnings: list[str] = []

    repeats = [other for other in same_pair if other.policy == trial.policy]
    if repeats:
        warnings.append(
            f"This is a repeat: {trial.policy} already has a trial for task "
            f"{trial.task} with pair_id {trial.pair_id} ({repeats[0].trial_id}). "
            "The Statistics engine uses the first one and ignores this one."
        )

    mismatched = [
        other
        for other in same_pair
        if other.policy != trial.policy and other.condition_id != trial.condition_id
    ]
    if mismatched:
        others = ", ".join(
            f"{other.policy} ({other.trial_id}) has {other.condition_id or 'none'}"
            for other in mismatched
        )
        warnings.append(
            f"The conditions in pair {trial.pair_id} do not match: this trial "
            f"has condition_id {trial.condition_id or 'none'}, but {others}. "
            "Both trials of a pair should start from the same condition."
        )
    return warnings


def log_trial(study_dir: str | Path, row: Mapping[str, object]) -> LogResult:
    """Check one trial and append it to the study's ``trials.csv`` (LOG-7).

    1. Load the study, checking its fingerprint.
    2. Check the row with ``schema.find_problems(complete=False)`` and
       ``check_against_study``. If any error, write nothing.
    3. Append the row through ``CsvTrialStore``, which fills in
       ``trial_id``, ``study_id`` and a missing ``timestamp``.
    4. Collect the warnings: from ``schema.py``, then from
       ``pair_warnings`` against the trials read before the append.

    Args:
        study_dir: The study folder.
        row: One trial. Values may be text or numbers; None or blank means
            missing.

    Returns:
        The logged trial and its warnings.

    Raises:
        StudyError: The study is missing, invalid or changed.
        LogError: The trial is invalid; ``messages`` holds every problem.
        StoreError: The trial could not be written (for example, its
            ``trial_id`` is already in the study).

    Side effects:
        Takes the lock of ``trials.csv`` and appends one row. Nothing is
        written when an error is raised.
    """
    config, existing, root = load_verified_study(study_dir)

    entry = {
        str(key): value if isinstance(value, str) else str(value)
        for key, value in row.items()
        if value is not None
    }
    problems = find_problems(entry, complete=False)
    errors = [p.message for p in problems if p.severity == "error"]
    errors += check_against_study(entry, config)
    if errors:
        raise LogError(errors)

    trial = CsvTrialStore(root / TRIALS_FILE, config.study_id).append(entry)

    warnings = [p.message for p in problems if p.severity == "warning"]
    warnings += pair_warnings(trial, existing)
    return LogResult(trial=trial, warnings=tuple(warnings))
