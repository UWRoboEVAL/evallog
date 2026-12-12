"""Read RoboArena evaluation sessions as trials.

A RoboArena data dump has one folder per session, each with a
``metadata.yaml`` file. Every policy in a session becomes one trial:

- ``success`` is ``binary_success`` and ``progress`` is ``partial_success``.
- ``pair_id`` is the session folder name, so the policies of one session
  form pairs.
- ``timestamp`` is ``session_completion_timestamp``.
- ``evaluator`` is ``evaluation_location``. The evaluator's name or email
  address is not copied.

Each session has its own free-text instruction, so all trials go under one
task that the user names, such as ``roboarena``.
"""

from pathlib import Path

import pandas as pd
import yaml

SESSION_FILE = "metadata.yaml"


def session_files(folder: str | Path) -> list[Path]:
    """Return every session file in a RoboArena dump.

    Args:
        folder: The dump folder, or its ``evaluation_sessions`` folder.

    Returns:
        The ``metadata.yaml`` files in the folder and its subfolders,
        sorted by path.
    """
    return sorted(Path(folder).rglob(SESSION_FILE))


def as_text(value: object) -> str:
    """Return a YAML value as text, or an empty string if it is missing.

    Args:
        value: A value from a session file, such as ``1`` or ``0.5``.

    Returns:
        The value as text, such as ``"1"`` or ``"0.5"``.
    """
    if value is None:
        return ""
    return str(value)


def policy_row(session: dict, policy: dict, pair_id: str, task: str) -> dict:
    """Turn one policy of a session into one trial row.

    Args:
        session: The whole session file.
        policy: One entry under ``policies``.
        pair_id: The session folder name.
        task: The task for the trial.

    Returns:
        One trial row, as text.
    """
    return {
        "source": "roboarena",
        "policy": as_text(policy.get("policy_name")),
        "task": task,
        "success": as_text(policy.get("binary_success")),
        "progress": as_text(policy.get("partial_success")),
        "pair_id": pair_id,
        "evaluator": as_text(session.get("evaluation_location")),
        "timestamp": as_text(session.get("session_completion_timestamp")),
    }


def read_session(path: Path, task: str) -> list[dict]:
    """Turn one session file into one row per policy.

    Args:
        path: A session's ``metadata.yaml``.
        task: The task for every trial.

    Returns:
        One row per policy, as text, in the order of the policy letters
        (A, B, C, ...).

    Raises:
        ValueError: The file is not a valid session file, for example it
            has no policies.
        OSError: The file cannot be read.
    """
    text = path.read_text(encoding="utf-8")
    pair_id = path.parent.name
    try:
        session = yaml.safe_load(text)
        policies = session["policies"]
        rows = [
            policy_row(session, policies[letter], pair_id, task)
            for letter in sorted(policies)
        ]
    # YAMLError: not YAML. KeyError: no policies.
    # TypeError or AttributeError: a part is not a mapping, such as an empty file.
    except (yaml.YAMLError, KeyError, TypeError, AttributeError) as err:
        raise ValueError(f"{path} is not a valid RoboArena session file") from err
    return rows


def read_roboarena(folder: str | Path, task: str) -> pd.DataFrame:
    """Read every session in a RoboArena dump as trials.

    Args:
        folder: The dump folder, or its ``evaluation_sessions`` folder.
        task: The task for every trial, such as ``roboarena``.

    Returns:
        One row per policy in each session, as text, oldest session first.

    Raises:
        ValueError: The folder has no trials, or a session file is invalid.
        OSError: A session file cannot be read.
    """
    rows = []
    for path in session_files(folder):
        rows += read_session(path, task)
    if not rows:
        raise ValueError(f"No RoboArena trials in {folder}")

    table = pd.DataFrame(rows)
    # The times are all ISO 8601 in UTC, so text order is time order.
    # Policies of the same session keep their order.
    return table.sort_values("timestamp", kind="stable", ignore_index=True)
