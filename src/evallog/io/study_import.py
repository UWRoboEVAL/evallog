"""Import trials into a study, from a CSV file or a RoboArena dump.

An import takes these steps, in order:

1. Refuse a file that was already imported into the study.
2. Read the trials and check each row with the trial rules in ``schema.py``
   and the study rules in ``logger.py``, the same rules as ``evallog add``.
   A row is rejected too if its ``trial_id`` is already used.
3. Save the rejected rows, with their reasons, next to the file.
4. Add all valid rows to the study's ``trials.csv`` at once.
5. If any row was added, remember the file, so it is not imported twice.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from evallog import schema
from evallog.io.csv_import import check_rows, read_trial_csv
from evallog.io.roboarena import read_roboarena, session_files
from evallog.logger import check_against_study
from evallog.store import CsvTrialStore
from evallog.study import TRIALS_FILE, StudyConfig, load_verified_study

# One line per imported file: its SHA-256 and its name.
IMPORTS_FILE = "imports.txt"

FORMATS = ("csv", "roboarena")


@dataclass
class ImportCounts:
    """What one import did.

    Attributes:
        imported: The number of rows added to the study.
        rejected: The number of rows not added, each with a reason.
        rejected_file: Where the rejected rows were saved, or None if no
            row was rejected.
    """

    imported: int
    rejected: int
    rejected_file: Path | None


def check_row_in_study(
    row: dict,
    config: StudyConfig,
    used_ids: set[str],
) -> str | None:
    """Check one row with the trial rules, then check it fits the study.

    The study rules are the same as for ``evallog add``: the policy and task
    must be in the study, and if the study compares progress, the row needs
    a progress value.

    Args:
        row: One row, as text.
        config: The study settings.
        used_ids: The trial IDs in the study and in earlier valid rows.
            A new trial ID is added to it.

    Returns:
        None if the row is valid, or the reason it is not.
    """
    reason = schema.check_row(row)
    if reason is not None:
        return reason
    problems = check_against_study(row, config)
    if problems:
        return " ".join(problems)
    return check_new_trial_id(row, used_ids)


def check_new_trial_id(row: dict, used_ids: set[str]) -> str | None:
    """Check that the row's trial_id is not used yet, then record it as used.

    A row without a trial_id is fine: it gets a new one when it is saved.

    Args:
        row: One row, as text.
        used_ids: The trial IDs in the study and in earlier valid rows.
            A new ID is added to it.

    Returns:
        None if the trial_id is new or missing, or the reason it is used.
    """
    trial_id = row.get("trial_id", "").strip()
    if trial_id == "":
        return None
    if trial_id in used_ids:
        return f"trial_id {trial_id!r} is already in the study or an earlier row"
    used_ids.add(trial_id)
    return None


def input_hash(path: Path) -> str:
    """Return the SHA-256 of a file, or of all session files in a folder.

    Args:
        path: A trial CSV file, or a RoboArena dump folder.

    Returns:
        64 hex digits. The same contents give the same digest, whatever
        the name.
    """
    files = session_files(path) if path.is_dir() else [path]
    digest = hashlib.sha256()
    for file in files:
        digest.update(file.read_bytes())
    return digest.hexdigest()


def already_imported(folder: Path, digest: str) -> bool:
    """Return True if a file with this SHA-256 was imported into the study.

    Args:
        folder: The study folder.
        digest: The SHA-256 of the file.

    Returns:
        True if the study's import record lists the digest.
    """
    record = folder / IMPORTS_FILE
    if not record.is_file():
        return False
    return digest in record.read_text(encoding="utf-8")


def remember_import(folder: Path, digest: str, name: str) -> None:
    """Add a line for the file to the study's ``imports.txt``.

    Args:
        folder: The study folder.
        digest: The SHA-256 of the file.
        name: The file name, so a person reading the record knows the file.
    """
    with (folder / IMPORTS_FILE).open("a", encoding="utf-8") as record:
        record.write(f"{digest}  {name}\n")


def import_to_study(
    path: str | Path,
    study_dir: str | Path,
    aliases: dict[str, str] | None = None,
    renames: dict[str, str] | None = None,
    file_format: str = "csv",
    task: str | None = None,
) -> ImportCounts:
    """Import trials into a study, from a CSV file or a RoboArena dump.

    Valid rows are added in their order, all at once. Rejected rows are
    saved, with a ``reason`` column, next to the file: ``data/trials.csv``
    gives ``data/trials.rejected.csv``. A file is only remembered as
    imported when at least one row was added, so a file whose rows were all
    rejected can be imported again, for example with an alias file.

    Args:
        path: The trial CSV file, or the RoboArena dump folder.
        study_dir: The study folder, made by ``evallog init``.
        aliases: Policy aliases, from ``read_aliases``.
        renames: Column renames for a CSV file, such as
            ``{"result": "success"}``.
        file_format: ``csv`` or ``roboarena``.
        task: The task for every RoboArena trial, such as ``roboarena``.

    Returns:
        How many rows were imported and rejected.

    Raises:
        StudyError: The study is missing or invalid, or its settings
            changed. Nothing was added.
        ValueError: The format is unknown, a RoboArena import has no task,
            or the file was already imported. Or the file cannot be used:
            it is empty, a column is missing or appears twice, or a
            RoboArena session file is missing or invalid. Nothing was added.
        StoreError: The rows could not be written. Nothing was added.
        OSError: The file cannot be read, or the rejected rows cannot be
            saved. Nothing was added.
    """
    if file_format not in FORMATS:
        raise ValueError(f"The format must be csv or roboarena, not {file_format!r}")
    if file_format == "roboarena" and not task:
        raise ValueError("RoboArena trials need a task name, such as roboarena")

    path = Path(path)
    # "." and ".." have no file name, which the rejected file and the
    # import record need, so use the full path for them.
    if path.name in ("", ".."):
        path = path.resolve()
    config, trials, folder = load_verified_study(study_dir)

    digest = input_hash(path)
    if already_imported(folder, digest):
        raise ValueError(
            f"{path} was already imported into the study {config.study_id}"
        )

    if file_format == "roboarena":
        table = read_roboarena(path, task)
    else:
        table = read_trial_csv(path, renames)

    # check_row_in_study adds the trial_id of each valid row to used_ids,
    # so a later row with the same trial_id is rejected.
    used_ids = {trial.trial_id for trial in trials}
    result = check_rows(
        table,
        metric=config.metric,
        aliases=aliases,
        check_row=lambda row: check_row_in_study(row, config, used_ids),
    )

    rejected_file = None
    if len(result.rejected) > 0:
        # data/trials.csv -> data/trials.rejected.csv
        rejected_file = path.with_name(f"{path.stem}.rejected.csv")
        result.rejected.to_csv(rejected_file, index=False)

    store = CsvTrialStore(folder / TRIALS_FILE, config.study_id)
    store.append_many(result.valid.to_dict("records"))

    # Only remember the file if rows were added, so it can be tried again.
    if len(result.valid) > 0:
        remember_import(folder, digest, path.name)

    return ImportCounts(
        imported=len(result.valid),
        rejected=len(result.rejected),
        rejected_file=rejected_file,
    )
