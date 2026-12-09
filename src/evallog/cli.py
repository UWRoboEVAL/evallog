"""Command-line interface for evallog replay and report generation.

Implements REP-5 and REP-13 using Click (< 9), keeping business logic cleanly
separated in ``evallog.replay`` and ``evallog.report``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib
import json
from pathlib import Path
from typing import Any

import click
import yaml

from evallog.replay import (
    RandomReplayResult,
    SequenceEvaluator,
    SingleReplayResult,
    StudyConfig,
    StudyReplaySummary,
    load_sample_study,
    load_study_config,
    load_trials_from_csv,
    replay_study,
)
from evallog.report import ReportFiles, generate_report, status_from_replay
from evallog.report.plots import write_replay_evidence_plot
from evallog.schema import Trial

_FINGERPRINT_CANDIDATES: tuple[str, ...] = (
    "study.yaml.sha256",
    ".study.yaml.sha256",
    ".fingerprint",
)


class StudyCLIError(Exception):
    """Domain or file error mapped to CLI exit code 1."""


def verify_study_fingerprint(study_dir: Path) -> None:
    """Verify ``study.yaml`` against any stored fingerprint file in ``study_dir``."""
    settings_path = study_dir / "study.yaml"
    if not settings_path.is_file():
        raise StudyCLIError(f"Missing study.yaml in {study_dir}.")

    actual_hash = hashlib.sha256(settings_path.read_bytes()).hexdigest()
    for name in _FINGERPRINT_CANDIDATES:
        fp_path = study_dir / name
        if not fp_path.is_file():
            continue
        raw = fp_path.read_text(encoding="utf-8").strip()
        expected_hash = raw.split()[0].lower() if raw else ""
        if not expected_hash or expected_hash != actual_hash:
            raise StudyCLIError(
                f"study.yaml in {study_dir} changed after creation "
                "(fingerprint mismatch). Create a new study instead."
            )
        return


def load_verified_study(study_dir: str | Path) -> tuple[StudyConfig, list[Trial], Path]:
    """Load and validate ``study.yaml`` and ``trials.csv`` from ``study_dir``."""
    root = Path(study_dir)
    if not root.is_dir():
        raise StudyCLIError(f"Study folder does not exist: {root}")

    verify_study_fingerprint(root)
    try:
        config = load_study_config(root / "study.yaml")
    except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
        raise StudyCLIError(f"Invalid study.yaml in {root}: {exc}") from exc

    if config.correction == "fdr":
        raise StudyCLIError(
            "Correction method 'fdr' is not supported yet; use 'fwer'."
        )

    trials_path = root / "trials.csv"
    if not trials_path.is_file():
        raise StudyCLIError(f"Missing trials.csv in {root}.")
    try:
        trials = load_trials_from_csv(trials_path)
    except (OSError, ValueError, TypeError) as exc:
        raise StudyCLIError(f"Invalid trials.csv in {root}: {exc}") from exc

    return config, trials, root


def resolve_evaluator(
    explicit: SequenceEvaluator | None = None,
) -> SequenceEvaluator:
    """Resolve the STA-8 sequential evaluator or raise ``StudyCLIError``."""
    if explicit is not None:
        return explicit

    try:
        stats_mod = importlib.import_module("evallog.stats")
    except ModuleNotFoundError:
        stats_mod = None

    if stats_mod is not None:
        for attr in ("evaluate_sequence", "evaluate_paired_sequence"):
            candidate = getattr(stats_mod, attr, None)
            if callable(candidate):
                return candidate

    raise StudyCLIError(
        "Statistics engine (evallog.stats / STA-8) is not installed yet. "
        "Pass an evaluator via the Python API or wait for the stats module."
    )


def _format_replay_summary(summary: StudyReplaySummary) -> str:
    """Render a human-readable CLI summary for a ``StudyReplaySummary``."""
    lines = [
        f"Study: {summary.study.study_id} | baseline: {summary.study.baseline} "
        f"| order: {summary.order}"
        + (
            f" (n={summary.n_orders}, seed={summary.seed})"
            if summary.order == "random"
            else ""
        )
    ]
    for item in summary.comparisons:
        if isinstance(item, SingleReplayResult):
            stop = "undecided" if item.stopping_point is None else str(item.stopping_point)
            agree = (
                "n/a"
                if item.matches_full_data is None
                else ("yes" if item.matches_full_data else "no")
            )
            lines.append(
                f"  {item.policy} | {item.task}: {item.decision} "
                f"(stop={stop}, pairs={item.pairs_used}/{item.available_pairs}, "
                f"saved={item.trials_saved}, agrees={agree})"
            )
        elif isinstance(item, RandomReplayResult):
            if item.available_pairs == 0:
                lines.append(
                    f"  {item.policy} | {item.task}: no data (0 pairs)"
                )
            else:
                stop_range = (
                    "none"
                    if item.min_stopping_point is None
                    else (
                        f"{item.min_stopping_point}/{item.median_stopping_point:g}/"
                        f"{item.max_stopping_point}"
                    )
                )
                agree_pct = (
                    "n/a"
                    if item.agreement_rate is None
                    else f"{item.agreement_rate * 100:.1f}%"
                )
                lines.append(
                    f"  {item.policy} | {item.task}: settled={item.n_settled}/"
                    f"{item.n_orders}, undecided={item.n_undecided}, "
                    f"stop(min/med/max)={stop_range}, "
                    f"med_saved={item.median_trials_saved:g}, agree={agree_pct}"
                )
    return "\n".join(lines)


def _replay_to_json(summary: StudyReplaySummary) -> str:
    """Serialize ``StudyReplaySummary`` to JSON cleanly."""
    payload = dataclasses.asdict(summary)
    return json.dumps(payload, indent=2, default=str)


def _load_cli_inputs(
    study: str,
    sample: bool,
) -> tuple[StudyConfig, list[Trial], Path]:
    """Load study inputs either from ``--sample`` or a study folder."""
    if sample:
        config, trials = load_sample_study()
        if config.correction == "fdr":
            raise StudyCLIError(
                "Correction method 'fdr' is not supported yet; use 'fwer'."
            )
        return config, trials, Path(".")
    return load_verified_study(study)


def run_replay(
    *,
    study: str | Path = ".",
    sample: bool = False,
    order: str = "original",
    n_orders: int = 100,
    seed: int = 0,
    plot_path: str | Path | None = None,
    evaluate: SequenceEvaluator | None = None,
) -> StudyReplaySummary:
    """Execute replay for a study folder or bundled sample (Python API helper)."""
    config, trials, _ = _load_cli_inputs(str(study), sample)
    evaluator = resolve_evaluator(evaluate)
    summary = replay_study(
        config,
        trials,
        evaluate=evaluator,
        order=order,  # type: ignore[arg-type]
        n_orders=n_orders,
        seed=seed,
    )
    if plot_path is not None:
        write_replay_evidence_plot(summary, plot_path)
    return summary


def run_report(
    *,
    study: str | Path = ".",
    sample: bool = False,
    output_dir: str | Path | None = None,
    include_plot: bool = True,
    evaluate: SequenceEvaluator | None = None,
) -> ReportFiles:
    """Generate HTML and CSV report files for a study folder or sample."""
    config, trials, root = _load_cli_inputs(str(study), sample)
    target_dir = (
        Path(output_dir)
        if output_dir is not None
        else (Path("reports") if sample else root / "reports")
    )

    if not trials:
        statuses = ()
    else:
        evaluator = resolve_evaluator(evaluate)
        summary = replay_study(
            config,
            trials,
            evaluate=evaluator,
            order="original",
        )
        statuses = tuple(
            status_from_replay(item)
            for item in summary.comparisons
            if isinstance(item, SingleReplayResult)
        )

    return generate_report(
        config,
        statuses,
        trials,
        output_dir=target_dir,
        include_plot=include_plot,
    )


def _evaluator_from_ctx(ctx: click.Context) -> SequenceEvaluator | None:
    """Extract an optional injected evaluator from Click context."""
    obj: dict[str, Any] = ctx.ensure_object(dict)
    return obj.get("evaluator")


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(package_name="evallog")
@click.pass_context
def main(ctx: click.Context) -> None:
    """Sequential robot policy evaluation replay and reporting."""
    ctx.ensure_object(dict)


@main.command("replay")
@click.option(
    "--study",
    default=".",
    show_default=True,
    help="Path to the study folder containing study.yaml and trials.csv.",
)
@click.option(
    "--sample",
    is_flag=True,
    help="Replay the bundled offline LIBERO sample dataset.",
)
@click.option(
    "--order",
    type=click.Choice(["original", "random"]),
    default="original",
    show_default=True,
    help="Replay pairs in original order or seeded random shuffles.",
)
@click.option(
    "--n-orders",
    type=int,
    default=100,
    show_default=True,
    help="Number of random pair shuffles when --order random is used.",
)
@click.option(
    "--seed",
    type=int,
    default=0,
    show_default=True,
    help="Non-negative RNG seed when --order random is used.",
)
@click.option(
    "--plot",
    "plot_path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Optional .svg or .png output path for the evidence plot (original order only).",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Print replay summary as JSON.",
)
@click.pass_context
def replay_command(
    ctx: click.Context,
    study: str,
    sample: bool,
    order: str,
    n_orders: int,
    seed: int,
    plot_path: Path | None,
    as_json: bool,
) -> None:
    """Replay recorded trials through the sequential decision rules."""
    if order == "random" and n_orders < 1:
        raise click.BadParameter(
            "must be an integer >= 1.", param_hint="'--n-orders'"
        )
    if order == "random" and seed < 0:
        raise click.BadParameter(
            "must be a non-negative integer.", param_hint="'--seed'"
        )
    if plot_path is not None:
        if order != "original":
            raise click.UsageError(
                "--plot is only supported with --order original."
            )
        if plot_path.suffix.lower() not in (".svg", ".png"):
            raise click.BadParameter(
                "file extension must be .svg or .png.", param_hint="'--plot'"
            )

    try:
        summary = run_replay(
            study=study,
            sample=sample,
            order=order,
            n_orders=n_orders,
            seed=seed,
            plot_path=plot_path,
            evaluate=_evaluator_from_ctx(ctx),
        )
    except (StudyCLIError, ValueError, TypeError, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        ctx.exit(1)
        return

    if as_json:
        click.echo(_replay_to_json(summary))
    else:
        click.echo(_format_replay_summary(summary))
        if plot_path is not None:
            click.echo(f"Evidence plot written to {plot_path}")


@main.command("report")
@click.option(
    "--study",
    default=".",
    show_default=True,
    help="Path to the study folder containing study.yaml and trials.csv.",
)
@click.option(
    "--sample",
    is_flag=True,
    help="Generate a report for the bundled offline LIBERO sample dataset.",
)
@click.option(
    "--out",
    "output_dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Output folder for report.html and summary.csv (defaults to <study>/reports/).",
)
@click.option(
    "--no-plot",
    is_flag=True,
    help="Omit the embedded evidence plot from the HTML report.",
)
@click.pass_context
def report_command(
    ctx: click.Context,
    study: str,
    sample: bool,
    output_dir: Path | None,
    no_plot: bool,
) -> None:
    """Generate a self-contained HTML report and CSV summary."""
    try:
        files = run_report(
            study=study,
            sample=sample,
            output_dir=output_dir,
            include_plot=not no_plot,
            evaluate=_evaluator_from_ctx(ctx),
        )
    except (StudyCLIError, ValueError, TypeError, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        ctx.exit(1)
        return

    click.echo(f"HTML report: {files.html_path}")
    click.echo(f"CSV summary: {files.csv_path}")
