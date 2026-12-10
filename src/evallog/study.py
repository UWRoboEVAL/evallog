"""Study settings: load them, check them, and verify they did not change.

A study folder holds:

* ``study.yaml``: the fixed settings (``StudyConfig``).
* ``study.yaml.sha256``: the fingerprint of those settings, written when
  the study is created.
* ``trials.csv``: the trials (see ``evallog.store``).

The fingerprint is the SHA-256 of the parsed settings as canonical JSON,
not of the file bytes, so editing a comment or the spacing in
``study.yaml`` is not a change, but editing a value is.

Every component reads a study through ``load_verified_study``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import yaml

from evallog.schema import Trial
from evallog.store import load_trials_from_csv

METRICS: tuple[str, ...] = ("success", "progress")
CORRECTIONS: tuple[str, ...] = ("fwer", "fdr")

# Settings that have a default; a new study fills in the ones not given.
DEFAULTS: dict[str, object] = {
    "metric": "success",
    "alpha": 0.05,
    "delta": 0.10,
    "max_trials": 100,
    "correction": "fwer",
}

SETTINGS_FILE = "study.yaml"
FINGERPRINT_FILE = "study.yaml.sha256"
TRIALS_FILE = "trials.csv"


class StudyError(Exception):
    """A study cannot be created or read (missing, changed or invalid)."""


def _is_plain_int(value: object) -> bool:
    """Return True for integers, excluding bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_non_empty_unique(items: Sequence[str], label: str) -> tuple[str, ...]:
    """Validate a non-empty sequence of distinct non-blank names."""
    cleaned = tuple(item.strip() for item in items)
    if not cleaned or any(not item for item in cleaned):
        raise ValueError(f"{label} must contain one or more non-empty names.")
    if len(set(cleaned)) != len(cleaned):
        raise ValueError(f"{label} must not contain repeated names.")
    return cleaned


@dataclass(frozen=True)
class StudyConfig:
    """Fixed settings for an evaluation study (from ``study.yaml``)."""

    study_id: str
    baseline: str
    policies: tuple[str, ...]
    tasks: tuple[str, ...]
    metric: Literal["success", "progress"] = "success"
    alpha: float = 0.05
    delta: float = 0.10
    max_trials: int = 100
    correction: Literal["fwer", "fdr"] = "fwer"

    def __post_init__(self) -> None:
        study_id = self.study_id.strip()
        baseline = self.baseline.strip()
        if not study_id:
            raise ValueError("study_id must not be empty.")
        if not baseline:
            raise ValueError("baseline must not be empty.")

        policies = _validate_non_empty_unique(self.policies, "policies")
        tasks = _validate_non_empty_unique(self.tasks, "tasks")
        if baseline in policies:
            raise ValueError("baseline must not appear in policies.")
        if self.metric not in METRICS:
            raise ValueError(
                f"metric must be 'success' or 'progress', not {self.metric!r}."
            )
        if not (0 < self.alpha <= 0.20):
            raise ValueError(
                f"alpha must be > 0 and <= 0.20, not {self.alpha!r}."
            )
        if not (0 < self.delta < 1):
            raise ValueError(f"delta must be > 0 and < 1, not {self.delta!r}.")
        if not _is_plain_int(self.max_trials) or self.max_trials < 1:
            raise ValueError(
                f"max_trials must be an integer >= 1, not {self.max_trials!r}."
            )
        if self.correction not in CORRECTIONS:
            raise ValueError(
                f"correction must be 'fwer' or 'fdr', not {self.correction!r}."
            )

        object.__setattr__(self, "study_id", study_id)
        object.__setattr__(self, "baseline", baseline)
        object.__setattr__(self, "policies", policies)
        object.__setattr__(self, "tasks", tasks)

    @property
    def comparisons(self) -> tuple[tuple[str, str], ...]:
        """Return all ``(policy, task)`` pairs compared against baseline."""
        return tuple(
            (policy, task) for policy in self.policies for task in self.tasks
        )


def _as_name_list(value: object, field: str) -> tuple[str, ...]:
    """Extract a YAML list of policy or task names without iterating strings."""
    if value is None:
        return ()
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise TypeError(f"{field} in study.yaml must be a list of names.")
    return tuple(str(item) for item in value)


def _as_float(value: object, field: str) -> float:
    """Convert a YAML numeric value to float, raising ValueError on bad input."""
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} must be a number, not {value!r}.")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a number, not {value!r}.") from exc


def load_study_config(path: str | Path) -> StudyConfig:
    """Load and validate ``study.yaml`` into a ``StudyConfig``."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"study.yaml must contain a mapping: {path}")

    return StudyConfig(
        study_id=str(raw.get("study_id") or ""),
        baseline=str(raw.get("baseline") or ""),
        policies=_as_name_list(raw.get("policies"), "policies"),
        tasks=_as_name_list(raw.get("tasks"), "tasks"),
        metric=raw.get("metric", DEFAULTS["metric"]),
        alpha=_as_float(raw.get("alpha", DEFAULTS["alpha"]), "alpha"),
        delta=_as_float(raw.get("delta", DEFAULTS["delta"]), "delta"),
        max_trials=raw.get("max_trials", DEFAULTS["max_trials"]),
        correction=raw.get("correction", DEFAULTS["correction"]),
    )


def settings_dict(config: StudyConfig) -> dict[str, object]:
    """Return the settings as a plain dict (lists, not tuples), in field order."""
    return {
        key: list(value) if isinstance(value, tuple) else value
        for key, value in asdict(config).items()
    }


def compute_fingerprint(config: StudyConfig) -> str:
    """Return the SHA-256 hex digest of the parsed settings as canonical JSON.

    Canonical JSON is ``json.dumps(settings, sort_keys=True)``. It depends
    only on the values, so comments, spacing, key order and number spelling
    in ``study.yaml`` (``0.05`` vs ``0.050``) do not change it.
    """
    canonical = json.dumps(settings_dict(config), sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_study_fingerprint(study_dir: str | Path) -> StudyConfig:
    """Load ``study.yaml`` and check it against ``study.yaml.sha256``.

    Returns:
        The verified settings.

    Raises:
        StudyError: ``study.yaml`` is missing or invalid, or the fingerprint
            file is missing or does not match.
    """
    root = Path(study_dir)
    settings_path = root / SETTINGS_FILE
    if not settings_path.is_file():
        raise StudyError(f"Missing {SETTINGS_FILE} in {root}.")
    try:
        config = load_study_config(settings_path)
    except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
        raise StudyError(f"Invalid {SETTINGS_FILE} in {root}: {exc}") from exc

    fp_path = root / FINGERPRINT_FILE
    if fp_path.is_file():
        raw = fp_path.read_text(encoding="utf-8").strip()
        expected = raw.split()[0].lower() if raw else ""
        if expected == compute_fingerprint(config):
            return config
        reason = f"{FINGERPRINT_FILE} does not match"
    else:
        reason = f"{FINGERPRINT_FILE} is missing"
    raise StudyError(
        f"The settings in {settings_path} changed after the study was created "
        f"({reason}). Settings are fixed; create a new study instead "
        "(evallog init)."
    )


def load_verified_study(study_dir: str | Path) -> tuple[StudyConfig, list[Trial], Path]:
    """Load and validate ``study.yaml`` and ``trials.csv`` from ``study_dir``."""
    root = Path(study_dir)
    if not root.is_dir():
        raise StudyError(f"Study folder does not exist: {root}")

    config = verify_study_fingerprint(root)

    if config.correction == "fdr":
        raise StudyError(
            "Correction method 'fdr' is not supported yet; use 'fwer'."
        )

    trials_path = root / TRIALS_FILE
    if not trials_path.is_file():
        raise StudyError(f"Missing {TRIALS_FILE} in {root}.")
    try:
        trials = load_trials_from_csv(trials_path)
    except (OSError, ValueError, TypeError) as exc:
        raise StudyError(f"Invalid {TRIALS_FILE} in {root}: {exc}") from exc

    return config, trials, root
