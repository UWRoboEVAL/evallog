"""Atomic file writers shared by the report writers.

A file is written to a temporary file beside the target and then moved into
place, so a failed write never leaves a partial file.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def write_bytes_atomic(path: Path, payload: bytes) -> Path:
    """Write ``payload`` to ``path`` via a temporary file in the same directory.

    Args:
        path: Destination file path.
        payload: Raw bytes to write atomically.

    Returns:
        Resolved ``Path`` written to disk.

    Raises:
        OSError: If directory creation, temporary write, or ``os.replace``
            fails.

    Side effects:
        Creates missing parent directories, writes a temporary file beside
        ``path``, atomically replaces ``path`` via ``os.replace``, and deletes
        the temporary file if an error occurs before replacement.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target.parent,
            prefix=f".{target.stem}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(payload)
        os.replace(tmp_path, target)
    except BaseException:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return target


def write_text_atomic(path: Path, content: str) -> Path:
    """Write UTF-8 text atomically to ``path``.

    Args:
        path: Destination file path.
        content: UTF-8 string payload.

    Returns:
        ``Path`` to the written file.

    Raises:
        OSError: If creating directories or replacing the file fails.

    Side effects:
        Creates parent directories if missing and atomically replaces ``path``
        on disk.
    """
    return write_bytes_atomic(Path(path), content.encode("utf-8"))
