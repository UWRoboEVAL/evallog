"""Read and write the trials of a study in ``trials.csv``.

``CsvTrialStore`` is the only writer of ``trials.csv``. It only appends,
so earlier rows never change, and each append is all or nothing: every
row is checked first, and if any row is bad nothing is written.

Concurrent writers are serialized with an exclusive ``fcntl.flock`` on
``<trials.csv>.lock``. This lock works on Linux and macOS, not Windows.
``fcntl`` is imported only when writing, so reading a study still works
on Windows.
"""

from __future__ import annotations

import contextlib
import csv
import io
import os
import secrets
from collections.abc import Iterable, Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path

from evallog.schema import FIELDS, Trial, parse_trial


class StoreError(Exception):
    """Trials could not be written. Nothing was written.

    Attributes:
        messages: Every reason, one string each.
    """

    def __init__(self, messages: Iterable[str]) -> None:
        """Store every reason and join them into the error text.

        Args:
            messages: Every reason, one string each.
        """
        self.messages: list[str] = list(messages)
        super().__init__("\n".join(self.messages))


def load_trials_from_csv(path: str | Path) -> list[Trial]:
    """Load complete rows from ``trials.csv`` using ``schema.parse_trial``.

    Args:
        path: The ``trials.csv`` file.

    Returns:
        The trials in file order.

    Raises:
        OSError: The file cannot be read.
        ValueError: The file has no header, or a row is invalid. The message
            names the first invalid row.
    """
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


def trial_to_row(trial: Trial) -> dict[str, str]:
    """Return the ``trials.csv`` row for a trial, all values text.

    ``success`` is ``"0"`` or ``"1"``; ``progress`` is ``str(progress)``;
    ``timestamp`` is ISO 8601 in UTC with seconds and ``+00:00``; None is
    ``""``.

    Args:
        trial: A valid trial.

    Returns:
        A dict from each column in ``FIELDS`` to its text.
    """
    row: dict[str, str] = {}
    for field in FIELDS:
        value = getattr(trial, field)
        if value is None:
            row[field] = ""
        elif field == "timestamp":
            row[field] = value.astimezone(UTC).isoformat(timespec="seconds")
        else:
            row[field] = str(value)
    return row


def _text(value: object) -> str | None:
    """Return a row value as text, or None if it is missing or blank.

    Args:
        value: A value of a row; any type.

    Returns:
        The text, with its surrounding spaces kept, or None.
    """
    if value is None:
        return None
    text = value if isinstance(value, str) else str(value)
    return text if text.strip() else None


class CsvTrialStore:
    """Append-only access to one study's ``trials.csv``."""

    def __init__(self, path: str | Path, study_id: str) -> None:
        """Remember the file and the study; nothing is opened yet.

        Args:
            path: The study's ``trials.csv``.
            study_id: The ID written in every appended row.
        """
        self.path = Path(path)
        self.study_id = study_id
        self.lock_path = Path(f"{self.path}.lock")

    def read_all(self) -> list[Trial]:
        """Return every trial in file order.

        Returns:
            The trials in file order.

        Raises:
            OSError: The file cannot be read.
            ValueError: The file has no header, or a row is invalid.
        """
        return load_trials_from_csv(self.path)

    def append(self, row: Mapping[str, object]) -> Trial:
        """Append one trial; see ``append_many``.

        Args:
            row: One trial; a missing value is None, blank or absent.

        Returns:
            The appended trial.

        Raises:
            StoreError: With every problem found. ``trials.csv`` is not changed.

        Side effects:
            Takes the lock and writes to ``trials.csv``, as ``append_many``.
        """
        return self.append_many([row])[0]

    def append_many(self, rows: Iterable[Mapping[str, object]]) -> list[Trial]:
        """Check and append trials, all or nothing.

        Each row is filled in first: ``study_id`` is always set to this
        study's ID, a missing ``trial_id`` becomes
        ``"<study_id>-<8 hex digits>"``, and a missing ``timestamp`` becomes
        the current UTC time. Every filled row is then checked with
        ``schema.parse_trial``, and a ``trial_id`` already in the file or
        repeated in the batch is rejected.

        Args:
            rows: The trials; a missing value is None, blank or absent.

        Returns:
            The appended trials, in the order given.

        Raises:
            StoreError: With every problem found. ``trials.csv`` is not
                changed.

        Side effects:
            Takes an exclusive lock on ``<trials.csv>.lock``, waiting for other
            writers, and appends the rows to ``trials.csv``.
        """
        rows = list(rows)
        with self._locked():
            existing_ids = self._check_file_and_read_ids()
            now = datetime.now(UTC).isoformat(timespec="seconds")
            trials: list[Trial] = []
            errors: list[str] = []
            seen: dict[str, int] = {}
            for number, raw in enumerate(rows, start=1):
                filled = self._fill(raw, now)
                trial, problems = parse_trial(filled)
                errors.extend(
                    f"Row {number}: {p.message}"
                    for p in problems
                    if p.severity == "error"
                )
                trial_id = filled["trial_id"].strip()
                if trial_id in existing_ids:
                    errors.append(
                        f"Row {number}: trial_id {trial_id!r} is already in "
                        f"{self.path.name}."
                    )
                elif trial_id in seen:
                    errors.append(
                        f"Row {number}: trial_id {trial_id!r} repeats row "
                        f"{seen[trial_id]}."
                    )
                else:
                    seen[trial_id] = number
                if trial is not None:
                    trials.append(trial)
            if errors:
                raise StoreError(errors)
            if trials:
                self._write(trials)
        return trials

    def _fill(self, raw: Mapping[str, object], now: str) -> dict[str, str]:
        """Return a copy of a row as text, with the store's fields filled in.

        Args:
            raw: One row as given by the caller. It is not changed.
            now: The timestamp to use if the row has none.

        Returns:
            The filled row, without its blank values.
        """
        filled = {
            str(key): text
            for key, value in raw.items()
            if (text := _text(value)) is not None
        }
        filled["study_id"] = self.study_id
        if "trial_id" not in filled:
            filled["trial_id"] = f"{self.study_id}-{secrets.token_hex(4)}"
        filled.setdefault("timestamp", now)
        return filled

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        """Hold an exclusive lock on ``<trials.csv>.lock``.

        Yields:
            Nothing; the lock is held inside the ``with`` block.

        Raises:
            ModuleNotFoundError: On Windows, which has no ``fcntl``.
            OSError: The lock file cannot be opened.

        Side effects:
            Creates the lock file if needed, waits until no other writer holds
            the lock, and releases it at the end. The file stays.
        """
        import fcntl  # Linux and macOS only; see the module docstring.

        with open(self.lock_path, "a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _check_file_and_read_ids(self) -> set[str]:
        """Check that ``trials.csv`` can be appended to; return its trial IDs.

        Returns:
            Every ``trial_id`` in the file.

        Raises:
            StoreError: The file is missing, has another header, or does not end
                with a newline.
        """
        if not self.path.is_file():
            raise StoreError([f"{self.path} does not exist."])
        with self.path.open(newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            header = next(reader, None)
            if header is None or tuple(header) != FIELDS:
                raise StoreError(
                    [f"{self.path} must start with the header: {','.join(FIELDS)}"]
                )
            index = FIELDS.index("trial_id")
            ids = {line[index].strip() for line in reader if len(line) > index}
        with self.path.open("rb") as handle:
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) != b"\n":
                message = (
                    f"{self.path} does not end with a newline; its last row "
                    "may be incomplete. Fix the file before adding trials."
                )
                raise StoreError([message])
        return ids

    def _write(self, trials: list[Trial]) -> None:
        """Append rows in one write and fsync; undo a partial write on failure.

        Args:
            trials: The trials to append, already checked.

        Raises:
            StoreError: The write failed. The file is back at its old size.

        Side effects:
            Appends to ``trials.csv`` and forces the data to disk. The caller must
            hold the lock.
        """
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=FIELDS, lineterminator="\n")
        writer.writerows(trial_to_row(trial) for trial in trials)
        data = buffer.getvalue().encode("utf-8")

        # A raw descriptor, not a buffered file: a buffered file's truncate()
        # flushes first, so after a failed write it could fail again instead
        # of undoing the partial rows.
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND)
        try:
            original_size = os.fstat(fd).st_size
            try:
                view = memoryview(data)
                while view:  # one write; loop only if the OS writes part of it
                    view = view[os.write(fd, view) :]
                os.fsync(fd)
            except BaseException as exc:
                os.ftruncate(fd, original_size)
                os.fsync(fd)
                if isinstance(exc, OSError):
                    raise StoreError(
                        [f"Could not write to {self.path}: {exc}. Nothing was added."]
                    ) from exc
                raise
        finally:
            os.close(fd)
