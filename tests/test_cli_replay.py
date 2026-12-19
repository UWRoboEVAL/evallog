"""Tests for evallog.cli replay command and run_replay Python API (REP-5, REP-6)."""

from __future__ import annotations

import csv
import importlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

import evallog.cli as cli_mod
from evallog.cli import main, resolve_evaluator, run_replay
from evallog.logger import log_trial
from evallog.replay import (
    DECISION_INCONCLUSIVE,
    DECISION_KEEP_GOING,
    DECISION_NEW_BETTER,
    ComparisonTrajectory,
    RandomReplayResult,
    SingleReplayResult,
    StepRecord,
    load_sample_study,
    replay_study,
)
from evallog.schema import FIELDS
from evallog.stats import evaluate_sequence
from evallog.study import StudyConfig, StudyError, create_study


def _run_cli(*args: str, obj: dict[str, object] | None = None):
    """Invoke the ``evallog`` CLI with ``args`` and return Click's Result."""
    return CliRunner().invoke(main, list(args), obj=obj)


def _add_pair(
    study_dir: Path,
    *,
    task: str,
    policy: str,
    pair_id: str,
    base_success: int,
    pol_success: int,
    minute: int,
) -> None:
    """Append one baseline/candidate pair to a study with deterministic timestamps."""
    base_ts = datetime(2026, 12, 1, 0, 0, tzinfo=UTC) + timedelta(minutes=2 * minute)
    pol_ts = base_ts + timedelta(minutes=1)
    log_trial(
        study_dir,
        {
            "source": "sim",
            "policy": "base",
            "task": task,
            "success": str(base_success),
            "pair_id": pair_id,
            "timestamp": base_ts.isoformat(),
        },
    )
    log_trial(
        study_dir,
        {
            "source": "sim",
            "policy": policy,
            "task": task,
            "success": str(pol_success),
            "pair_id": pair_id,
            "timestamp": pol_ts.isoformat(),
        },
    )


def _build_study_with_pairs(
    root: Path,
    name: str = "demo",
    *,
    policies: tuple[str, ...] = ("cand",),
    tasks: tuple[str, ...] = ("t1",),
    n_pairs: int = 12,
    max_trials: int = 100,
    correction: str = "fwer",
) -> Path:
    """Create a study folder populated with ``n_pairs`` winning pairs per comparison."""
    folder, _, _ = create_study(
        root,
        name,
        "base",
        list(policies),
        list(tasks),
        max_trials=max_trials,
        correction=correction,
    )
    tick = 0
    for task in tasks:
        for idx in range(n_pairs):
            pair_id = f"{task}_p{idx}"
            base_ts = datetime(2026, 12, 1, 0, 0, tzinfo=UTC) + timedelta(minutes=tick)
            tick += 1
            log_trial(
                folder,
                {
                    "source": "sim",
                    "policy": "base",
                    "task": task,
                    "success": "0",
                    "pair_id": pair_id,
                    "timestamp": base_ts.isoformat(),
                },
            )
            for pol in policies:
                pol_ts = datetime(2026, 12, 1, 0, 0, tzinfo=UTC) + timedelta(
                    minutes=tick
                )
                tick += 1
                log_trial(
                    folder,
                    {
                        "source": "sim",
                        "policy": pol,
                        "task": task,
                        "success": "1",
                        "pair_id": pair_id,
                        "timestamp": pol_ts.isoformat(),
                    },
                )
    return folder


def _snapshot(root: Path) -> dict[str, tuple[bytes, int]]:
    """Record every file's relative path, content, and nanosecond mtime."""
    return {
        str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _make_traj(
    n_pairs: int, *, decision: str, stopping_point: int | None
) -> ComparisonTrajectory:
    """Build a synthetic ComparisonTrajectory of ``n_pairs`` steps."""
    steps = []
    for idx in range(1, n_pairs + 1):
        step_dec = decision if idx == n_pairs else DECISION_KEEP_GOING
        steps.append(StepRecord(idx, 0.15, 0.65, step_dec))
    return ComparisonTrajectory(
        steps=tuple(steps),
        stopping_point=stopping_point,
        decision=decision,
        pairs_used=n_pairs,
    )


# ============================================================================
# Group 1: resolve_evaluator & run_replay Python API (REP-5, REP-6)
# ============================================================================


def test_resolve_evaluator_explicit_default_fallback_and_missing(monkeypatch):
    """resolve_evaluator handles explicit, default, alternate name, and missing."""

    def sentinel(pairs, **_kwargs):
        return _make_traj(len(pairs), decision=DECISION_KEEP_GOING, stopping_point=None)

    assert resolve_evaluator(sentinel) is sentinel
    assert resolve_evaluator() is evaluate_sequence

    fake_stats = SimpleNamespace(evaluate_paired_sequence=sentinel)
    monkeypatch.setattr(
        cli_mod.importlib,
        "import_module",
        lambda name: (
            fake_stats if name == "evallog.stats" else importlib.import_module(name)
        ),
    )
    assert resolve_evaluator() is sentinel

    empty_stats = SimpleNamespace()
    monkeypatch.setattr(
        cli_mod.importlib,
        "import_module",
        lambda name: (
            empty_stats if name == "evallog.stats" else importlib.import_module(name)
        ),
    )
    with pytest.raises(StudyError, match=r"evallog\.stats"):
        resolve_evaluator()

    monkeypatch.setattr(
        cli_mod.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ModuleNotFoundError("no evallog.stats")),
    )
    with pytest.raises(StudyError, match=r"evallog\.stats"):
        resolve_evaluator()


def test_run_replay_sample_original_and_random_parity():
    """run_replay matches replay_study identically in original and random modes."""
    cfg, trials = load_sample_study()

    api_orig = run_replay(sample=True, order="original")
    direct_orig = replay_study(
        cfg, trials, evaluate=evaluate_sequence, order="original"
    )
    assert api_orig == direct_orig

    api_rand = run_replay(sample=True, order="random", n_orders=12, seed=5)
    direct_rand = replay_study(
        cfg, trials, evaluate=evaluate_sequence, order="random", n_orders=12, seed=5
    )
    assert api_rand == direct_rand


def test_run_replay_sample_fdr_guard(monkeypatch):
    """Even in sample mode, correction='fdr' is refused with StudyError."""
    fdr_cfg = StudyConfig(
        study_id="sample-fdr",
        baseline="base",
        policies=("cand",),
        tasks=("t1",),
        correction="fdr",
    )
    monkeypatch.setattr(cli_mod, "load_sample_study", lambda: (fdr_cfg, []))
    with pytest.raises(StudyError, match="fdr"):
        run_replay(sample=True)


def test_run_replay_writes_svg_and_png_plots(tmp_path):
    """Interface STA-8: plot output renders stopping point marker in SVG and PNG."""
    study = _build_study_with_pairs(tmp_path, n_pairs=12)

    def stop_at_12(pairs, **_kwargs):
        used = min(12, len(pairs))
        return _make_traj(used, decision=DECISION_NEW_BETTER, stopping_point=used)

    svg_path = tmp_path / "evidence.svg"
    png_path = tmp_path / "evidence.png"

    summary = run_replay(study=study, plot_path=svg_path, evaluate=stop_at_12)
    assert isinstance(summary.comparisons[0], SingleReplayResult)
    assert summary.comparisons[0].stopping_point == 12
    svg_text = svg_path.read_text(encoding="utf-8")
    assert "<svg" in svg_text
    assert "STOP @ 12" in svg_text

    run_replay(study=study, plot_path=png_path, evaluate=stop_at_12)
    png_bytes = png_path.read_bytes()
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")


# ============================================================================
# Group 2: evallog replay CLI happy paths & formatting (REP-5, REP-6)
# ============================================================================


def test_cli_replay_sample_plain_and_json_parity():
    """REP-5 & REP-6: CLI --sample plain and --json match Python API output."""
    plain = _run_cli("replay", "--sample")
    assert plain.exit_code == 0
    assert plain.stderr == ""
    assert (
        "Study: libero-sample | baseline: pi05_base | order: original" in plain.stdout
    )
    assert "pi05_nas50 | libero_10_0:" in plain.stdout
    assert "stop=" in plain.stdout
    assert "agrees=" in plain.stdout

    as_json = _run_cli("replay", "--sample", "--json")
    assert as_json.exit_code == 0
    assert as_json.stderr == ""
    payload = json.loads(as_json.stdout)
    api = run_replay(sample=True, order="original")

    assert payload["study"]["study_id"] == "libero-sample"
    assert payload["order"] == "original"
    assert payload["n_orders"] == 1
    assert payload["seed"] is None
    assert len(payload["comparisons"]) == len(api.comparisons) == 6
    for got, exp in zip(payload["comparisons"], api.comparisons, strict=True):
        assert isinstance(exp, SingleReplayResult)
        assert got["policy"] == exp.policy
        assert got["task"] == exp.task
        assert got["decision"] == exp.decision
        assert got["stopping_point"] == exp.stopping_point
        assert got["pairs_used"] == exp.pairs_used
        assert got["trials_saved"] == exp.trials_saved
        assert got["matches_full_data"] == exp.matches_full_data


def test_cli_replay_random_plain_and_json_parity(tmp_path):
    """REP-5: CLI --order random matches run_replay with the same study and seed."""
    study = _build_study_with_pairs(tmp_path, n_pairs=20)
    plain = _run_cli(
        "replay",
        "--study",
        str(study),
        "--order",
        "random",
        "--n-orders",
        "15",
        "--seed",
        "7",
    )
    assert plain.exit_code == 0
    assert plain.stderr == ""
    assert "order: random (n=15, seed=7)" in plain.stdout
    assert "settled=" in plain.stdout
    assert "stop(min/med/max)=" in plain.stdout
    assert "med_saved=" in plain.stdout
    assert "agree=" in plain.stdout

    as_json = _run_cli(
        "replay",
        "--study",
        str(study),
        "--order",
        "random",
        "--n-orders",
        "15",
        "--seed",
        "7",
        "--json",
    )
    assert as_json.exit_code == 0
    assert as_json.stderr == ""
    payload = json.loads(as_json.stdout)
    api = run_replay(study=study, order="random", n_orders=15, seed=7)

    assert payload["order"] == "random"
    assert payload["n_orders"] == 15
    assert payload["seed"] == 7
    comp = payload["comparisons"][0]
    exp = api.comparisons[0]
    assert isinstance(exp, RandomReplayResult)
    assert comp["n_settled"] == exp.n_settled
    assert comp["n_undecided"] == exp.n_undecided
    assert comp["min_stopping_point"] == exp.min_stopping_point
    assert comp["median_stopping_point"] == exp.median_stopping_point
    assert comp["max_stopping_point"] == exp.max_stopping_point
    assert comp["agreement_rate"] == pytest.approx(exp.agreement_rate)


def test_cli_replay_formats_no_data_undecided_and_disagreement(tmp_path):
    """CLI formatting handles no-data, undecided, and full-data disagreement."""
    folder, _, _ = create_study(
        tmp_path, "mixed", "base", ["empty_pol", "active_pol"], ["t1"], max_trials=4
    )
    for idx in range(8):
        _add_pair(
            folder,
            task="t1",
            policy="active_pol",
            pair_id=f"p{idx}",
            base_success=0,
            pol_success=1,
            minute=idx,
        )

    def disagree_on_truncation(pairs, **_kwargs):
        if len(pairs) <= 4:
            return _make_traj(
                len(pairs), decision=DECISION_INCONCLUSIVE, stopping_point=len(pairs)
            )
        return _make_traj(6, decision=DECISION_NEW_BETTER, stopping_point=6)

    orig = _run_cli(
        "replay", "--study", str(folder), obj={"evaluator": disagree_on_truncation}
    )
    assert orig.exit_code == 0
    assert (
        "empty_pol | t1: no data (stop=undecided, pairs=0/0, saved=0, agrees=n/a)"
        in orig.stdout
    )
    assert (
        "active_pol | t1: inconclusive (stop=undecided, pairs=4/8, saved=0, agrees=no)"
        in orig.stdout
    )

    rand = _run_cli(
        "replay",
        "--study",
        str(folder),
        "--order",
        "random",
        "--n-orders",
        "5",
        "--seed",
        "0",
        obj={"evaluator": disagree_on_truncation},
    )
    assert rand.exit_code == 0
    assert "empty_pol | t1: no data (0 pairs)" in rand.stdout
    assert (
        "active_pol | t1: settled=0/5, undecided=5, stop(min/med/max)=none"
        in rand.stdout
    )
    assert "agree=0.0%" in rand.stdout


def test_cli_replay_plot_option_plain_and_json(tmp_path):
    """--plot writes SVG/PNG in original mode and keeps --json stdout pure."""
    svg_path = tmp_path / "sample.svg"
    png_path = tmp_path / "sample.png"

    plain = _run_cli("replay", "--sample", "--plot", str(svg_path))
    assert plain.exit_code == 0
    assert svg_path.is_file()
    assert "<svg" in svg_path.read_text(encoding="utf-8")
    assert f"Evidence plot written to {svg_path}" in plain.stdout

    as_json = _run_cli("replay", "--sample", "--plot", str(png_path), "--json")
    assert as_json.exit_code == 0
    assert png_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert "Evidence plot written" not in as_json.stdout
    parsed = json.loads(as_json.stdout)
    assert parsed["study"]["study_id"] == "libero-sample"


def test_cli_replay_default_cwd_injected_evaluator_and_read_only(tmp_path, monkeypatch):
    """Default --study uses CWD, honors ctx.obj evaluator, and never writes files."""
    study = _build_study_with_pairs(tmp_path, "cwd_study", n_pairs=6)
    before = _snapshot(study)
    monkeypatch.chdir(study)

    plain = _run_cli("replay")
    as_json = _run_cli("replay", "--json")
    rand = _run_cli("replay", "--order", "random", "--n-orders", "4", "--seed", "1")
    assert plain.exit_code == as_json.exit_code == rand.exit_code == 0
    assert "Study: cwd_study | baseline: base | order: original" in plain.stdout
    assert _snapshot(study) == before

    def stop_at_3(pairs, **_kwargs):
        return _make_traj(3, decision=DECISION_NEW_BETTER, stopping_point=3)

    injected = _run_cli("replay", obj={"evaluator": stop_at_3})
    assert injected.exit_code == 0
    assert "stop=3, pairs=3/6, saved=3, agrees=yes" in injected.stdout
    assert _snapshot(study) == before


# ============================================================================
# Group 3: CLI validation and error exit codes (1 and 2)
# ============================================================================


@pytest.mark.parametrize(
    ("args", "expected_fragment"),
    [
        (["replay", "--sample", "--order", "random", "--n-orders", "0"], "--n-orders"),
        (["replay", "--sample", "--order", "random", "--n-orders", "-3"], "--n-orders"),
        (["replay", "--sample", "--order", "random", "--seed", "-1"], "--seed"),
        (
            ["replay", "--sample", "--order", "random", "--plot", "out.svg"],
            "--plot is only supported with --order original",
        ),
        (["replay", "--sample", "--plot", "out.pdf"], ".svg or .png"),
        (["replay", "--sample", "--order", "shuffled"], "Invalid value"),
        (["replay", "--sample", "--bogus-flag"], "No such option"),
    ],
)
def test_cli_replay_usage_errors_exit_2(args, expected_fragment):
    """Bad CLI options exit with code 2 and explain the invalid option."""
    res = _run_cli(*args)
    assert res.exit_code == 2
    assert expected_fragment in res.stderr


def _study_missing_dir(root: Path) -> Path:
    return root / "does-not-exist"


def _study_deleted_yaml(root: Path) -> Path:
    folder = _build_study_with_pairs(root, "del_yaml", n_pairs=2)
    (folder / "study.yaml").unlink()
    return folder


def _study_tampered_yaml(root: Path) -> Path:
    folder = _build_study_with_pairs(root, "tampered", n_pairs=2)
    yaml_path = folder / "study.yaml"
    yaml_path.write_text(
        yaml_path.read_text(encoding="utf-8").replace("alpha: 0.05", "alpha: 0.15"),
        encoding="utf-8",
    )
    return folder


def _study_missing_fingerprint(root: Path) -> Path:
    folder = _build_study_with_pairs(root, "no_fp", n_pairs=2)
    (folder / "study.yaml.sha256").unlink()
    return folder


def _study_bad_trials_row(root: Path) -> Path:
    folder = _build_study_with_pairs(root, "bad_row", n_pairs=2)
    bad = {
        "trial_id": "bad-1",
        "study_id": "bad_row",
        "source": "sim",
        "timestamp": "2026-12-01T00:00:00+00:00",
        "policy": "base",
        "task": "t1",
        "success": "maybe",
        "pair_id": "pX",
    }
    with (folder / "trials.csv").open("a", encoding="utf-8", newline="") as handle:
        csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n").writerow(bad)
    return folder


def _study_fdr(root: Path) -> Path:
    folder, _, _ = create_study(
        root, "fdr_study", "base", ["cand"], ["t1"], correction="fdr"
    )
    return folder


@pytest.mark.parametrize(
    ("make_study", "fragment"),
    [
        (_study_missing_dir, "does not exist"),
        (_study_deleted_yaml, "Missing study.yaml"),
        (_study_tampered_yaml, "changed after the study was created"),
        (_study_missing_fingerprint, "study.yaml.sha256 is missing"),
        (_study_bad_trials_row, "Invalid trials.csv"),
        (_study_fdr, "fdr"),
    ],
    ids=[
        "missing-dir",
        "deleted-yaml",
        "tampered-yaml",
        "missing-sha256",
        "bad-trial-row",
        "fdr-unsupported",
    ],
)
def test_cli_replay_refuses_bad_study_exit_1(tmp_path, make_study, fragment):
    """Interface Logger: unusable or tampered studies write nothing and exit 1."""
    study = make_study(tmp_path)
    plot_target = tmp_path / "should_not_exist.svg"
    res = _run_cli("replay", "--study", str(study), "--plot", str(plot_target))
    assert res.exit_code == 1
    assert res.stdout == ""
    assert res.stderr.startswith("Error:")
    assert fragment in res.stderr
    assert not plot_target.exists()


def test_cli_replay_runtime_errors_exit_1(tmp_path, monkeypatch):
    """Evaluator errors, unwritable plot paths, and missing stats engine exit 1."""
    study = _build_study_with_pairs(tmp_path, n_pairs=4)

    def failing_eval(pairs, **_kwargs):
        raise ValueError("engine refused differences")

    err_eval = _run_cli(
        "replay", "--study", str(study), obj={"evaluator": failing_eval}
    )
    assert err_eval.exit_code == 1
    assert err_eval.stdout == ""
    assert err_eval.stderr == "Error: engine refused differences\n"

    blocker = tmp_path / "blocker_file"
    blocker.write_text("not a directory", encoding="utf-8")
    unwritable_plot = blocker / "plot.svg"
    err_plot = _run_cli("replay", "--study", str(study), "--plot", str(unwritable_plot))
    assert err_plot.exit_code == 1
    assert err_plot.stdout == ""
    assert err_plot.stderr.startswith("Error:")

    monkeypatch.setattr(
        cli_mod.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ModuleNotFoundError("no evallog.stats")),
    )
    err_stats = _run_cli("replay", "--study", str(study))
    assert err_stats.exit_code == 1
    assert err_stats.stdout == ""
    assert err_stats.stderr.startswith("Error:")
