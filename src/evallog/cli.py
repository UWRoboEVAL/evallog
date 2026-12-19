"""Command-line interface for evallog.

Commands: init, add, import, replay, report, status and dashboard.

Implements REP-5, REP-13, IMP-9, CLI-1 and CLI-2 using Click (< 9), keeping
business logic cleanly separated in ``evallog.study``, ``evallog.io``,
``evallog.replay``, ``evallog.report`` and ``evallog.status``.
"""

from __future__ import annotations

import dataclasses
import importlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import click

from evallog.io.aliases import read_aliases
from evallog.io.study_import import FORMATS, import_to_study
from evallog.logger import LogError, log_trial
from evallog.replay import (
    RandomReplayResult,
    SequenceEvaluator,
    SingleReplayResult,
    StudyReplaySummary,
    load_sample_study,
    replay_study,
)
from evallog.report import ReportFiles, generate_report, status_from_replay
from evallog.report.plots import write_replay_evidence_plot
from evallog.schema import SOURCES, Trial
from evallog.status import (
    compute_status,
    exit_code,
    format_status_table,
    status_to_json,
)
from evallog.store import StoreError
from evallog.study import (
    StudyConfig,
    StudyError,
    create_from_file,
    create_study,
    load_verified_study,
)


def resolve_evaluator(
    explicit: SequenceEvaluator | None = None,
) -> SequenceEvaluator:
    """Resolve the STA-8 sequential evaluator callable.

    Args:
        explicit: Optional caller-supplied evaluator matching
            ``SequenceEvaluator``. When ``None``, imports
            ``evallog.stats.evaluate_sequence``.

    Returns:
        A callable implementing the ``SequenceEvaluator`` protocol.

    Raises:
        StudyError: If ``evallog.stats`` is not available or exposes no
            callable evaluator.
    """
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

    raise StudyError(
        "Statistics engine (evallog.stats / STA-8) is not installed yet. "
        "Pass an evaluator via the Python API or wait for the stats module."
    )


def _format_replay_summary(summary: StudyReplaySummary) -> str:
    """Render a human-readable CLI summary for a ``StudyReplaySummary``.

    Args:
        summary: Replay summary across all comparisons in a study, produced in
            either ``"original"`` or ``"random"`` order.

    Returns:
        Multi-line terminal summary listing each comparison's decision,
        stopping point or distribution, trials saved, and agreement rate.
    """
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
            stop = (
                "undecided" if item.stopping_point is None else str(item.stopping_point)
            )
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
                lines.append(f"  {item.policy} | {item.task}: no data (0 pairs)")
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
    """Serialize a ``StudyReplaySummary`` to formatted JSON text.

    Args:
        summary: Replay summary dataclass tree to serialize.

    Returns:
        Pretty-printed JSON string representing ``summary``.
    """
    payload = dataclasses.asdict(summary)
    return json.dumps(payload, indent=2, default=str)


def _load_cli_inputs(
    study: str,
    sample: bool,
) -> tuple[StudyConfig, list[Trial], Path]:
    """Load verified study settings and trials from disk or the bundled sample.

    Args:
        study: Path to the study folder containing ``study.yaml`` and
            ``trials.csv``. Ignored when ``sample`` is ``True``.
        sample: When ``True``, load the bundled offline LIBERO sample dataset
            instead of reading from ``study``.

    Returns:
        Tuple ``(config, trials, root)`` holding validated ``StudyConfig``,
        ``Trial`` records in file order, and the study root directory
        (``Path(".")`` for ``sample=True``).

    Raises:
        StudyError: If the study cannot be loaded or verified, or if
            ``config.correction`` is ``"fdr"``.
    """
    if sample:
        config, trials = load_sample_study()
        if config.correction == "fdr":
            raise StudyError(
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
    """Execute sequential replay for a study folder or the bundled sample.

    Args:
        study: Path to the study directory when ``sample`` is ``False``.
        sample: When ``True``, replay the bundled offline LIBERO sample data.
        order: Pair ordering mode, either ``"original"`` or ``"random"``.
        n_orders: Number of random shuffles when ``order == "random"``.
        seed: Non-negative RNG seed when ``order == "random"``.
        plot_path: Optional ``.svg`` or ``.png`` output path for an evidence
            plot (supported only for ``order == "original"``).
        evaluate: Optional ``SequenceEvaluator`` override; defaults to
            ``evallog.stats.evaluate_sequence``.

    Returns:
        ``StudyReplaySummary`` with per-comparison trajectories or aggregated
        random-order stopping statistics.

    Raises:
        StudyError: If the study is missing, invalid, or uses ``"fdr"``.
        ValueError: If replay options or ``plot_path`` extension are invalid.
        OSError: If writing the evidence plot fails.

    Side effects:
        Reads study files (unless ``sample=True``). When ``plot_path`` is set,
        creates missing parent directories and writes the plot atomically.
        Never modifies ``study.yaml`` or ``trials.csv``.
    """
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
    """Generate self-contained HTML and CSV report files for a study or sample.

    Args:
        study: Path to the study directory when ``sample`` is ``False``.
        sample: When ``True``, report on the bundled offline LIBERO sample.
        output_dir: Destination folder for ``report.html`` and ``summary.csv``.
            Defaults to ``<study>/reports/`` or ``Path("reports")`` for sample.
        include_plot: Whether to embed an inline SVG evidence plot in HTML.
        evaluate: Optional ``SequenceEvaluator`` override; defaults to
            ``evallog.stats.evaluate_sequence``.

    Returns:
        ``ReportFiles`` with ``html_path``, ``csv_path``, and ``ReportData``.

    Raises:
        StudyError: If the study is missing, tampered with, or uses ``"fdr"``.
        ValueError: If evaluator inputs or comparison statuses are invalid.
        OSError: If creating ``output_dir`` or writing report files fails.

    Side effects:
        Creates ``output_dir`` if needed and atomically writes ``report.html``
        and ``summary.csv``. Never modifies ``study.yaml`` or ``trials.csv``.
    """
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
    """Extract an optional injected evaluator from Click context.

    Args:
        ctx: Active Click context object.

    Returns:
        The ``SequenceEvaluator`` stored under ``ctx.obj["evaluator"]``, or
        ``None`` if not configured.

    Side effects:
        Initializes ``ctx.obj`` to an empty dict if it is currently ``None``.
    """
    obj: dict[str, Any] = ctx.ensure_object(dict)
    return obj.get("evaluator")


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(package_name="evallog")
@click.pass_context
def main(ctx: click.Context) -> None:
    """Sequential robot policy evaluation: log, dashboard, status, replay, and report.

    \f
    Args:
        ctx: Root Click context shared across subcommands.

    Side effects:
        Ensures ``ctx.obj`` is initialized as a dictionary.
    """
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
    """Replay recorded trials through the sequential decision rules.

    \f
    Args:
        ctx: Click context (optionally carrying ``ctx.obj["evaluator"]``).
        study: Study directory path.
        sample: Whether to replay the bundled offline sample instead of ``study``.
        order: Pair ordering mode (``"original"`` or ``"random"``).
        n_orders: Shuffle count when ``order == "random"``.
        seed: Non-negative RNG seed when ``order == "random"``.
        plot_path: Optional ``.svg`` or ``.png`` path for the evidence plot.
        as_json: Whether to emit JSON instead of a human-readable summary.

    Raises:
        click.BadParameter: If ``--n-orders``, ``--seed``, or ``--plot``
            extension is invalid (exits with code 2).
        click.UsageError: If ``--plot`` is combined with ``--order random``
            (exits with code 2).

    Side effects:
        Prints replay output to stdout (or error text to stderr), optionally
        writes an evidence plot file, and exits with code 1 on runtime errors.
    """
    if order == "random" and n_orders < 1:
        raise click.BadParameter("must be an integer >= 1.", param_hint="'--n-orders'")
    if order == "random" and seed < 0:
        raise click.BadParameter(
            "must be a non-negative integer.", param_hint="'--seed'"
        )
    if plot_path is not None:
        if order != "original":
            raise click.UsageError("--plot is only supported with --order original.")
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
    except (StudyError, ValueError, TypeError, OSError) as exc:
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
    """Generate a self-contained HTML report and CSV summary.

    \f
    Args:
        ctx: Click context (optionally carrying ``ctx.obj["evaluator"]``).
        study: Study directory path.
        sample: Whether to report on the bundled offline sample instead of
            ``study``.
        output_dir: Optional destination directory for report outputs.
        no_plot: When ``True``, omit the inline SVG plot from ``report.html``.

    Side effects:
        Creates the output folder and writes ``report.html`` and
        ``summary.csv`` atomically, prints output paths to stdout (or errors
        to stderr), and exits with code 1 on failure.
    """
    try:
        files = run_report(
            study=study,
            sample=sample,
            output_dir=output_dir,
            include_plot=not no_plot,
            evaluate=_evaluator_from_ctx(ctx),
        )
    except (StudyError, ValueError, TypeError, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        ctx.exit(1)
        return

    click.echo(f"HTML report: {files.html_path}")
    click.echo(f"CSV summary: {files.csv_path}")


@main.command("status")
@click.option(
    "--study",
    default=".",
    show_default=True,
    help="Path to the study folder containing study.yaml and trials.csv.",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Print the result as JSON, for scripts and CI.",
)
@click.pass_context
def status_command(ctx: click.Context, study: str, as_json: bool) -> None:
    """Show, for each comparison, whether it can stop.

    Exit codes: 0 every comparison is settled and none says the baseline is
    better; 3 a comparison says the baseline is better; 4 a comparison is
    still open (keep going or no data); 1 the study cannot be read or the
    statistics engine refused it; 2 bad options. It never writes a file.
    """
    try:
        config, trials, _ = load_verified_study(study)
        statuses = compute_status(config, trials, evaluate=_evaluator_from_ctx(ctx))
    except (StudyError, ValueError, TypeError, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        ctx.exit(1)
        return
    click.echo(
        status_to_json(config, statuses)
        if as_json
        else format_status_table(config, statuses)
    )
    ctx.exit(exit_code(statuses))


def _number_or_text(text: str | None, kind: type) -> object:
    """Convert option text to ``kind``, or keep the text so the check names it."""
    if text is None:
        return None
    try:
        return kind(text)
    except ValueError:
        return text


@main.command("init")
@click.option("--name", default=None, help="Study name; also the folder name.")
@click.option("--baseline", default=None, help="Baseline policy.")
@click.option(
    "--policy",
    "policies",
    multiple=True,
    help="Policy compared against the baseline. Repeat for more.",
)
@click.option("--task", "tasks", multiple=True, help="Task. Repeat for more.")
@click.option("--metric", default=None, help="success or progress [default: success].")
@click.option(
    "--alpha", default=None, help="Error rate, > 0 and <= 0.20 [default: 0.05]."
)
@click.option(
    "--delta", default=None, help="Smallest meaningful difference [default: 0.10]."
)
@click.option(
    "--max-trials",
    default=None,
    help="Most complete pairs per comparison [default: 100].",
)
@click.option("--correction", default=None, help="fwer or fdr [default: fwer].")
@click.option(
    "--from",
    "from_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Copy every setting from this existing study.yaml.",
)
@click.option(
    "--dir",
    "root",
    type=click.Path(file_okay=False, path_type=Path),
    default=".",
    show_default=True,
    help="Folder to create the study folder in.",
)
@click.pass_context
def init_command(
    ctx: click.Context,
    name: str | None,
    baseline: str | None,
    policies: tuple[str, ...],
    tasks: tuple[str, ...],
    metric: str | None,
    alpha: str | None,
    delta: str | None,
    max_trials: str | None,
    correction: str | None,
    from_path: Path | None,
    root: Path,
) -> None:
    """Create a study folder with fixed settings.

    Exit codes: 0 created, 2 invalid settings, 1 the folder already exists
    or cannot be written.
    """
    options = {
        "metric": metric,
        "alpha": _number_or_text(alpha, float),
        "delta": _number_or_text(delta, float),
        "max_trials": _number_or_text(max_trials, int),
        "correction": correction,
    }
    try:
        if from_path is not None:
            given = [
                flag
                for flag, value in (
                    ("--baseline", baseline),
                    ("--policy", policies),
                    ("--task", tasks),
                    *((f"--{key.replace('_', '-')}", v) for key, v in options.items()),
                )
                if value
            ]
            if given:
                raise click.UsageError(
                    f"--from copies every setting; do not combine it with "
                    f"{', '.join(given)}."
                )
            folder, config, defaults_used = create_from_file(
                from_path, root, name or ""
            )
        else:
            folder, config, defaults_used = create_study(
                root, name or "", baseline or "", policies, tasks, **options
            )
    except StudyError as exc:
        click.echo(f"Error: {exc}", err=True)
        ctx.exit(2 if exc.problems else 1)
        return
    except OSError as exc:
        click.echo(f"Error: could not create the study: {exc}", err=True)
        ctx.exit(1)
        return

    n_policies, n_tasks = len(config.policies), len(config.tasks)
    click.echo(f"Created study: {folder.resolve()}")
    click.echo(
        f"Comparisons: {len(config.comparisons)} "
        f"({n_policies} {'policy' if n_policies == 1 else 'policies'} x "
        f"{n_tasks} {'task' if n_tasks == 1 else 'tasks'}, "
        f"each against baseline {config.baseline})"
    )
    if defaults_used:
        used = ", ".join(f"{key}={getattr(config, key)}" for key in defaults_used)
        click.echo(f"Settings from defaults: {used}")
    else:
        click.echo("Settings from defaults: none")


@main.command("add")
@click.argument("study_dir", type=click.Path(path_type=Path))
@click.option("--policy", required=True, help="Policy that ran the trial.")
@click.option("--task", required=True, help="Task of the trial.")
@click.option("--success", required=True, help="1 if the trial succeeded, else 0.")
@click.option(
    "--source",
    type=click.Choice(SOURCES),
    default="real",
    show_default=True,
    help="Where the trial ran.",
)
@click.option("--progress", default=None, help="Progress score from 0 to 1.")
@click.option(
    "--pair-id",
    default=None,
    help="Shared by the trials of each policy that form a pair.",
)
@click.option(
    "--condition-id", default=None, help="Starting condition, such as init_00."
)
@click.option("--failure-mode", default=None, help="Why the trial failed, if it did.")
@click.option("--evaluator", default=None, help="Who ran or judged the trial.")
@click.option("--seed", default=None, help="Random seed, a whole number.")
@click.option("--machine", default=None, help="Machine the trial ran on.")
@click.option("--software-version", default=None, help="Software version used.")
@click.option(
    "--timestamp",
    default=None,
    help="ISO 8601 time with a time zone [default: now, in UTC].",
)
@click.pass_context
def add_command(ctx: click.Context, study_dir: Path, **fields: str | None) -> None:
    """Check one trial and add it to the study in STUDY_DIR.

    Exit codes: 0 added (even with warnings), 2 the trial is invalid,
    1 the study cannot be read or the trial cannot be written.
    """
    row = {field: value for field, value in fields.items() if value is not None}
    try:
        result = log_trial(study_dir, row)
    except LogError as exc:
        click.echo("Error: the trial was not added:", err=True)
        for message in exc.messages:
            click.echo(f"  - {message}", err=True)
        ctx.exit(2)
        return
    except (StudyError, StoreError, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        ctx.exit(1)
        return

    click.echo(f"Added trial {result.trial.trial_id}")
    for warning in result.warnings:
        click.echo(f"Warning: {warning}", err=True)


def _parse_renames(pairs: tuple[str, ...]) -> dict[str, str]:
    """Turn ``("result=success",)`` into ``{"result": "success"}``.

    Args:
        pairs: The values of ``--rename``, each written as OLD=NEW.

    Returns:
        A dict from each old column name to its new name.

    Raises:
        click.BadParameter: A value is not written as OLD=NEW.
    """
    renames = {}
    for pair in pairs:
        old, _, new = pair.partition("=")
        if not old or not new:
            message = f"use OLD=NEW, not {pair!r}"
            raise click.BadParameter(message, param_hint="--rename")
        renames[old] = new
    return renames


@main.command("import")
@click.argument("file", type=click.Path(exists=True, path_type=Path))
@click.option(
    "--format",
    "file_format",
    type=click.Choice(FORMATS),
    default="csv",
    show_default=True,
    help="csv for a trial CSV file, roboarena for a RoboArena dump folder.",
)
@click.option(
    "--task",
    default=None,
    help="The task for all RoboArena trials, such as roboarena.",
)
@click.option(
    "--study",
    default=".",
    show_default=True,
    help="The study folder, made by evallog init.",
)
@click.option(
    "--aliases",
    "alias_file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="CSV file with the columns alias and name.",
)
@click.option(
    "--rename",
    "rename_pairs",
    multiple=True,
    help="Rename a column of a CSV file, such as result=success. Repeat for more.",
)
@click.pass_context
def import_command(
    ctx: click.Context,
    file: Path,
    file_format: str,
    task: str | None,
    study: str,
    alias_file: Path | None,
    rename_pairs: tuple[str, ...],
) -> None:
    """Import trials into a study, from a CSV file or a RoboArena dump.

    FILE is a trial CSV file, or with --format roboarena, a RoboArena dump
    folder. Valid rows are added to the study. Rejected rows are saved,
    with their reasons, next to FILE, such as trials.rejected.csv for
    trials.csv.

    Exit codes: 0 when the file was checked, even if every row was
    rejected; 1 when the file was refused and nothing was added; 2 for
    bad options.
    """
    renames = _parse_renames(rename_pairs)
    try:
        aliases = read_aliases(alias_file) if alias_file else None
        counts = import_to_study(
            file,
            study,
            aliases=aliases,
            renames=renames,
            file_format=file_format,
            task=task,
        )
    except (StudyError, StoreError, ValueError, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        click.echo("Nothing was added.", err=True)
        ctx.exit(1)
        return

    click.echo(f"Imported: {counts.imported}")
    click.echo(f"Rejected: {counts.rejected}")
    if counts.rejected_file is not None:
        click.echo(f"Rejected rows and their reasons: {counts.rejected_file}")


@main.command("dashboard")
@click.option(
    "--study",
    default=".",
    show_default=True,
    help="The study folder, made by evallog init.",
)
@click.pass_context
def dashboard_command(ctx: click.Context, study: str) -> None:
    """Open the dashboard of a study in the browser (needs Streamlit).

    Stop it with Ctrl+C. Exit code 1 when the study cannot be read or
    Streamlit is not installed.
    """
    try:
        load_verified_study(study)
    except (StudyError, OSError) as exc:
        click.echo(f"Error: {exc}", err=True)
        ctx.exit(1)
        return
    # Only look for Streamlit, never import it: it is an optional extra.
    if importlib.util.find_spec("streamlit") is None:
        click.echo(
            "Install the dashboard extra: pip install 'evallog[dashboard]'", err=True
        )
        ctx.exit(1)
        return

    app = Path(__file__).with_name("dashboard.py")
    command = [sys.executable, "-m", "streamlit", "run", str(app)]
    # The dashboard has no login, so only this computer may connect.
    command += ["--server.address", "localhost"]
    try:
        result = subprocess.run([*command, "--", "--study", study], check=False)
    except KeyboardInterrupt:
        return
    ctx.exit(result.returncode)
