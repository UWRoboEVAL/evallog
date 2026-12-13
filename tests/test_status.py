"""Tests for ``evallog status`` (CLI-1, CLI-2, Interface: replay).

What ``evallog status`` does
----------------------------
``evallog status`` reads a study and says, for each comparison (one new
policy against the baseline on one task), whether it can stop. The work is
done by ``evallog/status.py``:

- ``compute_status(config, trials, *, evaluate=None)`` pairs the trials of
  each comparison, keeps the first ``max_trials`` pairs, calls the engine and
  returns one ``ComparisonStatus`` per comparison, in the order of
  ``config.comparisons``. ``evaluate=None`` means ``evaluate_sequence``.
- ``interval_reset_pair(trajectory)`` returns the pair where the interval
  first gets wider than at the step before, or ``None``.
- ``exit_code(statuses)`` returns 3, 4 or 0.
- ``format_status_table(config, statuses)`` returns the text for people.
- ``status_to_json(config, statuses)`` returns the JSON text for scripts.

The command ``evallog status [--study PATH] [--json]`` (in ``cli.py``) loads
the study, calls these functions, prints, and exits with the exit code. It
never writes a file.

Words used in this file
-----------------------
- pair: one ``PairedTrial``: a baseline trial and a new-policy trial with
  the same ``pair_id`` on the same task.
- comparison: one ``(policy, task)`` of the study.
- K: the number of comparisons in the study. Each comparison is checked at
  alpha / K (Bonferroni).
- step: the interval after the first t pairs (one ``StepRecord``).
- settled: the comparison has a final decision: "new policy is better",
  "baseline is better", "no meaningful difference" or "inconclusive".
  "keep going" and "no data" are open (``OPEN_DECISIONS``).
- row: the line of the table for one comparison. A settled row starts with
  ``STOP``.
- reason: the line under a row. It is ``format_conclusion`` of the status.
- interval reset: a step whose ``lower`` is below, or whose ``upper`` is
  above, the one of the step before.

What this file tests
--------------------
The requirements are in ``design/component_spec.md``, section "Statistics
engine" (Outputs, Failure behavior, Checks CLI-1 and CLI-2, Interface:
replay).

Group 1, ``compute_status``:

- ``test_compute_runs`` (smoke, 1 case): it runs on the bundled sample.
- ``test_one_status_per_comparison`` (one-shot, 1 case): one status per
  comparison, in the order of ``config.comparisons``.
- ``test_passes_settings`` (one-shot, 1 case): the settings of the study
  reach the evaluator, also for comparisons without pairs.
- ``test_pairs_in_timestamp_order`` (one-shot, 1 case): the pairs reach the
  evaluator in the order they were completed, not in file order.
- ``test_cuts_to_max_trials`` (one-shot, 1 case): only the first
  ``max_trials`` pairs reach the evaluator.
- ``test_uses_metric`` (one-shot, 1 case): the metric of the study decides
  the differences.
- ``test_counts_unpaired_and_duplicates`` (one-shot, 1 case): the counts
  reach the status.
- ``test_real_engine_endings`` (one-shot, 6 cases): with the real engine, the
  decision, stopping point and pairs used of six known comparisons.

Group 2, ``interval_reset_pair``:

- ``test_reset_pair`` (8 cases: edge for no steps, one step and unchanged
  bounds; one-shot for the other five): the pair of the first widening.
- ``test_reset_only_at_last_step`` (pattern, 1 case over 75 trajectories):
  with the real engine, a widening can only be at the last step, where a
  rule holds.

Group 3, ``exit_code``:

- ``test_exit_code_cases`` (one-shot, 6 cases): known lists of decisions.
- ``test_exit_code_all_combinations`` (pattern, 1 case over 258 lists): the
  rule holds for every list of 1, 2 or 3 decisions.

Group 4, ``format_status_table``:

- ``test_table_rows`` (one-shot, 1 case): CLI-1: three rows, STOP only on
  the settled one.
- ``test_stop_only_when_settled`` (pattern, 1 case over the 6 decisions).
- ``test_reason_under_row`` (one-shot, 1 case): CLI-1: each row has its
  reason.
- ``test_table_header`` (one-shot, 1 case): the first two lines.
- ``test_warning_counts`` (one-shot, 1 case): unpaired and duplicate counts
  become warnings.
- ``test_warning_reset`` (one-shot, 1 case): an interval that widens at pair
  12 becomes a warning.
- ``test_no_warnings_section`` (one-shot, 1 case): no counts, no
  ``Warnings:`` line.

Group 5, ``status_to_json``:

- ``test_json_top_level`` (one-shot, 1 case): the keys and values of the
  top level.
- ``test_json_comparisons`` (one-shot, 1 case): one object per comparison
  with the twelve keys.
- ``test_json_nulls`` (edge, 1 case): missing values become ``null``.
- ``test_json_reset_pair`` (one-shot, 1 case): ``interval_reset_pair``.

Group 6, the command:

- ``test_cli_runs`` (smoke, 1 case): it runs on a study.
- ``test_cli_exit_codes`` (one-shot, 3 cases, each run plain and with
  ``--json``): CLI-2: exit codes 3, 4 and 0.
- ``test_cli_json_only_json`` (one-shot, 1 case): ``--json`` prints only
  JSON.
- ``test_cli_table_warning`` (one-shot, 1 case): the table shows the
  warning.
- ``test_cli_uses_injected_evaluator`` (one-shot, 1 case): the evaluator in
  ``ctx.obj`` is used, as for ``replay``.
- ``test_cli_default_study_is_cwd`` (one-shot, 1 case): ``--study`` defaults
  to the current folder.
- ``test_cli_refuses`` (edge, 5 cases): study problems give ``Error:`` on
  stderr and exit code 1.
- ``test_cli_engine_error`` (edge, 1 case): an error from the engine gives
  ``Error:`` on stderr and exit code 1, as for ``replay``.
- ``test_cli_bad_option`` (edge, 1 case): an unknown option gives exit code
  2.
- ``test_cli_never_writes`` (one-shot, 1 case): no file changes or appears.
- ``test_cli_empty_study`` (one-shot, 1 case): a study without trials.

Group 7, same answer as replay (spec, Interface: replay):

- ``test_matches_replay_sample`` (one-shot, 1 case): the bundled sample.
- ``test_matches_replay_messy`` (one-shot, 1 case): a study with trials out
  of order, a duplicate and an unpaired trial.

59 cases in 36 tests. The four categories follow the course definitions:
smoke (it runs), one-shot (known input, known output), edge (unusual input,
or input that must be refused) and pattern (a property that must hold for
every input, checked over many inputs).

How the tests choose their inputs
---------------------------------
The real engine and fakes are both used, each where it fits.

- The real engine (``evaluate=None``, or the real command) is used where the
  answer of the engine matters: ``test_compute_runs``,
  ``test_real_engine_endings``, ``test_reset_only_at_last_step``, the
  command tests that do not inject an evaluator, and both replay tests.
  Their studies are small and are built by ``build_three``, ``build_lose``
  and ``build_settled`` below, with trials that are all 0 or all 1 so that the
  ending is known.
- A fake evaluator (``RecordingEvaluator``, or a function) is used where the
  test must know exactly what ``compute_status`` gave to the engine, or needs
  a trajectory that the engine does not give. It is the same way in which
  ``replay`` is tested, and the command takes it from ``obj={"evaluator":
  fake}``.
- Hand-made ``ComparisonStatus`` and ``ComparisonTrajectory`` objects are
  used for the table, the JSON, the exit code and ``interval_reset_pair``.
  An interval reset cannot be made with real data in practice: the interval
  narrows around the true difference, and "no meaningful difference" holds
  before an interval could widen (see the report on ``test_engine.py``).
  So the reset is tested with hand-made trajectories, and
  ``test_reset_only_at_last_step`` shows that real trajectories behave as
  the proof says.

Studies are created in ``tmp_path`` with ``create_study`` and filled with
``log_trial``. Timestamps are made by the test (one minute apart), so the
order of the pairs is known.

Reference values
----------------
The ending of each study is not taken from ``status.py``. The three studies
were run through ``replay_study`` with ``evaluate_sequence`` (the code of
``replay.py`` that exists already) and the endings are written into
``test_real_engine_endings``. The table layout, the JSON keys and the exit
codes are from the design of ``evallog status``; their expected values are
written in the tests.

Not tested here
---------------
- Pairing rules (what a pair, a duplicate or an unpaired trial is): they
  belong to ``extract_paired_trials`` in ``replay.py`` (REP-1). As of
  2026-12-13 no test file covers ``replay.py``; here only the timestamp
  order and the two counts are checked, through ``compute_status``.
- The numbers of the interval: ``tests/stats/test_cs.py``.
- The rules of the engine: ``tests/stats/test_engine.py``.
- The wording of ``format_conclusion`` and the conversion in
  ``status_from_trajectory`` (``report/summary.py``): as of 2026-12-13 no
  test file covers them (``tests/test_summary.py`` tests only
  ``format_alpha_percent``). Here the reason line is only compared with what
  ``format_conclusion`` returns.
- The fingerprint rules: ``tests/test_study.py``. Here a changed
  ``study.yaml`` is only checked to be refused by the command.
- The exact wording of the warning messages. Tests look only for a word
  (``unpaired``, ``duplicate``, ``reset``) and a number.
- The padding and alignment of the table cells.

Run with ``pytest tests/test_status.py``.
"""

import csv
import itertools
import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from click.testing import CliRunner

from evallog.cli import main
from evallog.logger import log_trial
from evallog.replay import (
    DECISION_BASELINE_BETTER,
    DECISION_INCONCLUSIVE,
    DECISION_KEEP_GOING,
    DECISION_NEW_BETTER,
    DECISION_NO_DATA,
    DECISION_NO_DIFF,
    ComparisonTrajectory,
    PairedTrial,
    StepRecord,
    load_sample_study,
    replay_study,
)
from evallog.report import status_from_replay
from evallog.report.summary import OPEN_DECISIONS, ComparisonStatus, format_conclusion
from evallog.schema import FIELDS
from evallog.stats import evaluate_sequence
from evallog.status import (
    compute_status,
    exit_code,
    format_status_table,
    interval_reset_pair,
    status_to_json,
)
from evallog.study import StudyConfig, create_study, load_verified_study

T0 = datetime(2026, 12, 1, tzinfo=UTC)

# The six decisions, and the four that settle a comparison.
ALL_DECISIONS = [
    DECISION_NEW_BETTER,
    DECISION_BASELINE_BETTER,
    DECISION_NO_DIFF,
    DECISION_INCONCLUSIVE,
    DECISION_KEEP_GOING,
    DECISION_NO_DATA,
]
SETTLED_DECISIONS = {
    DECISION_NEW_BETTER,
    DECISION_BASELINE_BETTER,
    DECISION_NO_DIFF,
    DECISION_INCONCLUSIVE,
}
# The three rules of the engine.
RULES = [DECISION_NO_DIFF, DECISION_NEW_BETTER, DECISION_BASELINE_BETTER]

# Settings that every call of the real engine in the pattern test uses (K = 1).
ENGINE_SETTINGS = {
    "alpha": 0.05,
    "delta": 0.10,
    "max_trials": 100,
    "num_comparisons": 1,
    "correction": "fwer",
}

# The hand-made study of the table and JSON tests (K = 3).
DEMO = StudyConfig(
    study_id="demo",
    baseline="base",
    policies=("p1", "p2", "p3"),
    tasks=("cup",),
)
# The same with one comparison (K = 1).
DEMO_ONE = StudyConfig(
    study_id="demo", baseline="base", policies=("p1",), tasks=("cup",)
)

# Inputs for the pattern test: 5 x 5 success rates x 3 lengths = 75
# trajectories (the same inputs as in ``tests/stats/test_engine.py``).
RATES = [0, 0.25, 0.5, 0.75, 1]
N_PAIRS = [30, 100, 150]

runner = CliRunner()


# ---- helpers: logging trials ----


def add(folder, policy, task, pair, success, minute, progress=None):
    """Log one trial of a simulation, ``minute`` minutes after ``T0``."""
    row = {
        "source": "sim",
        "policy": policy,
        "task": task,
        "pair_id": pair,
        "success": str(success),
        "timestamp": (T0 + timedelta(minutes=minute)).isoformat(),
    }
    if progress is not None:
        row["progress"] = str(progress)
    log_trial(folder, row)


def add_pairs(folder, task, outcomes, *, policy="new", start=0):
    """Log one pair per ``(baseline, policy)`` outcome, in order.

    The baseline trial comes first, then the policy trial, one minute apart.
    The pairs are named ``{task}0``, ``{task}1``, ... and the first trial is
    ``start`` minutes after ``T0``.
    """
    minute = start
    for number, (base, new) in enumerate(outcomes):
        add(folder, "base", task, f"{task}{number}", base, minute)
        add(folder, policy, task, f"{task}{number}", new, minute + 1)
        minute += 2


def build_three(root):
    """Study "three" (K = 3): a win, a short run, and a task without trials."""
    folder, _, _ = create_study(
        root, "three", "base", ["new"], ["win", "short", "none"]
    )
    add_pairs(folder, "win", [(0, 1)] * 15)
    add_pairs(folder, "short", [(1, 0), (0, 1), (1, 1)], start=100)
    return folder


def build_lose(root):
    """Study "lose" (K = 1): the baseline always wins."""
    folder, _, _ = create_study(root, "lose", "base", ["new"], ["t"])
    add_pairs(folder, "t", [(1, 0)] * 12)
    return folder


def build_settled(root):
    """Study "settled" (K = 2, max_trials 12): a win and an alternating task."""
    folder, _, _ = create_study(
        root, "settled", "base", ["new"], ["win", "mix"], max_trials=12
    )
    add_pairs(folder, "win", [(0, 1)] * 12)
    add_pairs(folder, "mix", [(1, 0), (0, 1)] * 6, start=100)
    return folder


STUDY_BUILDERS = {
    "three": build_three,
    "lose": build_lose,
    "settled": build_settled,
}


@pytest.fixture
def three(tmp_path):
    return build_three(tmp_path)


@pytest.fixture
def lose(tmp_path):
    return build_lose(tmp_path)


@pytest.fixture
def settled(tmp_path):
    return build_settled(tmp_path)


def load(folder):
    """Return ``(config, trials)`` of the study in ``folder``."""
    config, trials, _ = load_verified_study(folder)
    return config, trials


def by_task(statuses):
    """Return the statuses as a dict from task name (one policy only)."""
    return {status.task: status for status in statuses}


# ---- helpers: fake evaluators and hand-made trajectories ----


def keep_going_trajectory(pairs):
    """Return a "keep going" trajectory with one step per pair.

    Every step has the interval -0.5 to 0.5. With no pairs it returns the
    "no data" trajectory.
    """
    if not pairs:
        return ComparisonTrajectory(
            steps=(), stopping_point=None, decision="no data", pairs_used=0
        )
    steps = tuple(
        StepRecord(pair_index=number, lower=-0.5, upper=0.5, decision="keep going")
        for number in range(1, len(pairs) + 1)
    )
    return ComparisonTrajectory(
        steps=steps,
        stopping_point=None,
        decision="keep going",
        pairs_used=len(pairs),
    )


class RecordingEvaluator:
    """A fake evaluator that records its calls.

    ``calls`` holds one ``(pairs, settings)`` for each call, where
    ``settings`` is the dict of keyword arguments.
    """

    def __init__(self):
        self.calls = []

    def __call__(self, pairs, **settings):
        self.calls.append((list(pairs), settings))
        return keep_going_trajectory(pairs)


def shrinking_steps(count, final):
    """Return ``count`` steps whose interval narrows from -1..1 to ``final``.

    Every step says "keep going". The last step has exactly the interval
    ``final``, and no step is wider than the one before.
    """
    low, high = final
    steps = []
    for number in range(1, count + 1):
        share = number / count
        lower = -1.0 + (low + 1.0) * share
        upper = 1.0 + (high - 1.0) * share
        if number == count:
            lower, upper = low, high
        steps.append(StepRecord(number, lower, upper, "keep going"))
    return steps


def widening_trajectory():
    """Return a trajectory whose interval gets wider at pair 12.

    Steps 1 to 11 narrow down to -0.02 to 0.30. Step 12 is 0.31 to 0.60. It
    shares nothing with step 11, which is what a reset looks like: the
    running intersection became empty, so the step has its own interval,
    and its upper limit is above the one before. The decision is "new
    policy is better" at pair 12.
    """
    steps = shrinking_steps(11, (-0.02, 0.30))
    steps.append(StepRecord(12, 0.31, 0.60, "new policy is better"))
    return ComparisonTrajectory(
        steps=tuple(steps),
        stopping_point=12,
        decision="new policy is better",
        pairs_used=12,
    )


def widening_fake(pairs, **settings):
    """A fake evaluator: ``widening_trajectory`` for any input with a pair."""
    if not pairs:
        return keep_going_trajectory(pairs)
    return widening_trajectory()


def demo_statuses(*, p1_trajectory=None, p1_counts=(0, 0)):
    """Return the three statuses of the table tests, for ``DEMO``.

    p1: "new policy is better", 12 pairs, interval 0.04 to 0.21.
    p2: "keep going", 5 pairs, interval -0.30 to 0.50.
    p3: "no data".
    Each has a trajectory that narrows, so none has a reset. A test may give
    p1 another trajectory and the (unpaired, duplicate) counts of p1.
    """
    if p1_trajectory is None:
        steps = shrinking_steps(11, (-0.02, 0.30))
        steps.append(StepRecord(12, 0.04, 0.21, "new policy is better"))
        # The interval of step 12 is inside the one of step 11.
        p1_trajectory = ComparisonTrajectory(
            steps=tuple(steps),
            stopping_point=12,
            decision="new policy is better",
            pairs_used=12,
        )
    p2_trajectory = ComparisonTrajectory(
        steps=tuple(shrinking_steps(5, (-0.30, 0.50))),
        stopping_point=None,
        decision="keep going",
        pairs_used=5,
    )
    p3_trajectory = ComparisonTrajectory(
        steps=(), stopping_point=None, decision="no data", pairs_used=0
    )
    last = p1_trajectory.steps[-1]
    return (
        ComparisonStatus(
            policy="p1",
            task="cup",
            decision="new policy is better",
            pairs_used=12,
            lower=last.lower,
            upper=last.upper,
            stopping_point=12,
            unpaired_count=p1_counts[0],
            duplicate_count=p1_counts[1],
            trajectory=p1_trajectory,
        ),
        ComparisonStatus(
            policy="p2",
            task="cup",
            decision="keep going",
            pairs_used=5,
            lower=-0.30,
            upper=0.50,
            trajectory=p2_trajectory,
        ),
        ComparisonStatus(
            policy="p3",
            task="cup",
            decision="no data",
            pairs_used=0,
            trajectory=p3_trajectory,
        ),
    )


def status(decision, policy="p", task="t"):
    """Return a valid ``ComparisonStatus`` with ``decision``.

    "no data" has no pairs and no interval; every other decision has 10 pairs
    and the interval -0.1 to 0.3. The stopping point is 10 for the three
    rules, else ``None``.
    """
    if decision == DECISION_NO_DATA:
        return ComparisonStatus(policy, task, decision, 0)
    stopping_point = 10 if decision in RULES else None
    return ComparisonStatus(
        policy,
        task,
        decision,
        10,
        lower=-0.1,
        upper=0.3,
        stopping_point=stopping_point,
    )


def trajectory_of(intervals):
    """Return a trajectory with one step for each ``(lower, upper)``.

    Steps are numbered from 1, all say "keep going". Only the steps matter
    for ``interval_reset_pair``.
    """
    steps = tuple(
        StepRecord(number, lower, upper, "keep going")
        for number, (lower, upper) in enumerate(intervals, start=1)
    )
    return ComparisonTrajectory(
        steps=steps,
        stopping_point=None,
        decision="keep going" if steps else "no data",
        pairs_used=len(steps),
    )


# ---- helpers: reading the table ----


def rows(text):
    """Return ``(line, cells)`` for each row of the table, in order.

    A row is a line that, after removing a leading ``STOP``, splits on ``|``
    into exactly five cells. The cells are stripped.
    """
    found = []
    for line in text.splitlines():
        body = line.removeprefix("STOP")
        cells = [cell.strip() for cell in body.split("|")]
        if len(cells) == 5:
            found.append((line, cells))
    return found


def warning_lines(text, policy, task):
    """Return the lines after ``Warnings:`` that belong to one comparison."""
    lines = text.splitlines()
    if "Warnings:" not in lines:
        return []
    after = lines[lines.index("Warnings:") + 1 :]
    start = f"{policy} | {task}:"
    return [line for line in after if line.strip().startswith(start)]


def message_of(line):
    """Return the text after ``policy | task:`` of a warning line."""
    return line.split(":", 1)[1]


def snapshot(root):
    """Return (relative path, bytes, mtime in ns) for every file under root."""
    return sorted(
        (str(path.relative_to(root)), path.read_bytes(), path.stat().st_mtime_ns)
        for path in root.rglob("*")
        if path.is_file()
    )


def pattern_inputs():
    """Return the 75 lists of differences of the pattern test.

    One for each new-policy rate x baseline rate x length. Each outcome is a
    success (1) with the rate of its policy, else a failure (0), so each
    difference is -1, 0 or 1. The seed is fixed.
    """
    found = []
    for new_rate in RATES:
        for baseline_rate in RATES:
            for n_pairs in N_PAIRS:
                rng = np.random.default_rng(583)
                new = (rng.random(n_pairs) < new_rate).astype(float)
                baseline = (rng.random(n_pairs) < baseline_rate).astype(float)
                found.append(list(new - baseline))
    return found


def make_pairs(differences):
    """Return one ``PairedTrial`` per difference (the other fields are fillers)."""
    return [
        PairedTrial(
            pair_id=str(number),
            task="task",
            baseline_outcome=0.0,
            policy_outcome=0.0,
            difference=difference,
            completed_at=T0,
            baseline_trial_id=f"baseline-{number}",
            policy_trial_id=f"policy-{number}",
        )
        for number, difference in enumerate(differences, start=1)
    ]


@pytest.fixture(scope="module")
def real_trajectories():
    """Return 75 trajectories of the real engine, one for each input."""
    return [
        evaluate_sequence(make_pairs(differences), **ENGINE_SETTINGS)
        for differences in pattern_inputs()
    ]


# ============================================================================
# Group 1: compute each comparison (compute_status)
# ============================================================================


def test_compute_runs():
    """Smoke: ``compute_status`` runs on the bundled sample.

    What: one call with the real engine.
    Why: if this fails, nothing else in this file means anything. It catches
        an import error, a missing name in ``status.py`` or a crash.
    How: ``load_sample_study()`` gives a study and its trials. The default
        evaluator is used.
    Expected: no exception; a ``tuple`` of ``ComparisonStatus``, as long as
        ``config.comparisons``. Their values are not checked here.
    """
    config, trials = load_sample_study()
    statuses = compute_status(config, trials)
    assert isinstance(statuses, tuple)
    assert all(isinstance(item, ComparisonStatus) for item in statuses)
    assert len(statuses) == len(config.comparisons)


def test_one_status_per_comparison(tmp_path):
    """One-shot: there is one status for each comparison, in order.

    What: the length and order of the result.
    Why: the table and the JSON list the comparisons in the order of the
        study. A missing or moved comparison would show the wrong row.
    How: a study with policies a and b and tasks t1 and t2 (four
        comparisons). Only (a, t1) has trials: two pairs.
    Expected: the (policy, task) of the statuses are exactly
        ``config.comparisons``. The three comparisons without trials say
        "no data" with 0 pairs and no interval.
    """
    folder, _, _ = create_study(tmp_path, "grid", "base", ["a", "b"], ["t1", "t2"])
    add_pairs(folder, "t1", [(0, 1), (0, 1)], policy="a")
    config, trials = load(folder)
    statuses = compute_status(config, trials)
    assert [(s.policy, s.task) for s in statuses] == list(config.comparisons)
    assert config.comparisons == (("a", "t1"), ("a", "t2"), ("b", "t1"), ("b", "t2"))
    assert statuses[0].pairs_used == 2
    for other in statuses[1:]:
        assert other.decision == "no data"
        assert other.pairs_used == 0
        assert other.lower is None


def test_passes_settings(tmp_path):
    """One-shot: the settings of the study reach the evaluator.

    What: the keyword arguments of each call to the evaluator, and the number
        of calls.
    Why: alpha, delta, max_trials, K and the correction method decide the
        interval. If one is lost, every answer is wrong without any error.
        The evaluator is also called for comparisons without pairs (unlike
        replay), so the settings are checked for no data.
    How: a study with 2 policies and 2 tasks (K = 4) and the settings alpha
        0.1, delta 0.2 and max_trials 50. Only (a, t1) has pairs. A
        ``RecordingEvaluator`` is the evaluator.
    Expected: 4 calls, in the order of ``config.comparisons``, each with
        alpha 0.1, delta 0.2, max_trials 50, num_comparisons 4 and
        correction "fwer".
    """
    folder, _, _ = create_study(
        tmp_path,
        "grid",
        "base",
        ["a", "b"],
        ["t1", "t2"],
        alpha=0.1,
        delta=0.2,
        max_trials=50,
    )
    add_pairs(folder, "t1", [(0, 1), (0, 1)], policy="a")
    config, trials = load(folder)
    fake = RecordingEvaluator()
    compute_status(config, trials, evaluate=fake)
    assert len(fake.calls) == 4
    assert [len(pairs) for pairs, _ in fake.calls] == [2, 0, 0, 0]
    for _, settings in fake.calls:
        assert settings == {
            "alpha": 0.1,
            "delta": 0.2,
            "max_trials": 50,
            "num_comparisons": 4,
            "correction": "fwer",
        }


def test_pairs_in_timestamp_order(tmp_path):
    """One-shot: the pairs reach the evaluator in the order of completion.

    What: the order of the pairs, which comes from ``timestamp``, not from
        the order of the rows in ``trials.csv``.
    Why: the interval is valid for the order in which the pairs happened.
        Rows can be written in another order (for example, an import).
    How: three pairs are written in the file in the order p0, p1, p2. Their
        timestamps say that p2 was completed first, then p0, then p1. The
        differences are +1 for p0 (baseline 0, new 1), 0 for p1 (1, 1) and
        -1 for p2 (1, 0).
    Expected: the evaluator got the pairs p2, p0, p1, with the differences
        -1, +1, 0.
    """
    folder, _, _ = create_study(tmp_path, "order", "base", ["new"], ["t"])
    add(folder, "base", "t", "p0", 0, 10)
    add(folder, "new", "t", "p0", 1, 11)
    add(folder, "base", "t", "p1", 1, 20)
    add(folder, "new", "t", "p1", 1, 21)
    add(folder, "base", "t", "p2", 1, 0)
    add(folder, "new", "t", "p2", 0, 1)
    config, trials = load(folder)
    fake = RecordingEvaluator()
    compute_status(config, trials, evaluate=fake)
    pairs, _ = fake.calls[0]
    assert [pair.pair_id for pair in pairs] == ["p2", "p0", "p1"]
    assert [pair.difference for pair in pairs] == [-1, 1, 0]


def test_cuts_to_max_trials(tmp_path):
    """One-shot: only the first ``max_trials`` pairs reach the evaluator.

    What: the number of pairs given to the evaluator when there are more than
        ``max_trials``.
    Why: the study fixed ``max_trials`` before it began. Later pairs must not
        change the answer.
    How: ``max_trials`` 3 and 5 pairs, completed in the order q0 to q4.
    Expected: the evaluator got exactly q0, q1, q2.
    """
    folder, _, _ = create_study(
        tmp_path, "cut", "base", ["new"], ["t"], max_trials=3
    )
    add_pairs(folder, "t", [(0, 1)] * 5)
    config, trials = load(folder)
    fake = RecordingEvaluator()
    compute_status(config, trials, evaluate=fake)
    pairs, _ = fake.calls[0]
    assert [pair.pair_id for pair in pairs] == ["t0", "t1", "t2"]


def test_uses_metric(tmp_path):
    """One-shot: the metric of the study decides the differences.

    What: that a "progress" study uses the ``progress`` column, not
        ``success``.
    Why: with the wrong column, a progress study would use 0 and 1 and give
        wrong intervals.
    How: a study with ``metric="progress"``. Each pair has baseline progress
        0.25 (success 0) and new progress 0.75 (success 1). The success
        values would give a difference of 1, the progress values 0.5.
    Expected: every pair given to the evaluator has the difference 0.5.
    """
    folder, _, _ = create_study(
        tmp_path, "prog", "base", ["new"], ["t"], metric="progress"
    )
    for number in range(3):
        add(folder, "base", "t", f"q{number}", 0, 2 * number, progress=0.25)
        add(folder, "new", "t", f"q{number}", 1, 2 * number + 1, progress=0.75)
    config, trials = load(folder)
    fake = RecordingEvaluator()
    compute_status(config, trials, evaluate=fake)
    pairs, _ = fake.calls[0]
    assert [pair.difference for pair in pairs] == [0.5, 0.5, 0.5]


def test_counts_unpaired_and_duplicates(tmp_path):
    """One-shot: the unpaired and duplicate counts reach the status.

    What: ``unpaired_count`` and ``duplicate_count`` of the status.
    Why: ``evallog status`` shows them as warnings. If they are lost, a user
        does not see that trials were left out.
    How: two complete pairs, one "new" trial whose pair has no baseline trial
        (unpaired), and a second baseline trial for the pair p0 (duplicate).
        A ``RecordingEvaluator`` is used.
    Expected: ``unpaired_count`` 1, ``duplicate_count`` 1 and ``pairs_used``
        2.
    """
    folder, _, _ = create_study(tmp_path, "messy", "base", ["new"], ["t"])
    add_pairs(folder, "t", [(0, 1), (1, 1)])
    add(folder, "new", "t", "orphan", 1, 50)
    add(folder, "base", "t", "t0", 0, 51)
    config, trials = load(folder)
    (result,) = compute_status(config, trials, evaluate=RecordingEvaluator())
    assert result.unpaired_count == 1
    assert result.duplicate_count == 1
    assert result.pairs_used == 2


@pytest.mark.parametrize(
    ("study", "task", "decision", "stopping_point", "pairs_used"),
    [
        ("three", "win", "new policy is better", 12, 12),
        ("three", "short", "keep going", None, 3),
        ("three", "none", "no data", None, 0),
        ("lose", "t", "baseline is better", 10, 10),
        ("settled", "win", "new policy is better", 11, 11),
        ("settled", "mix", "inconclusive", None, 12),
    ],
    ids=["win", "short", "none", "lose", "settled win", "settled mix"],
)
def test_real_engine_endings(
    tmp_path, study, task, decision, stopping_point, pairs_used
):
    """One-shot: with the real engine, six comparisons end as expected.

    What: decision, ``stopping_point`` and ``pairs_used`` of ``compute_status``
        with ``evaluate=None``.
    Why: this runs the whole chain (pairing, cut, engine, status) once, with
        no fake that could hide a mistake.
    How: the three studies of this file (see the builders). Outcomes are all
        0 or all 1, so the endings are known. They were also checked with
        ``replay_study``:
        - three/win: 15 pairs, baseline 0, new 1. Decided at pair 12.
        - three/short: 3 pairs (1, 0), (0, 1), (1, 1). Too few to decide.
        - three/none: no trials.
        - lose/t: 12 pairs, baseline 1, new 0. "baseline is better" at 10.
        - settled/win: ``max_trials`` 12, 12 pairs, baseline 0, new 1.
          Decided at pair 11.
        - settled/mix: alternating (1, 0) and (0, 1), 12 pairs. No rule
          holds, so "inconclusive". The status has no stopping point for
          "inconclusive".
    Expected: the values in the table of cases.
    """
    folder = STUDY_BUILDERS[study](tmp_path)
    config, trials = load(folder)
    result = by_task(compute_status(config, trials))[task]
    assert result.decision == decision
    assert result.stopping_point == stopping_point
    assert result.pairs_used == pairs_used


# ============================================================================
# Group 2: find the interval reset (interval_reset_pair)
# ============================================================================


def narrowing(count):
    """Return ``count`` intervals that each lie inside the one before."""
    return [(-0.5 + 0.01 * i, 0.5 - 0.01 * i) for i in range(1, count + 1)]


@pytest.mark.parametrize(
    ("intervals", "expected"),
    [
        ([], None),
        ([(-0.5, 0.5)], None),
        ([(-0.5, 0.5), (-0.4, 0.4), (-0.3, 0.3)], None),
        ([(-0.2, 0.2)] * 4, None),
        (narrowing(11) + [(-0.39, 0.45)], 12),
        (narrowing(4) + [(-0.54, 0.46)], 5),
        (
            [
                (-0.5, 0.5),
                (-0.4, 0.4),
                (-0.4, 0.5),
                (-0.3, 0.4),
                (-0.2, 0.3),
                (-0.1, 0.2),
                (-0.2, 0.2),
            ],
            3,
        ),
        ([(-0.3, 0.3), (-0.2, 0.2), (-0.1, 0.1), (-0.2, 0.2)], 4),
    ],
    ids=[
        "no steps",
        "one step",
        "narrowing",
        "unchanged",
        "upper rises at 12",
        "lower falls at 5",
        "widens at 3 and 7",
        "both widen at 4",
    ],
)
def test_reset_pair(intervals, expected):
    """One-shot and edge: the pair of the first widening.

    What: ``interval_reset_pair`` on hand-made trajectories. The cases "no
        steps", "one step" and "unchanged" are edge cases (no step to
        compare, and equal bounds, which are not a widening). The other five
        are one-shot.
    Why: a widening means the interval was reset (the confidence sequence
        does not give nested intervals there). The table warns about it, so
        the pair must be exactly the first step that is wider.
    How: each case is a list of (lower, upper), one for each step. Each step
        is compared with the one before it:
        - no steps, one step: nothing to compare, so ``None``.
        - narrowing: each interval is inside the one before.
        - unchanged: the same bounds in 4 steps. Equal is not a widening.
        - upper rises at 12: 11 narrowing steps, then a higher upper.
        - lower falls at 5: 4 narrowing steps, then a lower lower.
        - widens at 3 and 7: the upper rises at 3, the lower falls at 7.
          Only the first counts.
        - both widen at 4: both bounds move out at the same step.
    Expected: ``None`` for the first four, then 12, 5, 3 and 4.
    """
    assert interval_reset_pair(trajectory_of(intervals)) == expected


def test_reset_only_at_last_step(real_trajectories):
    """Pattern: with the real engine, a reset can only be at the last step.

    What: ``interval_reset_pair`` over 75 trajectories of the real engine.
        Each is ``None``, or the last step, and then a rule decided there.
    Why: two things. First, real engine output must not raise a false reset
        warning: a step whose bounds only got tighter, or stayed equal, must
        not count as a widening (no rounding noise). Second, the warning
        names one pair, and that pair can only be the deciding pair. The
        second point is also checked, more directly, by
        ``test_never_widens_before_last`` in ``tests/stats/test_engine.py``;
        here it is checked through ``interval_reset_pair``.
        Why the pair can only be the deciding pair (a proof):
        - ``betting_cs`` widens the interval only at a step where it shares
          nothing with the one before (``tests/stats/test_cs.py``).
        - The step before was not decided, so neither "new policy is
          better" nor "baseline is better" held: its lower limit is 0 or
          below and its upper limit is 0 or above.
        - An interval that shares nothing with it lies entirely above its
          upper limit, so above 0, or entirely below its lower limit, so
          below 0. A rule holds there, and the engine stops at that step.
        So a reset is at the last step, and the decision is one of the three
        rules. With real data it practically does not happen: the interval
        narrows around the true difference, and "no meaningful difference"
        holds before a widening could.
    How: the same 75 inputs as ``test_engine.py`` (5 success rates for each
        side times 3 lengths: 30, 100 and 150 pairs), K = 1, delta 0.10,
        ``max_trials`` 100, with the real engine.
    Expected: for each trajectory ``interval_reset_pair`` is ``None`` or the
        number of steps; in the second case the decision is one of the three
        rules. (With these inputs none of the 75 widens, so on real data the
        test sees only ``None``. The widening itself is checked with the
        hand-made trajectories of ``test_reset_pair``.)
    """
    assert len(real_trajectories) == 75
    for trajectory in real_trajectories:
        reset = interval_reset_pair(trajectory)
        assert reset is None or reset == len(trajectory.steps)
        if reset is not None:
            assert trajectory.decision in RULES


# ============================================================================
# Group 3: exit code (exit_code)
# ============================================================================


@pytest.mark.parametrize(
    ("decisions", "expected"),
    [
        (["baseline is better", "new policy is better", "keep going"], 3),
        (["keep going", "new policy is better"], 4),
        (["new policy is better", "inconclusive"], 0),
        (["no data"], 4),
        (["no meaningful difference"], 0),
        (["baseline is better", "no data"], 3),
    ],
    ids=[
        "baseline wins over open",
        "open",
        "all settled",
        "no data only",
        "no difference only",
        "baseline wins over no data",
    ],
)
def test_exit_code_cases(decisions, expected):
    """One-shot: the exit code of known lists of decisions (spec CLI-2).

    What: ``exit_code`` for six lists.
    Why: scripts and CI read the exit code. 3 says "stop, the baseline is
        better", 4 says "keep collecting", 0 says "everything is settled".
        "baseline is better" must come first, even when other comparisons
        are open.
    How: one status for each decision, built with ``status``.
    Expected: 3 for a list with "baseline is better" (also with others open);
        4 for a list with "keep going" or "no data" and no "baseline is
        better"; 0 when all are settled.
    """
    statuses = tuple(
        status(decision, task=f"t{number}") for number, decision in enumerate(decisions)
    )
    assert exit_code(statuses) == expected


def expected_exit(decisions):
    """The exit code rule, written again for the pattern test."""
    if "baseline is better" in decisions:
        return 3
    if "keep going" in decisions or "no data" in decisions:
        return 4
    return 0


def test_exit_code_all_combinations():
    """Pattern: ``exit_code`` follows the rule for every list of decisions.

    What: all lists of 1, 2 and 3 decisions out of the six: 6 + 36 + 216 =
        258 lists.
    Why: the rule has an order (3 before 4 before 0). Checking every list
        shows that no combination breaks the order.
    How: ``itertools.product`` over the six decisions. The rule is written
        again in ``expected_exit``, independent of ``status.py``.
    Expected: ``exit_code`` equals ``expected_exit`` for each list.
    """
    checked = 0
    for size in (1, 2, 3):
        for decisions in itertools.product(ALL_DECISIONS, repeat=size):
            statuses = tuple(
                status(decision, task=f"t{number}")
                for number, decision in enumerate(decisions)
            )
            assert exit_code(statuses) == expected_exit(decisions), decisions
            checked += 1
    assert checked == 6 + 36 + 216


# ============================================================================
# Group 4: the table (format_status_table)
# ============================================================================


def test_table_rows():
    """One-shot: three rows with the right cells; STOP only when settled.

    What: the rows of the table (spec CLI-1: 1 settled, 1 "keep going", 1
        "no data").
    Why: this is what a user reads. The cells must be right, and the STOP
        marker must show only the comparison that can stop.
    How: the statuses of ``demo_statuses``: p1 settled with 12 pairs and the
        interval 0.04 to 0.21; p2 "keep going", 5 pairs, -0.30 to 0.50; p3
        "no data". The cells are stripped before they are compared, because
        the padding is free.
    Expected: three rows in the order p1, p2, p3 with the cells
        ``[policy, task, decision, "N pairs", interval]`` below. Only the p1
        row starts with ``STOP``.
    """
    text = format_status_table(DEMO, demo_statuses())
    found = rows(text)
    assert [cells for _, cells in found] == [
        ["p1", "cup", "new policy is better", "12 pairs", "[+0.040, +0.210]"],
        ["p2", "cup", "keep going", "5 pairs", "[-0.300, +0.500]"],
        ["p3", "cup", "no data", "0 pairs", "no interval"],
    ]
    assert [line.startswith("STOP") for line, _ in found] == [True, False, False]


def test_stop_only_when_settled():
    """Pattern: a row starts with STOP exactly when its decision is settled.

    What: the STOP marker for each of the six decisions.
    Why: STOP tells the user to stop collecting trials for this comparison.
        It must not show for "keep going" or "no data", and it must show for
        the four settled decisions, also for "inconclusive".
    How: for each decision, a table of one comparison (K = 1) made with
        ``status``. The test collects the decisions whose row starts with
        ``STOP``.
    Expected: the collected set is exactly the four settled decisions, and
        it is the complement of ``OPEN_DECISIONS``.
    """
    with_stop = set()
    for decision in ALL_DECISIONS:
        text = format_status_table(DEMO_ONE, (status(decision, "p1", "cup"),))
        (line, _), = rows(text)
        if line.startswith("STOP"):
            with_stop.add(decision)
        else:
            assert line[0].isspace()
    assert with_stop == SETTLED_DECISIONS
    assert with_stop == set(ALL_DECISIONS) - OPEN_DECISIONS


def test_reason_under_row():
    """One-shot: each row has its reason in the line under it.

    What: the line after each row (spec CLI-1: "each row has its reason").
    Why: the reason says in words what the row means. It must be the line
        right under its own row, and not under another one.
    How: the statuses of ``demo_statuses``. The test finds each row and reads
        the next line.
    Expected: the next line starts with whitespace (it is indented), and,
        stripped, equals ``format_conclusion(config, status)``.
    """
    statuses = demo_statuses()
    lines = format_status_table(DEMO, statuses).splitlines()
    row_numbers = [
        number for number, line in enumerate(lines) if len(rows(line)) == 1
    ]
    assert len(row_numbers) == 3
    for number, one in zip(row_numbers, statuses, strict=True):
        reason = lines[number + 1]
        assert reason[0].isspace()
        assert reason.strip() == format_conclusion(DEMO, one)


def test_table_header():
    """One-shot: the first two lines and the blank line.

    What: the header of the table.
    Why: it tells which study this is and which error rate each comparison
        got. With K = 3 and alpha 0.05, each comparison is checked at
        0.05 / 3 = 0.01667.
    How: ``DEMO`` (three comparisons) with its three statuses.
    Expected: line 1 is ``Study: demo | baseline: base | metric: success``,
        line 2 is ``Error rate: 0.05 for the study, 0.01667 per comparison
        (3 comparisons, Bonferroni)``, line 3 is empty.
    """
    lines = format_status_table(DEMO, demo_statuses()).splitlines()
    assert lines[0] == "Study: demo | baseline: base | metric: success"
    assert lines[1] == (
        "Error rate: 0.05 for the study, 0.01667 per comparison "
        "(3 comparisons, Bonferroni)"
    )
    assert lines[2] == ""


def test_warning_counts():
    """One-shot: unpaired and duplicate counts become warnings.

    What: the ``Warnings:`` part for a comparison with 2 unpaired and 1
        duplicate trials.
    Why: those trials are not used. The user must see that, and see which
        comparison it is about.
    How: p1 has ``unpaired_count`` 2 and ``duplicate_count`` 1. The other
        two comparisons have 0 of both.
    Expected: a ``Warnings:`` line. Under it, for p1, one line that says
        "unpaired" and 2, and one that says "duplicate" and 1. No warning
        line for p2 or p3. The wording is free.
    """
    text = format_status_table(DEMO, demo_statuses(p1_counts=(2, 1)))
    assert "Warnings:" in text.splitlines()
    found = warning_lines(text, "p1", "cup")
    unpaired = [line for line in found if "unpaired" in message_of(line)]
    duplicate = [line for line in found if "duplicate" in message_of(line)]
    assert any("2" in message_of(line) for line in unpaired)
    assert any("1" in message_of(line) for line in duplicate)
    assert warning_lines(text, "p2", "cup") == []
    assert warning_lines(text, "p3", "cup") == []


def test_warning_reset():
    """One-shot: an interval that widens at pair 12 becomes a warning.

    What: the reset warning (spec check: "interval widens at pair 12").
    Why: a widening is unusual, and the user should know about it, with the
        pair where it happened.
    How: p1 has the trajectory of ``widening_trajectory``: 11 narrowing
        steps and a wider interval at step 12 (decision "new policy is
        better" there). The other two comparisons have normal trajectories.
    Expected: a line for p1 that says "reset" and "pair 12". No warning line
        for p2 or p3.
    """
    statuses = demo_statuses(p1_trajectory=widening_trajectory())
    text = format_status_table(DEMO, statuses)
    found = warning_lines(text, "p1", "cup")
    assert any("reset" in message_of(line) and "pair 12" in line for line in found)
    assert warning_lines(text, "p2", "cup") == []
    assert warning_lines(text, "p3", "cup") == []


def test_no_warnings_section():
    """One-shot: no counts and no reset give no ``Warnings:`` line.

    What: the table of a clean study.
    Why: a warning section with nothing in it would make users look for a
        problem that is not there.
    How: ``demo_statuses`` with all counts 0 and narrowing trajectories.
    Expected: no line equal to ``Warnings:``.
    """
    text = format_status_table(DEMO, demo_statuses())
    assert "Warnings:" not in text.splitlines()


# ============================================================================
# Group 5: JSON (status_to_json)
# ============================================================================

COMPARISON_KEYS = {
    "policy",
    "task",
    "decision",
    "settled",
    "pairs_used",
    "stopping_point",
    "lower",
    "upper",
    "unpaired_count",
    "duplicate_count",
    "interval_reset_pair",
    "reason",
}


def test_json_top_level():
    """One-shot: the top level of the JSON.

    What: the keys and values of the object around the comparisons.
    Why: scripts read these keys. A renamed key or a wrong alpha breaks them.
    How: ``DEMO`` and ``demo_statuses`` (a settled, a "keep going" and a "no
        data" comparison).
    Expected: exactly the keys ``study_id``, ``alpha``, ``num_comparisons``,
        ``per_comparison_alpha``, ``exit_code`` and ``comparisons``; the
        values "demo", 0.05, 3, 0.05 / 3 and 4.
    """
    data = json.loads(status_to_json(DEMO, demo_statuses()))
    assert set(data) == {
        "study_id",
        "alpha",
        "num_comparisons",
        "per_comparison_alpha",
        "exit_code",
        "comparisons",
    }
    assert data["study_id"] == "demo"
    assert data["alpha"] == 0.05
    assert data["num_comparisons"] == 3
    assert data["per_comparison_alpha"] == 0.05 / 3
    assert data["exit_code"] == 4


def test_json_comparisons():
    """One-shot: one object for each comparison, with twelve keys.

    What: the list ``comparisons`` (spec CLI-2: "one object per comparison").
    Why: this is the result for scripts. Each field must equal the status,
        and ``settled`` and ``reason`` must be computed in the same way as
        for the table.
    How: ``demo_statuses`` in the order p1, p2, p3.
    Expected: 3 objects in order with exactly the 12 keys. Policy, task,
        decision, pairs, stopping point, bounds and counts equal the status;
        ``settled`` is True, False, False; ``reason`` equals
        ``format_conclusion``; ``interval_reset_pair`` is null.
    """
    statuses = demo_statuses()
    data = json.loads(status_to_json(DEMO, statuses))
    assert len(data["comparisons"]) == 3
    for item, one, settled in zip(
        data["comparisons"], statuses, [True, False, False], strict=True
    ):
        assert set(item) == COMPARISON_KEYS
        assert item["policy"] == one.policy
        assert item["task"] == one.task
        assert item["decision"] == one.decision
        assert item["pairs_used"] == one.pairs_used
        assert item["stopping_point"] == one.stopping_point
        assert item["lower"] == one.lower
        assert item["upper"] == one.upper
        assert item["unpaired_count"] == one.unpaired_count
        assert item["duplicate_count"] == one.duplicate_count
        assert item["settled"] is settled
        assert item["reason"] == format_conclusion(DEMO, one)
        assert item["interval_reset_pair"] is None


def test_json_nulls():
    """Edge: missing values become ``null``.

    What: the object of a comparison with no data.
    Why: there is no interval, no stopping point and no trajectory step. They
        must be ``null`` in JSON, not 0 or a missing key, so that a script
        can tell "no value" from a number.
    How: the p3 object of ``demo_statuses``, and also a status with no
        trajectory at all.
    Expected: ``lower``, ``upper``, ``stopping_point`` and
        ``interval_reset_pair`` are ``None`` after ``json.loads``. The keys
        are present.
    """
    data = json.loads(status_to_json(DEMO, demo_statuses()))
    no_data = data["comparisons"][2]
    for key in ("lower", "upper", "stopping_point", "interval_reset_pair"):
        assert key in no_data
        assert no_data[key] is None
    bare = ComparisonStatus("p1", "cup", "no data", 0)
    single = json.loads(status_to_json(DEMO_ONE, (bare,)))["comparisons"][0]
    assert single["interval_reset_pair"] is None
    assert set(single) == COMPARISON_KEYS


def test_json_reset_pair():
    """One-shot: ``interval_reset_pair`` in the JSON.

    What: the value for a comparison whose interval widens at pair 12.
    Why: scripts can use it to find resets without reading the trajectory.
    How: p1 has the trajectory of ``widening_trajectory``; the others narrow.
    Expected: p1 has ``interval_reset_pair`` 12. p2 and p3 have null.
    """
    statuses = demo_statuses(p1_trajectory=widening_trajectory())
    data = json.loads(status_to_json(DEMO, statuses))
    resets = [item["interval_reset_pair"] for item in data["comparisons"]]
    assert resets == [12, None, None]


# ============================================================================
# Group 6: the command (evallog status)
# ============================================================================


def run_status(*args, **kwargs):
    """Run ``evallog status`` with ``args`` and return the Click result."""
    return runner.invoke(main, ["status", *args], **kwargs)


def build_with_unpaired(root):
    """Return a study with 3 complete pairs and one unpaired trial (K = 1)."""
    folder, _, _ = create_study(root, "unp", "base", ["new"], ["t"])
    add_pairs(folder, "t", [(0, 1)] * 3)
    add(folder, "new", "t", "orphan", 1, 50)
    return folder


def test_cli_runs(three):
    """Smoke: ``evallog status`` runs on a study.

    What: one call of the command.
    Why: if this fails, no other command test means anything. It catches a
        command that is not registered, or a crash.
    How: the study "three" (a win, a short run and a task without trials).
    Expected: exit code 4 (some comparison is open), and the first line of
        the output is the study header.
    """
    result = run_status("--study", str(three))
    assert result.exit_code == 4
    assert result.stdout.splitlines()[0] == (
        "Study: three | baseline: base | metric: success"
    )


@pytest.mark.parametrize(
    ("study", "expected"),
    [("lose", 3), ("three", 4), ("settled", 0)],
)
def test_cli_exit_codes(tmp_path, study, expected):
    """One-shot: the exit code of the command (spec CLI-2).

    What: the exit code in plain mode and with ``--json``.
    Why: scripts and CI use the exit code. It must be the same with and
        without ``--json``, and ``--json`` must also say it in the output.
    How: "lose" has "baseline is better" (3). "three" has no "baseline is
        better" but a "keep going" and a "no data" (4). "settled" has a
        settled "new policy is better" and an "inconclusive" (0). Each is run
        twice. The JSON output must parse and have one object for each
        comparison.
    Expected: the exit code is 3, 4 and 0 for the three studies, in both
        modes; ``exit_code`` in the JSON has the same value.
    """
    folder = STUDY_BUILDERS[study](tmp_path)
    plain = run_status("--study", str(folder))
    assert plain.exit_code == expected
    as_json = run_status("--study", str(folder), "--json")
    assert as_json.exit_code == expected
    data = json.loads(as_json.stdout)
    assert data["exit_code"] == expected
    config, _ = load(folder)
    assert len(data["comparisons"]) == len(config.comparisons)


def test_cli_json_only_json(tmp_path):
    """One-shot: with ``--json`` the output is only JSON.

    What: standard output and standard error of ``--json``.
    Why: scripts pipe the output into a JSON parser. Any other text there
        (a table, a warning) would break the parser.
    How: a study with one unpaired trial, so that a warning exists.
    Expected: standard output parses as JSON, standard error is empty, and
        the comparison has ``unpaired_count`` 1.
    """
    folder = build_with_unpaired(tmp_path)
    result = run_status("--study", str(folder), "--json")
    data = json.loads(result.stdout)
    assert result.stderr == ""
    assert data["comparisons"][0]["unpaired_count"] == 1


def test_cli_table_warning(tmp_path):
    """One-shot: the table of the command shows the warning.

    What: the ``Warnings:`` part in the plain output.
    Why: the same unpaired trial as in the JSON test must reach a user who
        reads the table.
    How: the same study as ``test_cli_json_only_json``, without ``--json``.
    Expected: a line equal to ``Warnings:``, and a warning line for the
        comparison that says "unpaired".
    """
    folder = build_with_unpaired(tmp_path)
    result = run_status("--study", str(folder))
    assert "Warnings:" in result.stdout.splitlines()
    found = warning_lines(result.stdout, "new", "t")
    assert any("unpaired" in message_of(line) for line in found)


def test_cli_uses_injected_evaluator(tmp_path):
    """One-shot: the evaluator in ``ctx.obj`` is used, as for ``replay``.

    What: that the command takes ``obj={"evaluator": fake}``.
    Why: this is how the other commands are tested, and it is how a later
        stats engine can be put in. A command that ignores it would always
        use the real engine.
    How: a study with 12 pairs (K = 1). The fake returns, for any input with
        a pair, a trajectory whose interval widens at pair 12 and decides
        "new policy is better". The real engine would not give this.
    Expected: the table has a warning line with "reset" and "pair 12"; with
        ``--json``, ``interval_reset_pair`` is 12. The exit code is 0.
    """
    folder, _, _ = create_study(tmp_path, "inj", "base", ["new"], ["t"])
    add_pairs(folder, "t", [(0, 1), (1, 0)] * 6)
    obj = {"evaluator": widening_fake}
    plain = run_status("--study", str(folder), obj=obj)
    assert plain.exit_code == 0
    found = warning_lines(plain.stdout, "new", "t")
    assert any("reset" in message_of(line) and "pair 12" in line for line in found)
    as_json = run_status("--study", str(folder), "--json", obj=obj)
    data = json.loads(as_json.stdout)
    assert data["comparisons"][0]["interval_reset_pair"] == 12


def test_cli_default_study_is_cwd(tmp_path, monkeypatch):
    """One-shot: without ``--study`` the command reads the current folder.

    What: the default of ``--study``.
    Why: the usual way to use the command is to ``cd`` into the study.
    How: a study with no trials; the test changes into its folder and runs
        ``evallog status`` with no option.
    Expected: exit code 4 and the header of that study.
    """
    folder, _, _ = create_study(tmp_path, "here", "base", ["new"], ["t"])
    monkeypatch.chdir(folder)
    result = run_status()
    assert result.exit_code == 4
    assert result.stdout.splitlines()[0] == (
        "Study: here | baseline: base | metric: success"
    )


def make_missing_folder(root):
    return root / "nowhere"


def make_deleted_settings(root):
    folder = build_lose(root)
    (folder / "study.yaml").unlink()
    return folder


def make_changed_settings(root):
    folder = build_lose(root)
    path = folder / "study.yaml"
    text = path.read_text(encoding="utf-8")
    assert "alpha: 0.05" in text
    path.write_text(text.replace("alpha: 0.05", "alpha: 0.1"), encoding="utf-8")
    return folder


def make_bad_trial_row(root):
    folder = build_lose(root)
    row = {
        "trial_id": "lose-bad",
        "study_id": "lose",
        "source": "sim",
        "timestamp": "2026-12-02T00:00:00+00:00",
        "policy": "base",
        "task": "t",
        "success": "maybe",
        "pair_id": "pX",
    }
    with open(folder / "trials.csv", "a", encoding="utf-8", newline="") as handle:
        csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n").writerow(row)
    return folder


def make_fdr_study(root):
    folder, _, _ = create_study(root, "fdr", "base", ["new"], ["t"], correction="fdr")
    return folder


@pytest.mark.parametrize(
    ("make", "fragment"),
    [
        (make_missing_folder, ""),
        (make_deleted_settings, ""),
        (make_changed_settings, ""),
        (make_bad_trial_row, ""),
        (make_fdr_study, "fdr"),
    ],
    ids=[
        "missing folder",
        "settings deleted",
        "settings changed",
        "invalid trial row",
        "fdr",
    ],
)
def test_cli_refuses(tmp_path, make, fragment):
    """Edge: a study that cannot be used is refused with a message.

    What: the exit code and the streams for five unusable studies.
    Why: ``load_verified_study`` raises ``StudyError`` for them. The command
        must turn it into a short message and exit code 1, with nothing on
        standard output (a script would read it as a result).
    How: five cases: the folder does not exist; ``study.yaml`` is deleted;
        ``study.yaml`` is changed (alpha 0.05 to 0.1, so the fingerprint no
        longer matches); a row with ``success`` "maybe" is added to
        ``trials.csv`` (checked: ``load_verified_study`` raises
        ``StudyError`` for it); a study with ``correction="fdr"``, which is
        not supported yet.
    Expected: exit code 1, standard output empty, standard error starts with
        ``Error:``. For the fdr study the message contains "fdr".
    """
    folder = make(tmp_path)
    result = run_status("--study", str(folder))
    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr.startswith("Error:")
    assert fragment in result.stderr


def test_cli_engine_error(three):
    """Edge: an error from the engine is reported, not shown as a traceback.

    What: the exit code and the streams when the evaluator raises
        ``ValueError``.
    Why: the engine raises ``ValueError`` only for input it refuses, which
        means a bug upstream. ``evallog replay`` and ``evallog report`` turn
        it into ``Error: ...`` and exit code 1; ``evallog status`` must do
        the same, so that a script never reads a half-printed table as a
        result.
    How: the study "three" and an injected evaluator that raises
        ``ValueError("engine refused the input")``.
    Expected: exit code 1, standard output empty, standard error starts with
        ``Error:`` and contains the message of the exception.
    """

    def failing(pairs, **settings):
        raise ValueError("engine refused the input")

    result = run_status("--study", str(three), obj={"evaluator": failing})
    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr.startswith("Error:")
    assert "engine refused the input" in result.stderr


def test_cli_bad_option(three):
    """Edge: an unknown option is a usage error.

    What: the exit code for ``--bogus``.
    Why: Click gives exit code 2 for a bad command line. It must not be
        confused with 3 and 4, which mean results.
    How: ``evallog status --bogus``.
    Expected: exit code 2, and the message says "No such option".
    """
    result = run_status("--bogus", "--study", str(three))
    assert result.exit_code == 2
    assert "No such option" in result.stderr


def test_cli_never_writes(tmp_path):
    """One-shot: the command changes no file and makes none.

    What: all files under ``tmp_path`` before and after the command.
    Why: the spec says ``evallog status`` only reads the study. A new
        ``reports/`` file or a rewritten ``trials.csv`` would change the
        study that the user is watching.
    How: for the study "three", the test records the relative path, the
        bytes and the modification time (in ns) of every file. It runs the
        command plain and with ``--json``, then records them again.
    Expected: both runs give the result (exit code 4), and the two records
        are equal.
    """
    build_three(tmp_path)
    before = snapshot(tmp_path)
    assert before
    plain = run_status("--study", str(tmp_path / "three"))
    as_json = run_status("--study", str(tmp_path / "three"), "--json")
    assert plain.exit_code == as_json.exit_code == 4
    assert snapshot(tmp_path) == before


def test_cli_empty_study(tmp_path):
    """One-shot: a study without trials is "no data" everywhere.

    What: the output for a study that was just created.
    Why: it is the state after ``evallog init``. It must show open rows, not
        an error.
    How: a study with two policies and one task and no trials.
    Expected: exit code 4; two rows, both with the decision "no data".
    """
    folder, _, _ = create_study(tmp_path, "fresh", "base", ["a", "b"], ["t"])
    result = run_status("--study", str(folder))
    assert result.exit_code == 4
    found = rows(result.stdout)
    assert len(found) == 2
    assert [cells[2] for _, cells in found] == ["no data", "no data"]


# ============================================================================
# Group 7: same answer as replay (spec, Interface: replay)
# ============================================================================


def assert_same_as_replay(config, trials):
    """Check that ``compute_status`` agrees with replay in the original order."""
    live = compute_status(config, trials)
    replayed = replay_study(config, trials, evaluate=evaluate_sequence)
    assert len(live) == len(replayed.comparisons)
    for now, old in zip(live, replayed.comparisons, strict=True):
        then = status_from_replay(old)
        assert (now.policy, now.task) == (then.policy, then.task)
        assert now.decision == then.decision
        assert now.stopping_point == then.stopping_point
        assert now.pairs_used == then.pairs_used
        assert now.lower == then.lower
        assert now.upper == then.upper
        assert now.unpaired_count == then.unpaired_count
        assert now.duplicate_count == then.duplicate_count


def test_matches_replay_sample():
    """One-shot: on the bundled sample, status equals replay.

    What: decision, stopping point, pairs used, interval and the two counts,
        for every comparison.
    Why: spec "Interface: replay": the replay in the original order must give
        what ``evallog status`` gives, so that a recorded study can be
        checked against the live answer.
    How: ``load_sample_study()``. ``compute_status`` with the default
        evaluator against ``replay_study`` with ``evaluate_sequence``, turned
        into statuses with ``status_from_replay``.
    Expected: equal for every comparison.
    """
    config, trials = load_sample_study()
    assert_same_as_replay(config, trials)


def test_matches_replay_messy(tmp_path):
    """One-shot: with messy data, status equals replay.

    What: the same comparison as the sample test, for a study where pairing
        has work to do.
    Why: the sample is clean. This catches a difference in how the two paths
        order, cut or count trials.
    How: a "progress" study with policies a and b and one task. Rows are in
        the file in pair order, but their timestamps run backwards (the
        last pair in the file is the first completed). Policy a has 15
        pairs, baseline progress 0.0 against 1.0, so it is decided before
        the end; it also has one duplicate trial. Policy b has 5 pairs
        (baseline 0.0, b 0.25), and one trial with no baseline (unpaired).
        The baseline trials of the other ten pairs are unpaired for b too.
    Expected: equal decision, stopping point, pairs used, interval and
        counts for both comparisons; a is settled (so the test does compare
        a decided comparison).
    """
    folder, _, _ = create_study(
        tmp_path, "messy", "base", ["a", "b"], ["t"], metric="progress"
    )
    for number in range(15):
        minute = 200 - 4 * number
        pair = f"q{number}"
        add(folder, "base", "t", pair, 0, minute, progress=0.0)
        add(folder, "a", "t", pair, 1, minute + 1, progress=1.0)
    for number in range(5):
        # Only the pairs q0..q4 get a trial of policy b.
        add(folder, "b", "t", f"q{number}", 0, 200 - 4 * number + 2, progress=0.25)
    add(folder, "a", "t", "q3", 1, 300, progress=1.0)
    add(folder, "b", "t", "orphan", 0, 301, progress=0.25)
    config, trials = load(folder)
    statuses = compute_status(config, trials)
    assert statuses[0].decision == "new policy is better"
    assert statuses[0].duplicate_count == 1
    assert statuses[1].unpaired_count > 0
    assert_same_as_replay(config, trials)
