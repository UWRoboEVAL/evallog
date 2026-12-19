"""Tests for evallog.report.export and evallog.cli report (REP-11..REP-13)."""

from __future__ import annotations

import csv
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from click.testing import CliRunner

import evallog.cli as cli_mod
import evallog.report.export as export_mod
from evallog.cli import main, run_report
from evallog.logger import log_trial
from evallog.replay import (
    DECISION_BASELINE_BETTER,
    DECISION_INCONCLUSIVE,
    DECISION_KEEP_GOING,
    DECISION_NEW_BETTER,
    DECISION_NO_DATA,
    DECISION_NO_DIFF,
    ComparisonTrajectory,
    StepRecord,
    load_sample_study,
)
from evallog.report import (
    CSV_FIELDS,
    ComparisonStatus,
    build_report_data,
    generate_report,
    render_csv_summary,
    render_html_report,
    write_csv_summary,
    write_html_report,
)
from evallog.schema import FIELDS, Trial
from evallog.status import compute_status
from evallog.study import StudyConfig, StudyError, create_study


def _run_cli(*args: str, obj: dict[str, object] | None = None):
    """Invoke the ``evallog`` CLI with ``args`` and return Click's Result."""
    return CliRunner().invoke(main, list(args), obj=obj)


def _study_config(
    *,
    study_id: str = "report-study",
    baseline: str = "base",
    policies: tuple[str, ...] = ("p1", "p2"),
    tasks: tuple[str, ...] = ("t1", "t2", "t3"),
    correction: str = "fwer",
) -> StudyConfig:
    """Build a StudyConfig for report export tests."""
    return StudyConfig(
        study_id=study_id,
        baseline=baseline,
        policies=policies,
        tasks=tasks,
        metric="success",
        alpha=0.05,
        delta=0.10,
        max_trials=100,
        correction=correction,  # type: ignore[arg-type]
    )


def _make_traj(
    n_pairs: int,
    *,
    decision: str,
    stopping_point: int | None,
    bounds: tuple[float, float] = (0.12, 0.48),
) -> ComparisonTrajectory:
    """Build a synthetic ComparisonTrajectory of ``n_pairs`` steps."""
    steps = []
    for idx in range(1, n_pairs + 1):
        step_dec = decision if idx == n_pairs else DECISION_KEEP_GOING
        steps.append(StepRecord(idx, bounds[0], bounds[1], step_dec))
    return ComparisonTrajectory(
        steps=tuple(steps),
        stopping_point=stopping_point,
        decision=decision,
        pairs_used=n_pairs,
    )


def _trial(
    trial_id: str,
    policy: str,
    *,
    task: str = "t1",
    failure_mode: str | None = None,
) -> Trial:
    """Build a synthetic Trial with optional failure mode."""
    return Trial(
        trial_id=trial_id,
        study_id="report-study",
        source="sim",
        timestamp=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
        policy=policy,
        task=task,
        success=0 if failure_mode else 1,
        failure_mode=failure_mode,
    )


def _build_study_with_pairs(
    root: Path,
    name: str = "demo",
    *,
    policies: tuple[str, ...] = ("cand",),
    tasks: tuple[str, ...] = ("t1",),
    n_pairs: int = 12,
    correction: str = "fwer",
    failure_mode: str | None = None,
) -> Path:
    """Create a study folder populated with ``n_pairs`` paired trials."""
    folder, _, _ = create_study(
        root,
        name,
        "base",
        list(policies),
        list(tasks),
        max_trials=100,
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
                row = {
                    "source": "sim",
                    "policy": pol,
                    "task": task,
                    "success": "1" if failure_mode is None else "0",
                    "pair_id": pair_id,
                    "timestamp": pol_ts.isoformat(),
                }
                if failure_mode is not None:
                    row["failure_mode"] = failure_mode
                log_trial(folder, row)
    return folder


# ============================================================================
# Group 1: HTML/CSV rendering, parity, and XSS escaping (REP-11, REP-12)
# ============================================================================


def test_render_csv_and_html_parity_all_decisions():
    """REP-11 & REP-12: CSV and self-contained HTML share exact 6-state parity."""
    cfg = _study_config(policies=("p1", "p2"), tasks=("t1", "t2", "t3"))
    statuses = [
        ComparisonStatus("p1", "t1", DECISION_NEW_BETTER, 18, 0.125, 0.475, 18, 1, 0),
        ComparisonStatus(
            "p1", "t2", DECISION_BASELINE_BETTER, 25, -0.60, -0.10, 25, 0, 2
        ),
        ComparisonStatus("p1", "t3", DECISION_NO_DIFF, 40, -0.05, 0.05, 40),
        ComparisonStatus("p2", "t1", DECISION_INCONCLUSIVE, 100, -0.08, 0.22, None),
        ComparisonStatus("p2", "t2", DECISION_KEEP_GOING, 12, -0.15, 0.35, None),
        # (p2, t3) omitted -> DECISION_NO_DATA
    ]
    trials = [
        _trial("b1", "base", failure_mode=""),
        _trial("a1", "p1", failure_mode="timeout"),
        _trial("a2", "p1", failure_mode="timeout"),
        _trial("a3", "p1", failure_mode="grasp_fail"),
        # p2 has 0 trials -> renders "None recorded" row in failure table
    ]
    data = build_report_data(
        cfg, statuses, trials, generated_at=datetime(2026, 12, 13, 19, 0, tzinfo=UTC)
    )

    csv_text = render_csv_summary(data)
    parsed_rows = list(csv.DictReader(csv_text.splitlines()))
    assert tuple(parsed_rows[0].keys()) == CSV_FIELDS
    assert len(parsed_rows) == 6

    html_text = render_html_report(data, embedded_plot_html=None)
    assert html_text.startswith("<!DOCTYPE html>")
    assert '<meta name="viewport"' in html_text
    assert "font-size: 1rem;" in html_text
    assert ".table-scroll" in html_text
    assert "http://" not in html_text and "https://" not in html_text
    assert 'src="//' not in html_text and 'href="//' not in html_text
    assert "No evidence plot included in this report." in html_text
    assert "Waudby-Smith, I., &amp; Ramdas, A. (2024)" in html_text

    # Colorblind-safe text-prefixed badges for all 6 decisions
    for badge_label in (
        "[+] New policy better",
        "[-] Baseline better",
        "[=] No meaningful difference",
        "[?] Inconclusive",
        "[...] Keep going",
        "[0] No data",
    ):
        assert badge_label in html_text

    # Failure modes table shows p1 failures plus "None recorded" for base & p2
    assert '<td>p1</td><td>timeout</td><td class="num">2</td>' in html_text
    assert '<td>p1</td><td>grasp_fail</td><td class="num">1</td>' in html_text
    assert '<td>base</td><td>None recorded</td><td class="num">0</td>' in html_text
    assert '<td>p2</td><td>None recorded</td><td class="num">0</td>' in html_text

    # Exact row-by-row parity between Data, CSV, and HTML
    for row, csv_row in zip(data.rows, parsed_rows, strict=True):
        assert csv_row["study_id"] == cfg.study_id
        assert csv_row["baseline"] == cfg.baseline
        assert csv_row["policy"] == row.policy
        assert csv_row["task"] == row.task
        assert csv_row["decision"] == row.decision
        assert csv_row["status_kind"] == row.status_kind
        assert int(csv_row["pairs_used"]) == row.pairs_used
        assert csv_row["stopping_point"] == (
            "" if row.stopping_point is None else str(row.stopping_point)
        )
        assert csv_row["lower"] == ("" if row.lower is None else f"{row.lower:.6f}")
        assert csv_row["upper"] == ("" if row.upper is None else f"{row.upper:.6f}")
        assert csv_row["conclusion"] == row.conclusion
        assert row.conclusion in html_text


def test_render_html_report_all_blank_failures_and_xss_escaping():
    """REP-9 & REP-11: escapes HTML/script payloads and renders 'None recorded'."""
    cfg = _study_config(
        study_id='<script>alert("study")</script>',
        baseline='base"&1',
        policies=('pol<img src=x onerror="1">',),
        tasks=("task<b>1</b>",),
    )
    trials = [
        Trial(
            trial_id="t1",
            study_id=cfg.study_id,
            source="sim",
            timestamp=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
            policy=cfg.policies[0],
            task=cfg.tasks[0],
            success=0,
            failure_mode='<script>alert("fail")</script>',
        )
    ]
    with_xss_failure = build_report_data(cfg, [], trials)
    html_xss = render_html_report(with_xss_failure)
    assert "<script>" not in html_xss
    assert "onerror=" not in html_xss or "&quot;" in html_xss
    assert "&lt;script&gt;alert(&quot;study&quot;)&lt;/script&gt;" in html_xss
    assert "&lt;script&gt;alert(&quot;fail&quot;)&lt;/script&gt;" in html_xss
    assert "&lt;b&gt;1&lt;/b&gt;" in html_xss

    clean_cfg = _study_config(policies=("cand",), tasks=("t1",))
    no_fail_data = build_report_data(
        clean_cfg, [], [_trial("t1", "cand", failure_mode="   ")]
    )
    html_clean = render_html_report(no_fail_data)
    assert "<p>None recorded</p>" in html_clean


# ============================================================================
# Group 2: Atomic writes & generate_report (REP-11, REP-12, STA-8 interface)
# ============================================================================


def test_write_html_csv_atomic_and_failure_cleanup(tmp_path, monkeypatch):
    """Atomic writes create parent dirs cleanly and leave no partials on failure."""
    cfg = _study_config(policies=("cand",), tasks=("t1",))
    data = build_report_data(cfg, [])

    out_dir = tmp_path / "nested" / "reports"
    html_path = write_html_report(data, out_dir / "report.html")
    csv_path = write_csv_summary(data, out_dir / "summary.csv")
    assert html_path.is_file()
    assert csv_path.is_file()
    assert not list(out_dir.glob(".*.tmp"))

    sentinel = "PRESERVED CONTENT"
    csv_path.write_text(sentinel, encoding="utf-8")

    def boom(_src, _dst):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(export_mod.os, "replace", boom)
    with pytest.raises(OSError, match="simulated replace failure"):
        write_csv_summary(data, csv_path)

    assert csv_path.read_text(encoding="utf-8") == sentinel
    assert not list(out_dir.glob(".*.tmp"))


def test_generate_report_auto_embed_no_plot_and_sta8_interface(tmp_path):
    """Interface STA-8: stopping_point=12 marks pair 12 & matches CSV/HTML."""
    cfg = _study_config(policies=("cand",), tasks=("t1",))
    traj = _make_traj(
        12, decision=DECISION_NEW_BETTER, stopping_point=12, bounds=(0.14, 0.52)
    )
    status = ComparisonStatus(
        "cand",
        "t1",
        DECISION_NEW_BETTER,
        12,
        0.14,
        0.52,
        12,
        trajectory=traj,
    )

    with_plot = generate_report(cfg, [status], output_dir=tmp_path / "with_plot")
    html_with_plot = with_plot.html_path.read_text(encoding="utf-8")
    csv_rows = list(
        csv.DictReader(with_plot.csv_path.read_text(encoding="utf-8").splitlines())
    )
    assert len(csv_rows) == 1
    assert csv_rows[0]["decision"] == DECISION_NEW_BETTER
    assert csv_rows[0]["stopping_point"] == "12"
    assert csv_rows[0]["lower"] == "0.140000"
    assert csv_rows[0]["upper"] == "0.520000"
    assert "<svg" in html_with_plot
    assert "STOP @ 12" in html_with_plot
    assert "[+0.140, +0.520]" in html_with_plot

    without_plot = generate_report(
        cfg,
        [status],
        output_dir=tmp_path / "no_plot",
        html_filename="custom.html",
        csv_filename="custom.csv",
        include_plot=False,
    )
    assert without_plot.html_path.name == "custom.html"
    assert without_plot.csv_path.name == "custom.csv"
    html_no_plot = without_plot.html_path.read_text(encoding="utf-8")
    assert "<svg" not in html_no_plot
    assert "No evidence plot included in this report." in html_no_plot

    custom_embed = generate_report(
        cfg,
        [status],
        output_dir=tmp_path / "custom_embed",
        embedded_plot_html='<div id="custom-slot">plot</div>',
    )
    assert '<div id="custom-slot">plot</div>' in custom_embed.html_path.read_text(
        encoding="utf-8"
    )

    # Empty statuses with include_plot=True omits SVG gracefully
    empty_files = generate_report(cfg, (), output_dir=tmp_path / "empty_statuses")
    empty_html = empty_files.html_path.read_text(encoding="utf-8")
    assert "<svg" not in empty_html
    assert "No evidence plot included in this report." in empty_html


# ============================================================================
# Group 3: run_report API and evallog report CLI (REP-13, Logger interface)
# ============================================================================


def test_run_report_sample_default_and_parity(tmp_path, monkeypatch):
    """REP-13: run_report --sample writes to CWD/reports and matches compute_status."""
    monkeypatch.chdir(tmp_path)
    files = run_report(sample=True)
    assert files.html_path == Path("reports/report.html")
    assert files.csv_path == Path("reports/summary.csv")
    assert (tmp_path / "reports" / "report.html").is_file()
    assert (tmp_path / "reports" / "summary.csv").is_file()

    sample_cfg, sample_trials = load_sample_study()
    live_statuses = compute_status(sample_cfg, sample_trials)
    assert len(files.data.rows) == len(live_statuses) == 6
    for row, live in zip(files.data.rows, live_statuses, strict=True):
        assert (row.policy, row.task) == (live.policy, live.task)
        assert row.decision == live.decision
        assert row.stopping_point == live.stopping_point
        assert row.pairs_used == live.pairs_used
        assert row.lower == pytest.approx(live.lower)
        assert row.upper == pytest.approx(live.upper)
        assert row.unpaired_count == live.unpaired_count
        assert row.duplicate_count == live.duplicate_count

    fdr_cfg = _study_config(correction="fdr")
    monkeypatch.setattr(cli_mod, "load_sample_study", lambda: (fdr_cfg, []))
    with pytest.raises(StudyError, match="fdr"):
        run_report(sample=True, output_dir=tmp_path / "fdr_out")


def test_cli_report_sample_with_and_without_plot(tmp_path):
    """REP-11..REP-13: CLI --sample creates self-contained HTML + CSV."""
    out_plot = tmp_path / "sample_plot"
    res = _run_cli("report", "--sample", "--out", str(out_plot))
    assert res.exit_code == 0
    assert res.stderr == ""
    html_file = out_plot / "report.html"
    csv_file = out_plot / "summary.csv"
    assert f"HTML report: {html_file}" in res.stdout
    assert f"CSV summary: {csv_file}" in res.stdout

    html_text = html_file.read_text(encoding="utf-8")
    assert "<svg" in html_text
    assert "STOP @ 41" in html_text
    assert "STOP @ 37" in html_text
    # No external asset links (only inline SVG XML/RDF metadata namespaces may exist).
    html_without_svg = re.sub(r"<svg\b.*?</svg>", "", html_text, flags=re.DOTALL)
    assert "http://" not in html_without_svg and "https://" not in html_without_svg
    assert "<script" not in html_text.lower()
    assert "<link" not in html_text.lower()
    csv_rows = list(csv.DictReader(csv_file.read_text(encoding="utf-8").splitlines()))
    assert len(csv_rows) == 6

    out_no_plot = tmp_path / "sample_no_plot"
    res_no = _run_cli("report", "--sample", "--out", str(out_no_plot), "--no-plot")
    assert res_no.exit_code == 0
    no_plot_html = (out_no_plot / "report.html").read_text(encoding="utf-8")
    assert "<svg" not in no_plot_html
    assert "No evidence plot included in this report." in no_plot_html


def test_cli_report_cwd_zero_trials_failures_and_injected_evaluator(
    tmp_path, monkeypatch
):
    """Handles default CWD study, 0-trial studies, failure modes, and STA-8 mock."""
    empty_study, _, _ = create_study(tmp_path, "empty_study", "base", ["cand"], ["t1"])
    monkeypatch.chdir(empty_study)
    # 0-trial report works even without evallog.stats
    orig_import = cli_mod.importlib.import_module
    monkeypatch.setattr(
        cli_mod.importlib,
        "import_module",
        lambda name: (
            (_ for _ in ()).throw(ModuleNotFoundError("no stats"))
            if name == "evallog.stats"
            else orig_import(name)
        ),
    )
    res_empty = _run_cli("report")
    assert res_empty.exit_code == 0
    assert (empty_study / "reports" / "report.html").is_file()
    assert (empty_study / "reports" / "summary.csv").is_file()
    empty_csv = list(
        csv.DictReader(
            (empty_study / "reports" / "summary.csv")
            .read_text(encoding="utf-8")
            .splitlines()
        )
    )
    assert empty_csv[0]["decision"] == DECISION_NO_DATA
    assert "<p>None recorded</p>" in (
        empty_study / "reports" / "report.html"
    ).read_text(encoding="utf-8")

    monkeypatch.setattr(cli_mod.importlib, "import_module", orig_import)

    # Populated study with failure_mode and custom evaluator stopping at 12
    full_study = _build_study_with_pairs(
        tmp_path, "full_study", n_pairs=14, failure_mode="drop_object"
    )

    def stop_at_12(pairs, **_kwargs):
        used = min(12, len(pairs))
        return _make_traj(
            used, decision=DECISION_NEW_BETTER, stopping_point=used, bounds=(0.15, 0.55)
        )

    res_full = _run_cli(
        "report", "--study", str(full_study), obj={"evaluator": stop_at_12}
    )
    assert res_full.exit_code == 0
    report_html = (full_study / "reports" / "report.html").read_text(encoding="utf-8")
    summary_rows = list(
        csv.DictReader(
            (full_study / "reports" / "summary.csv")
            .read_text(encoding="utf-8")
            .splitlines()
        )
    )
    assert summary_rows[0]["stopping_point"] == "12"
    assert summary_rows[0]["lower"] == "0.150000"
    assert "STOP @ 12" in report_html
    assert "drop_object" in report_html


def _study_missing_dir(root: Path) -> Path:
    return root / "missing_study"


def _study_deleted_yaml(root: Path) -> Path:
    folder = _build_study_with_pairs(root, "del_yaml", n_pairs=2)
    (folder / "study.yaml").unlink()
    return folder


def _study_tampered_yaml(root: Path) -> Path:
    folder = _build_study_with_pairs(root, "tampered", n_pairs=2)
    yaml_path = folder / "study.yaml"
    yaml_path.write_text(
        yaml_path.read_text(encoding="utf-8").replace("alpha: 0.05", "alpha: 0.20"),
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
        "success": "not_0_or_1",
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
def test_cli_report_refuses_bad_or_tampered_study_writes_nothing(
    tmp_path, make_study, fragment
):
    """REP-13 & Interface Logger: refused studies write nothing and exit 1."""
    study = make_study(tmp_path)
    out_dir = tmp_path / "out_reports"
    res = _run_cli("report", "--study", str(study), "--out", str(out_dir))
    assert res.exit_code == 1
    assert res.stdout == ""
    assert res.stderr.startswith("Error:")
    assert fragment in res.stderr
    assert not out_dir.exists()
    if study.exists():
        assert not (study / "reports" / "report.html").exists()
        assert not (study / "reports" / "summary.csv").exists()


def test_cli_report_runtime_and_usage_errors(tmp_path, monkeypatch):
    """Evaluator errors, unwritable --out, missing stats, and bad flags exit 1/2."""
    study = _build_study_with_pairs(tmp_path, n_pairs=4)

    def failing_eval(pairs, **_kwargs):
        raise ValueError("engine refused report pairs")

    out_eval = tmp_path / "out_eval"
    res_eval = _run_cli(
        "report",
        "--study",
        str(study),
        "--out",
        str(out_eval),
        obj={"evaluator": failing_eval},
    )
    assert res_eval.exit_code == 1
    assert res_eval.stdout == ""
    assert res_eval.stderr == "Error: engine refused report pairs\n"
    assert not out_eval.exists()

    blocker = tmp_path / "blocker_file"
    blocker.write_text("not a dir", encoding="utf-8")
    res_unwritable = _run_cli(
        "report", "--study", str(study), "--out", str(blocker / "reports")
    )
    assert res_unwritable.exit_code == 1
    assert res_unwritable.stdout == ""
    assert res_unwritable.stderr.startswith("Error:")

    res_file_out = _run_cli("report", "--sample", "--out", str(blocker))
    assert res_file_out.exit_code == 2
    assert res_file_out.stderr

    res_bad_flag = _run_cli("report", "--sample", "--bogus-flag")
    assert res_bad_flag.exit_code == 2
    assert "No such option" in res_bad_flag.stderr

    monkeypatch.setattr(
        cli_mod.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ModuleNotFoundError("no evallog.stats")),
    )
    out_missing_stats = tmp_path / "out_no_stats"
    res_missing_stats = _run_cli(
        "report", "--study", str(study), "--out", str(out_missing_stats)
    )
    assert res_missing_stats.exit_code == 1
    assert res_missing_stats.stdout == ""
    assert res_missing_stats.stderr.startswith("Error:")
    assert not out_missing_stats.exists()


def test_libero_1500_trial_report_and_status_parity(tmp_path):
    """End-to-end 1,500-trial LIBERO report matches compute_status 20/20."""
    data_csv = (
        Path(__file__).resolve().parent.parent / "data" / "libero_full_trials.csv"
    )
    folder, _, _ = create_study(
        tmp_path,
        "libero-full",
        "pi05_base",
        ["pi05_nas50", "pi05_noise015"],
        [f"libero_10_{i}" for i in range(10)],
    )
    res_imp = _run_cli("import", str(data_csv), "--study", str(folder))
    assert res_imp.exit_code == 0

    out_dir = tmp_path / "libero_reports"
    res_rep = _run_cli("report", "--study", str(folder), "--out", str(out_dir))
    assert res_rep.exit_code == 0
    csv_rows = list(
        csv.DictReader(
            (out_dir / "summary.csv").read_text(encoding="utf-8").splitlines()
        )
    )
    assert len(csv_rows) == 20
    html_text = (out_dir / "report.html").read_text(encoding="utf-8")
    assert "STOP @ 42" in html_text
    assert "STOP @ 38" in html_text

    res_status = _run_cli("status", "--study", str(folder), "--json")
    assert res_status.exit_code == 3
    status_lines = res_status.stdout
    assert re.search(r'"decision": "baseline is better"', status_lines)
    by_key = {(r["policy"], r["task"]): r for r in csv_rows}
    assert by_key[("pi05_noise015", "libero_10_4")]["stopping_point"] == "42"
    assert by_key[("pi05_noise015", "libero_10_8")]["stopping_point"] == "38"
