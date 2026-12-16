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

import csv
import hashlib
import io
import json
import os
import re
import secrets
import shutil
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import yaml

from evallog.schema import FIELDS, Trial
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


SETTING_NAMES: tuple[str, ...] = (
    "study_id",
    "baseline",
    "policies",
    "tasks",
    *DEFAULTS,
)

# One plain-language line written above each setting in a new study.yaml.
_SETTING_COMMENTS: dict[str, str] = {
    "study_id": "Unique name of this evaluation study.",
    "baseline": "Baseline policy that all other policies are compared against.",
    "policies": "Candidate policies to compare against the baseline.",
    "tasks": "Tasks included in this study.",
    "metric": (
        "Outcome metric compared across paired trials: "
        "success (0/1) or progress (0 to 1)."
    ),
    "alpha": (
        "Maximum false-conclusion rate allowed across all comparisons "
        "together (0 < alpha <= 0.20)."
    ),
    "delta": (
        "Smallest difference in metric that is practically meaningful (0 < delta < 1)."
    ),
    "max_trials": (
        "Maximum number of complete pairs evaluated per comparison before "
        "stopping as inconclusive."
    ),
    "correction": "Multiple-comparison error control method: fwer (Bonferroni) or fdr.",
}

_STUDY_NAME = re.compile(r"[A-Za-z0-9._-]+")


class StudyError(Exception):
    """A study cannot be created or read (missing, changed or invalid).

    Attributes:
        problems: Every problem with the settings, when the error is
            invalid settings; empty for any other error (folder exists,
            fingerprint mismatch, unreadable file).
    """

    def __init__(self, message: str, problems: Sequence[str] = ()) -> None:
        """Store the message and the list of problems.

        Args:
            message: The full error text.
            problems: Every problem with the settings; empty for other errors.
        """
        super().__init__(message)
        self.problems: list[str] = list(problems)


def _is_plain_int(value: object) -> bool:
    """Return True for integers, excluding bool.

    Args:
        value: Any value.

    Returns:
        True only for an int that is not a bool.
    """
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_non_empty_unique(items: Sequence[str], label: str) -> tuple[str, ...]:
    """Validate a non-empty sequence of distinct non-blank names.

    Args:
        items: The names to check.
        label: The setting the names belong to, used in the error text.

    Returns:
        The names with surrounding spaces removed.

    Raises:
        ValueError: There are no names, or a name is blank or repeated.
    """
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
        """Check every setting and remove spaces around the names.

        Raises:
            ValueError: A setting is not allowed. Only the first problem is
                reported; ``validate_settings`` reports all of them.
        """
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
            raise ValueError(f"alpha must be > 0 and <= 0.20, not {self.alpha!r}.")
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
        """Return all ``(policy, task)`` pairs compared against baseline.

        Returns:
            The pairs in study order: every task of the first policy, then every
            task of the next one.
        """
        return tuple((policy, task) for policy in self.policies for task in self.tasks)


def _as_name_list(value: object, field: str) -> tuple[str, ...]:
    """Extract a YAML list of policy or task names without iterating strings.

    Args:
        value: The value from ``study.yaml``.
        field: The setting it belongs to, used in the error text.

    Returns:
        The names as text; an empty tuple if the value is None.

    Raises:
        TypeError: The value is not a list.
    """
    if value is None:
        return ()
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise TypeError(f"{field} in study.yaml must be a list of names.")
    return tuple(str(item) for item in value)


def _as_float(value: object, field: str) -> float:
    """Convert a YAML numeric value to float, raising ValueError on bad input.

    Args:
        value: The value from ``study.yaml``.
        field: The setting it belongs to, used in the error text.

    Returns:
        The value as a float.

    Raises:
        ValueError: The value is missing, a bool, or not a number.
    """
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} must be a number, not {value!r}.")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a number, not {value!r}.") from exc


def load_study_config(path: str | Path) -> StudyConfig:
    """Load and validate ``study.yaml`` into a ``StudyConfig``.

    A setting in ``DEFAULTS`` that is absent takes its default. The fingerprint
    is not checked here; see ``load_verified_study``.

    Args:
        path: The ``study.yaml`` file.

    Returns:
        The settings.

    Raises:
        OSError: The file cannot be read.
        yaml.YAMLError: The file is not valid YAML.
        TypeError: The file is not a mapping, or policies or tasks is not a
            list.
        ValueError: A setting is not allowed.
    """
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
    """Return the settings as a plain dict (lists, not tuples), in field order.

    Args:
        config: The settings of the study.

    Returns:
        A dict from each setting name to its value.
    """
    return {
        key: list(value) if isinstance(value, tuple) else value
        for key, value in asdict(config).items()
    }


def compute_fingerprint(config: StudyConfig) -> str:
    """Return the SHA-256 hex digest of the parsed settings as canonical JSON.

    Canonical JSON is ``json.dumps(settings, sort_keys=True)``. It depends
    only on the values, so comments, spacing, key order and number spelling
    in ``study.yaml`` (``0.05`` vs ``0.050``) do not change it.

    Args:
        config: The settings of the study.

    Returns:
        The digest as 64 hex digits.
    """
    canonical = json.dumps(settings_dict(config), sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_study_fingerprint(study_dir: str | Path) -> StudyConfig:
    """Load ``study.yaml`` and check it against ``study.yaml.sha256``.

    Args:
        study_dir: The study folder.

    Returns:
        The verified settings.

    Raises:
        StudyError: ``study.yaml`` is missing or invalid, or the fingerprint
            file is missing or does not match.
        OSError: The fingerprint file cannot be read.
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
    """Load and validate ``study.yaml`` and ``trials.csv`` from ``study_dir``.

    The fingerprint is checked first, so a changed study is never used.

    Args:
        study_dir: The study folder.

    Returns:
        ``(config, trials, folder)``: the settings, the trials in file order,
        and the study folder as a ``Path``.

    Raises:
        StudyError: The folder or a file is missing, the settings are invalid
            or changed, the correction is ``fdr`` (not supported yet), or
            ``trials.csv`` has an invalid row.
        OSError: The fingerprint file cannot be read.
    """
    root = Path(study_dir)
    if not root.is_dir():
        raise StudyError(f"Study folder does not exist: {root}")

    config = verify_study_fingerprint(root)

    if config.correction == "fdr":
        raise StudyError("Correction method 'fdr' is not supported yet; use 'fwer'.")

    trials_path = root / TRIALS_FILE
    if not trials_path.is_file():
        raise StudyError(f"Missing {TRIALS_FILE} in {root}.")
    try:
        trials = load_trials_from_csv(trials_path)
    except (OSError, ValueError, TypeError) as exc:
        raise StudyError(f"Invalid {TRIALS_FILE} in {root}: {exc}") from exc

    return config, trials, root


def _name_list_problems(value: object, label: str) -> list[str]:
    """Return the problems with a list of policy or task names.

    Args:
        value: The list to check; any type.
        label: The setting it belongs to, used in the messages.

    Returns:
        A list with one message, or an empty list if the names are valid.
    """
    if value is None:
        return [f"{label} is missing. Give one or more names."]
    if isinstance(value, str) or not isinstance(value, Sequence):
        return [f"{label} must be a list of names, not {value!r}."]
    if any(not isinstance(item, str) for item in value):
        return [f"{label} must be a list of text names, not {list(value)!r}."]
    cleaned = [item.strip() for item in value]
    if not cleaned or any(not item for item in cleaned):
        return [f"{label} must contain one or more non-empty names."]
    repeated = sorted({item for item in cleaned if cleaned.count(item) > 1})
    if repeated:
        return [f"{label} must not contain repeated names: {', '.join(repeated)}."]
    return []


def _is_number(value: object) -> bool:
    """Return True for int or float, excluding bool.

    Args:
        value: Any value.

    Returns:
        True only for an int or float that is not a bool.
    """
    return isinstance(value, int | float) and not isinstance(value, bool)


def validate_settings(raw: dict) -> list[str]:
    """Return every problem with a settings dict at once, or ``[]`` if valid.

    Uses the same rules as ``StudyConfig``, plus: the study name
    (``study_id``) must match ``[A-Za-z0-9._-]+`` and not be ``.`` or
    ``..``, because it becomes a folder name; and unknown settings are
    reported, so a typo such as ``alhpa`` is not silently ignored. A
    setting in ``DEFAULTS`` that is absent is valid (it takes the default).

    Args:
        raw: The settings, with the same keys as ``study.yaml``.

    Returns:
        One message per problem, each saying what is allowed.
    """
    problems: list[str] = []

    unknown = [key for key in raw if key not in SETTING_NAMES]
    if unknown:
        problems.append(
            f"Unknown settings: {', '.join(map(repr, unknown))}. "
            f"Allowed: {', '.join(SETTING_NAMES)}."
        )

    name = raw.get("study_id")
    if not isinstance(name, str) or not name.strip():
        problems.append("The study name is missing. Give a name such as libero-10.")
    elif not _STUDY_NAME.fullmatch(name) or name in (".", ".."):
        problems.append(
            "The study name may use only letters, digits, '.', '_' and '-' "
            f"(and may not be '.' or '..'), not {name!r}."
        )

    baseline = raw.get("baseline")
    if not isinstance(baseline, str) or not baseline.strip():
        problems.append("baseline is missing. Give the name of the baseline policy.")
        baseline = None
    else:
        baseline = baseline.strip()

    policies = raw.get("policies")
    problems.extend(_name_list_problems(policies, "policies"))
    problems.extend(_name_list_problems(raw.get("tasks"), "tasks"))
    readable = (
        isinstance(policies, Sequence)
        and not isinstance(policies, str)
        and all(isinstance(p, str) for p in policies)
    )
    if baseline is not None and readable and baseline in (p.strip() for p in policies):
        problems.append(f"baseline {baseline!r} must not also appear in policies.")

    if "metric" in raw and raw["metric"] not in METRICS:
        problems.append(
            f"metric must be 'success' or 'progress', not {raw['metric']!r}."
        )
    if "alpha" in raw:
        alpha = raw["alpha"]
        if not _is_number(alpha) or not 0 < alpha <= 0.20:
            problems.append(f"alpha must be a number > 0 and <= 0.20, not {alpha!r}.")
    if "delta" in raw:
        delta = raw["delta"]
        if not _is_number(delta) or not 0 < delta < 1:
            problems.append(f"delta must be a number > 0 and < 1, not {delta!r}.")
    if "max_trials" in raw:
        max_trials = raw["max_trials"]
        if not _is_plain_int(max_trials) or max_trials < 1:
            problems.append(
                f"max_trials must be a whole number >= 1, not {max_trials!r}."
            )
    if "correction" in raw and raw["correction"] not in CORRECTIONS:
        problems.append(
            f"correction must be 'fwer' or 'fdr', not {raw['correction']!r}."
        )
    return problems


def _settings_yaml(config: StudyConfig) -> str:
    """Return ``study.yaml`` text with one comment line above each setting.

    Args:
        config: The settings of the study.

    Returns:
        The text of the file, ending with a newline.
    """
    lines: list[str] = []
    for key, value in settings_dict(config).items():
        lines.append(f"# {_SETTING_COMMENTS[key]}")
        lines.append(
            yaml.safe_dump(
                {key: value},
                sort_keys=False,
                default_flow_style=False,
                allow_unicode=True,
            ).rstrip("\n")
        )
    return "\n".join(lines) + "\n"


def _trials_header() -> str:
    """Return the ``trials.csv`` header line, in ``schema.FIELDS`` order.

    Returns:
        The header line, ending with a newline.
    """
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerow(FIELDS)
    return buffer.getvalue()


def create_study(
    root: str | Path,
    name: str,
    baseline: str,
    policies: Sequence[str],
    tasks: Sequence[str],
    **options: object,
) -> tuple[Path, StudyConfig, list[str]]:
    """Create the study folder ``root/name`` with fixed settings.

    Settings in ``DEFAULTS`` that are not given (or given as None) are
    filled with their defaults. All settings are checked first; on any
    problem nothing is created. The folder is built under a temporary name
    inside ``root`` and renamed to ``root/name`` only when complete, so a
    crash never leaves a half-made study under the real name.

    The folder holds ``study.yaml`` (a comment line above each setting),
    ``study.yaml.sha256``, ``trials.csv`` with only the header, and an
    empty ``reports/`` folder.

    Args:
        root: The existing folder to create the study in.
        name: The study name, which is also the folder name and study_id.
        baseline: The baseline policy.
        policies: The policies compared against the baseline.
        tasks: The tasks.
        **options: Any of ``metric``, ``alpha``, ``delta``, ``max_trials``,
            ``correction``.

    Returns:
        ``(folder, config, defaults_used)``: the new folder, its settings,
        and the names of the settings that came from ``DEFAULTS``.

    Raises:
        StudyError: The settings are invalid (``problems`` lists every
            problem), ``root`` does not exist, or ``root/name`` exists.
        OSError: The folder could not be written.

    Side effects:
        Creates the study folder and its files. If that fails, the temporary
        folder is removed.
    """
    raw: dict[str, object] = {
        "study_id": name,
        "baseline": baseline,
        "policies": list(policies) if isinstance(policies, list | tuple) else policies,
        "tasks": list(tasks) if isinstance(tasks, list | tuple) else tasks,
    }
    defaults_used: list[str] = []
    for key, default in DEFAULTS.items():
        value = options.get(key)
        if value is None:
            value = default
            defaults_used.append(key)
        raw[key] = value
    raw.update({key: value for key, value in options.items() if key not in DEFAULTS})

    problems = validate_settings(raw)
    if problems:
        listed = "\n".join(f"  - {problem}" for problem in problems)
        raise StudyError(f"Invalid study settings:\n{listed}", problems)

    config = StudyConfig(
        study_id=name,
        baseline=baseline,
        policies=tuple(raw["policies"]),
        tasks=tuple(raw["tasks"]),
        metric=raw["metric"],
        alpha=float(raw["alpha"]),
        delta=float(raw["delta"]),
        max_trials=raw["max_trials"],
        correction=raw["correction"],
    )

    root = Path(root)
    if not root.is_dir():
        raise StudyError(f"The folder {root} does not exist.")
    target = root / config.study_id
    exists_message = (
        f"{target} already exists. Choose another name; "
        "an existing study is never overwritten."
    )
    if target.exists() or target.is_symlink():
        raise StudyError(exists_message)

    staging = root / f".{config.study_id}.creating-{secrets.token_hex(4)}"
    os.mkdir(staging)
    try:
        (staging / SETTINGS_FILE).write_text(_settings_yaml(config), encoding="utf-8")
        (staging / FINGERPRINT_FILE).write_text(
            compute_fingerprint(config) + "\n", encoding="utf-8"
        )
        (staging / TRIALS_FILE).write_text(_trials_header(), encoding="utf-8")
        (staging / "reports").mkdir()
        if load_study_config(staging / SETTINGS_FILE) != config:
            raise StudyError("Internal error: study.yaml did not read back the same.")
        try:
            os.rename(staging, target)
        except OSError as exc:
            if target.exists():
                raise StudyError(exists_message) from exc
            raise
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return target, config, defaults_used


def create_from_file(
    yaml_path: str | Path, root: str | Path, name: str
) -> tuple[Path, StudyConfig, list[str]]:
    """Create a new study named ``name`` with the settings of ``yaml_path``.

    The ``study_id`` in the file is replaced by ``name``; every other
    setting is copied. Settings missing from the file take their defaults.

    Args:
        yaml_path: The ``study.yaml`` to copy from. It is not changed.
        root: The existing folder to create the study in.
        name: The name of the new study.

    Returns:
        ``(folder, config, defaults_used)``, as ``create_study``.

    Raises:
        StudyError: The file cannot be read or holds no settings, or for any
            reason of ``create_study``.
        OSError: The folder could not be written.

    Side effects:
        Creates the study folder and its files, as ``create_study``.
    """
    path = Path(yaml_path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise StudyError(f"Could not read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        problem = f"{path} must hold settings (key: value lines)."
        raise StudyError(f"Invalid study settings:\n  - {problem}", [problem])

    settings = {str(key): value for key, value in raw.items()}
    settings.pop("study_id", None)
    baseline = settings.pop("baseline", None)
    policies = settings.pop("policies", None)
    tasks = settings.pop("tasks", None)
    return create_study(root, name, baseline, policies, tasks, **settings)
