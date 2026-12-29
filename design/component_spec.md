# Component Specification

evallog has four components. Each component section uses the same template. Responsibility IDs such as IMP-1 come from `design/responsibilities.md`.

| Component | Owner |
|---|---|
| [Data import](#data-import) | Suhang |
| [LIBERO rollouts and logger](#libero-rollouts-and-logger) | Hao |
| [Statistics engine](#statistics-engine) | Kevin |
| [Report and dashboard](#report-and-dashboard) | Abhishek |

## Data import

**Purpose:** Read results that already exist, so evallog can analyze them: trial CSV files, RoboArena records, and success counts from papers.

**Responsibilities**

- Read a trial CSV file, with optional column renames (IMP-1).
- Read RoboArena sessions, one trial per policy, paired by session (IMP-2).
- Replace policy aliases with standard names (IMP-3).
- Check each row with the shared trial rules from `schema.py` (IMP-4).
- Reject rows whose policy or task is not in the study, with the reason (IMP-5).
- Add all valid rows at once, in file order (IMP-6), and save invalid rows with their reasons (IMP-7).
- Refuse a file that was already imported. The study lists imported files in `imports.txt` (IMP-8).
- Print how many rows were imported and rejected, and set the exit code (IMP-9).
- Read and check a file of paper results (IMP-10, IMP-11), and join it with our trials by policy name (IMP-12).

**Inputs**

| Input | Kind and shape | Required |
|---|---|---|
| File | Path to a trial CSV file, a RoboArena dump folder, or a paper results CSV file | Yes |
| Format | `csv` or `roboarena`. Paper results are read in Python with `read_paper_results` | No; `csv` by default |
| Study | A study folder made by `evallog init` | No; the current folder by default |
| Task name | Text, such as `roboarena`. All RoboArena trials go under this task | For `roboarena` |
| Alias file | CSV with the columns `alias` and `name`. One alias has only one name | No |
| Column renames | Pairs such as `result=success` | No, `csv` only |

What each file holds:

- **Trial CSV:** one row per trial. It needs `source`, `policy`, `task` and `success`, and `progress` too when the study compares progress. TrialStore fills in `trial_id`, `study_id` and a missing `timestamp`. Other columns, such as `note`, are not saved.
- **RoboArena:** one `metadata.yaml` per session, with `binary_success` (0 or 1) and `partial_success` (0 to 1) for each policy. Evaluator email addresses are not copied.
- **Paper results CSV:** one row per reported result, with `paper`, `policy`, `task`, `successes`, `trials` and `source`. `successes` and `trials` are whole numbers, `trials` is more than 0, and `successes` is at most `trials`. Other columns, such as `note`, are kept.

**Outputs**

| Case | Output | To |
|---|---|---|
| All rows valid | Rows added to `trials.csv` in file order; counts printed; exit code 0 | TrialStore, user |
| Some rows invalid | Valid rows added; invalid rows and their reasons saved next to the file, such as `trials.rejected.csv` for `trials.csv`; counts printed; exit code 0 | TrialStore, user |
| All rows invalid | Nothing added; invalid rows and their reasons saved next to the file; counts printed; exit code 0. The file can be imported again, for example with an alias file | User |
| Empty file, or header only | Nothing added; a message says the file is empty; exit code 1 | User |
| Refused: unreadable file, missing or repeated column, missing or invalid RoboArena session file, file already imported, or `study.yaml` changed | Nothing added; a message says why; exit code 1 | User |
| Paper results | Valid paper rows joined with our trials by policy name | User |

**Interfaces**

| With | Data import sends | Data import gets back |
|---|---|---|
| User, through the CLI | Counts, messages and the exit code | The command, its options and the file |
| `schema.py` (LIBERO rollouts and logger) | One row | Nothing if the row is valid, or the reason it is invalid |
| TrialStore (LIBERO rollouts and logger) | All valid rows at once | Success, or failure with nothing written |
| `check_against_study` (LIBERO rollouts and logger) | One row and the study settings | Nothing, or every way the row does not fit the study |

**Use-case evidence**

- Issue #11 Import Existing Records: load CSV and RoboArena files as they are, map policy aliases, list invalid rows, keep the file order, and run in a pipeline.
- Issue #9 Log a Trial: logging uses the same row checks as import.
- User stories of Riley and Priya: they check results that papers report. The course also asks for a join of two data sources with different granularity: a paper gives one total per policy, and our trials give one row per trial.

**Failure or uncertainty behavior**

- File missing, unreadable or empty: add nothing and say why.
- Required column missing, or a column name used twice: add nothing and name the column.
- RoboArena folder without session files, or a session file that cannot be read: add nothing and name the folder or file.
- Invalid row: reject only that row, with its reason.
- Policy or task not in the study: reject the row, with the reason.
- A study that compares progress, and a row without progress: reject the row, with the reason.
- A `trial_id` already in the study, or in an earlier row of the file: reject the row, with the reason.
- Paper result without a trial count: reject the row.
- Writing fails partway: add nothing.

**Checks**

At least one check for each responsibility, plus two for the interfaces.

| ID | Given | Expect |
|---|---|---|
| IMP-1 | `data/libero_full_trials.csv` | 1,500 trials |
| IMP-1 | An empty CSV | Nothing added; a message says the file is empty |
| IMP-2 | A RoboArena session with 2 policies | 2 trials with the same `pair_id` |
| IMP-3 | An alias file that maps `pi0.5` to `pi05_base` | Trials use `pi05_base` |
| IMP-4 | A row with `progress` 1.3 | Rejected, with a reason |
| IMP-5 | A CSV row with a policy that is not in the study | Rejected, with a reason that names the policy |
| IMP-6 | `data/libero_full_trials.csv` | Trials keep the file order |
| IMP-7 | A CSV with 9 valid rows and 1 invalid row | The rejected file holds the invalid row and its reason |
| IMP-8 | The same file imported twice | The second import adds nothing and exits with code 1 |
| IMP-9 | A CSV with 9 valid rows and 1 invalid row | Counts: 9 imported, 1 rejected; exit code 0 |
| IMP-10 | A paper results file with 3 rows | 3 paper results |
| IMP-11 | A paper row with 30 successes out of 25 trials | Rejected, with a reason |
| IMP-12 | A paper row and LIBERO trials, both for `pi05_base` | One joined row with both results |
| Interface: `schema.py` | `schema.py` rejects a row | Its reason appears in the rejected file |
| Interface: TrialStore | TrialStore reports a failed write | `trials.csv` unchanged; exit code 1 |

**Open questions**

- None for now. The first version does not compute intervals for paper results; that is "Analyze Reported Counts" in the Future Version of `use_cases.md`.

## LIBERO rollouts and logger

**Purpose:** Create a study with fixed settings, record trials, and give the other components one safe way to read a study. It also provides the LIBERO trial data for testing and demos.

**Responsibilities**

- Fill missing settings with defaults (STU-1), check them (STU-2), and write the study folder (STU-3).
- Copy settings from an existing `study.yaml` (STU-4), and refuse to overwrite a study (STU-5).
- Print a summary of the new study (STU-6).
- Save a fingerprint of `study.yaml` in `study.yaml.sha256` and check it on every read (STU-7). The fingerprint is the SHA-256 of the parsed settings (canonical JSON with sorted keys), not of the file bytes, so editing a comment or the spacing is not a change. A study without `study.yaml.sha256` is refused. Load a study for other components (STU-8).
- Check each row with the shared trial rules in `schema.py` (IMP-4).
- Check a trial against the study (LOG-1), and fill `trial_id`, `study_id` and a missing `timestamp` (LOG-2).
- Append trials through TrialStore without changing earlier rows (LOG-3), and keep saved rows after a crash (LOG-4).
- Warn about unpaired or repeated trials and mismatched conditions (LOG-5, LOG-6).
- Log the same way from the CLI and the API (LOG-7), and read all trials for other components (LOG-8).
- Convert LeRobot output to trials (LIB-1), run the noise variant (LIB-2), and provide the LIBERO-10 data (LIB-3).

**Inputs**

| Input | Kind and shape | Required |
|---|---|---|
| Study settings | Name, baseline, policies, tasks, metric, alpha, delta, maximum trials, correction method; as CLI options or an existing `study.yaml` | Name, baseline, policies and tasks. The rest have defaults |
| One trial | `source`, `policy`, `task`, `success`, plus optional fields such as `progress` and `pair_id` | Yes, for `evallog add` |
| Many trials | Rows already checked by Data import | Yes, for a batch append |
| LeRobot output | The `lerobot-eval` output folder | Only for the LIBERO scripts |

Defaults: alpha 0.05, delta 0.10, maximum trials 100 (complete pairs), correction `fwer`.

Trial rules in `schema.py`:

- `success` is required for every trial and must be exactly `0` or `1`. `progress` is empty or a number from 0 to 1.
- `source` is `real`, `sim` or `roboarena`. `timestamp` is ISO 8601 with a time zone.
- A missing `pair_id` gives a warning, not an error. Blank values count as missing; unknown columns are ignored.

**Outputs**

| Case | Output | To |
|---|---|---|
| Study created | A folder with `study.yaml`, its fingerprint `study.yaml.sha256`, an empty `trials.csv` and `reports/`; a summary; exit code 0 | User |
| Trial logged | One new row in `trials.csv`; the trial ID and any warnings; exit code 0 | User, script |
| Invalid settings or trial | Nothing written; one message per problem; a non-zero exit code | User, script |
| Batch append | All rows written, or none | Data import |
| Study read | Settings, comparisons and all trials in file order | Statistics engine, Report |
| `study.yaml` changed | Nothing read or written; a non-zero exit code | User, every component |

**Interfaces**

| With | Logger sends | Logger gets back |
|---|---|---|
| User, through the CLI (`evallog init`, `evallog add`) | Messages and the exit code | The command and its options |
| Data import | `check_row(row)`: nothing, or the reasons the row is invalid. `find_problems(row, complete=False)`: errors and warnings. Batch append: success, or failure with nothing written | One row; all valid rows |
| Statistics engine, Report and dashboard | Settings, comparisons and all trials | A study folder |

**Use-case evidence**

- Issue #8 Create a Study: defaults, plain-language settings, and settings fixed at creation.
- Issue #9 Log a Trial: a short command between resets, the same behavior from the CLI and the API, clear error messages, and no lost trials after a crash.
- Issues #10 to #13: every component reads the study through the same loader.

**Failure or uncertainty behavior**

- Invalid setting or trial: write nothing, and report every problem at once.
- Study folder already exists, a setting in `study.yaml` changed, or `study.yaml.sha256` is missing: refuse.
- Crash during a write: earlier rows are never changed, and no half row is saved.
- Missing `pair_id`, a repeated trial, or mismatched conditions: save and warn. The Statistics engine decides which trials it uses (STA-3).
- An imported row with its own `study_id`: replace it with the study's ID. A `trial_id` already in the study: reject the row.

**Checks**

| ID | Given | Expect |
|---|---|---|
| STU-1 | Only name, baseline, 1 policy and 1 task | Default values in `study.yaml` |
| STU-2 | alpha 0.20, 0.21 and 0 | 0.20 accepted; the others rejected, and no folder created |
| STU-3 | A new study | An explanation above each setting; `trials.csv` has only the header |
| STU-4 | An existing `study.yaml` and a new name | Same settings, new name |
| STU-5 | The same study created twice | The second call fails; no file changes |
| STU-6 | 2 policies and 3 tasks | The summary says 6 comparisons |
| STU-7 | One setting value changed in `study.yaml`; a comment changed; `study.yaml.sha256` deleted | The value change and the deleted fingerprint make the next read fail; the comment change does not |
| STU-8 | Loading a new study | Settings and comparisons match `study.yaml` |
| IMP-4 | `source` `Sim`, `success` `yes`, `progress` `1.3` | Three errors for that row |
| LOG-1 | A policy that is not in the study | Rejected, with the allowed policies |
| LOG-2 | A trial without `trial_id` and `timestamp` | Both filled in, in UTC |
| LOG-3 | Logging 3 trials | 3 new rows; earlier rows unchanged |
| LOG-4 | The process stops during a write | Only whole rows in `trials.csv` |
| LOG-5 | A trial without `pair_id` | Saved, with a warning |
| LOG-6 | A pair with different `condition_id` | Saved, with a warning |
| LOG-7 | The same trial through the CLI and the API | The same row and messages |
| LOG-8 | A study holding `data/libero_full_trials.csv` | 1,500 trials in file order |
| LIB-1 to LIB-3 | `data/libero_full_trials.csv` | 3 policies × 500 trials; success 96.0%, 85.8%, 79.4% |
| Interface: Data import | A batch append fails partway | `trials.csv` unchanged |

**Open questions**

- Which exit codes do refused commands use? Issue #10 uses 1 and 2 for program and usage errors.

## Statistics engine

**Purpose:** Tell the study owner, after any trial, whether each comparison can stop. For each comparison it computes an interval for the difference between the new policy and the baseline that stays valid however often it is checked, applies the decision rules, and gives the result to people (`evallog status`) and to scripts (JSON and the exit code). Replay and the report use the same interval history. This version controls errors with Bonferroni (`correction: fwer`) only; `fdr` (e-BH) is a later version.

**Responsibilities**

- List the comparisons (STA-1), pair the trials in `timestamp` order (STA-2), and use the first of duplicate trials and count unpaired and duplicate trials (STA-3). These reuse `StudyConfig.comparisons` in `study.py` and `extract_paired_trials` in `replay.py`; they are not written again.
- Map each paired difference from [−1, 1] to [0, 1] for the interval, and map the interval back (STA-4).
- Compute a betting confidence sequence for one comparison at alpha / K (STA-5).
- Apply the decision rules in order after each pair, and keep the first decision (STA-6).
- Report "no data" and "inconclusive" (STA-7).
- Record the interval after each pair and the pair where the decision was reached, in the `ComparisonTrajectory` format of `model.py` (STA-8).
- Check the interval against confseq and by simulation (STA-9).
- Print the status table with STOP and a one-line reason (CLI-1), and give a JSON result and the exit code (CLI-2).

**Parts**

| File | Function | Does | Responsibilities |
|---|---|---|---|
| `stats/cs.py` | `betting_cs(z, alpha)` | Interval for the mean of values in [0, 1], one per step, as two arrays (empty for no values). Knows nothing about policies or pairs. Refuses a value outside [0, 1] or an `alpha` outside 0 to 1 | STA-5 |
| `stats/decision.py` | `decide_step(lower, upper, delta)` | Returns the first rule that holds for one interval, or nothing. Refuses an interval with lower above upper or a NaN bound | STA-6 |
| `stats/engine.py` | `evaluate_sequence(pairs, *, alpha, delta, max_trials, num_comparisons, correction)` | Checks the inputs, computes alpha / K, maps the differences, calls `betting_cs` and `decide_step` pair by pair, builds the `ComparisonTrajectory` | STA-4, STA-6, STA-7, STA-8 |
| `stats/__init__.py` | | Exports `evaluate_sequence`, the name `cli.py` looks for | STA-8 |
| `status.py` | `compute_status(config, trials)` | For each comparison: `extract_paired_trials`, first `max_trials` pairs, `evaluate_sequence`, `status_from_trajectory` | CLI-1, CLI-2 |
| `status.py` | `interval_reset_pair(trajectory)` | The first pair where the interval widens, which is where the running intersection became empty; nothing if it never widens | CLI-1 |
| `status.py` | `format_status_table(config, statuses)`, `status_to_json(config, statuses)`, `exit_code(statuses)` | Terminal table, JSON text, exit code | CLI-1, CLI-2 |
| `cli.py` | `evallog status` | Loads the study with `load_verified_study`, calls `status.py`, prints, exits | CLI-1, CLI-2 |

Reused without change: `StudyConfig` and `load_verified_study` (`study.py`); `extract_paired_trials` (`replay.py`); `PairedTrial`, `StepRecord`, `ComparisonTrajectory` and the six decision strings (`model.py`); `ComparisonStatus`, `status_from_trajectory` and `format_conclusion` (`status.py`); `OPEN_DECISIONS` (`model.py`).

**Inputs**

| Input | Kind and shape | Required |
|---|---|---|
| Study settings | `StudyConfig` loaded and verified by `load_verified_study`: `baseline`, `policies`, `tasks`, `metric`, `alpha`, `delta`, `max_trials`, `correction` | Yes |
| Trials | `list[Trial]` in file order | Yes; may be empty |
| Ordered pairs (`evaluate_sequence`) | `Sequence[PairedTrial]` in the order to use. Only `difference` (policy − baseline, from −1 to 1) is read. The caller has already cut it to `max_trials` | Yes; may be empty |
| `alpha`, `num_comparisons` | The overall alpha (0 to 1) and K (whole number, 1 or more). The engine divides | Yes |
| `delta`, `max_trials` | Margin for "no meaningful difference" (0 to 1); maximum number of pairs (1 or more) | Yes |
| `correction` | Only `fwer` is supported | Yes |
| CLI options | `--study PATH` (default: current folder), `--json` | No |

**Outputs**

`evaluate_sequence` returns one `ComparisonTrajectory`:

| Field | Meaning |
|---|---|
| `steps` | One `StepRecord(pair_index, lower, upper, decision)` per pair used. `pair_index` starts at 1; `lower` and `upper` are on the difference scale (−1 to 1); `decision` is "keep going" until the last step, which holds the final decision |
| `stopping_point` | The pair where the decision was made: the deciding pair, or `max_trials` for "inconclusive". `None` for "keep going" and "no data" |
| `decision` | One of the six strings in `model.py` |
| `pairs_used` | `stopping_point` when decided; otherwise the number of pairs given; 0 for "no data" |

| Case | Output | To |
|---|---|---|
| A rule holds at pair t | `steps` for pairs 1 to t; the rule's decision; `stopping_point` t. Later pairs are not used | Status, replay, report |
| `max_trials` pairs and no rule held | "inconclusive" at pair `max_trials` | Status, replay, report |
| Fewer than `max_trials` pairs and no rule held | "keep going"; `stopping_point` `None` | Status, replay, report |
| No pairs | No steps; "no data"; `stopping_point` `None`; `pairs_used` 0 | Status, replay, report |
| `evallog status` | One row per comparison: STOP for settled comparisons, the decision, pairs used, interval, and the one-line reason from `format_conclusion`. Then the warnings: the unpaired and duplicate counts, and each comparison whose interval was reset, with the pair where it happened. Exit code 0, 3 or 4 | User |
| `evallog status --json` | The same result as JSON on standard output: `study_id`, `alpha`, `num_comparisons`, `per_comparison_alpha`, `exit_code`, and one object per comparison (`policy`, `task`, `decision`, `settled`, `pairs_used`, `stopping_point`, `lower`, `upper`, `unpaired_count`, `duplicate_count`, `interval_reset_pair`, `reason`) | Script, CI |
| Refused: missing or changed study, invalid `trials.csv`, `correction: fdr` | A message that says why; exit code 1. A wrong option: exit code 2 | User, script |

Exit code: 3 if any comparison says "baseline is better"; otherwise 4 if any comparison is "keep going" or "no data"; otherwise 0. "Inconclusive" and "no meaningful difference" count as settled.

**Interfaces**

| With | Statistics engine sends | Statistics engine gets back |
|---|---|---|
| User, through the CLI (`evallog status`) | The table or JSON, messages and the exit code | `--study`, `--json` |
| LIBERO rollouts and logger (STU-7, STU-8, LOG-8) | A study folder | Verified `StudyConfig` and all trials in file order, from `load_verified_study` in `study.py` |
| Report and dashboard: replay (REP-2, REP-3) | A `ComparisonTrajectory` for each ordered pair sequence | The ordered pairs, `alpha`, `delta`, `max_trials`, K and `correction`. For the full-data result, replay passes all pairs with a larger `max_trials` |
| Report and dashboard: shared code | Nothing | `extract_paired_trials` with the unpaired and duplicate counts; `status_from_trajectory` and `format_conclusion` for each row |

**Use-case evidence**

- Issue #10 Check Comparison Decisions: one line per comparison with the decision, trial count and interval; a stated error rate that holds however often the user checks and covers all comparisons (alpha / K); success and progress metrics; a visible STOP and a one-line reason; a machine-readable result and exit codes 0, 3 and 4; "inconclusive" at the maximum number of trials and "no data" without pairs; the status command only reads the study.
- Issue #12 Replay Records and Issue #13 Generate a Report: both use the same interval history (STA-8) instead of their own statistics.
- Waudby-Smith and Ramdas (2024), Estimating means of bounded random variables by betting: the method behind STA-5.

**Failure or uncertainty behavior**

- No pairs: "no data". It is not a decision; the comparison stays open.
- `max_trials` reached without a decision: "inconclusive". It is final.
- After a decision, later pairs are not used and do not change it.
- More pairs than `max_trials` given: only the first `max_trials` are used.
- `correction: fdr`: refuse with "Correction method 'fdr' is not supported yet; use 'fwer'." Any other value that is not `fwer`: refuse with "Unsupported correction method" and the value (the messages of `validate_supported_correction` in `model.py`, which `replay.py` also uses).
- `alpha` or `delta` not above 0 and below 1, `num_comparisons` or `max_trials` not a whole number of 1 or more, or a difference outside −1 to 1 (or NaN): refuse with a `ValueError` that names the value.
- `decide_step` gets an interval with `lower` above `upper`, or a `lower` or `upper` that is NaN: refuse with a `ValueError` that names the values. Neither can happen when the engine works correctly, so this catches a bug upstream instead of returning a wrong decision or `None` without notice.
- The running intersection is empty (lower above upper): `betting_cs` uses that pair's own interval for that step. Once it is empty it stays empty, so every later step uses its own interval too. At the first such pair the interval widens (the upper limit rises or the lower limit falls), and it never widens otherwise.
- An empty intersection has two possible causes: chance, with probability at most alpha / K when the mean difference stays the same during the whole study; or a change during the study, for example a new policy version or a changed environment. The pair's own interval is a fallback that keeps the output usable. It is not a conclusion about the data after the change.
- `evallog status` looks for the first pair where the interval widens and shows a warning that names the comparison and the pair, and asks the user to check. It looks only at the pairs up to the decision, because later pairs are not used; a change after the decision is not detected. In a `ComparisonTrajectory` the reset can only be the deciding pair: while no rule holds, the interval contains 0, and an interval that lies entirely outside it is entirely above 0 or entirely below 0, so a rule holds at that pair. In practice the warning is rare: the interval gets very narrow before the intersection becomes empty, and an interval narrower than `delta` always satisfies a rule, so the comparison has usually stopped earlier.
- `betting_cs` gets a value outside 0 to 1 (or NaN), or an `alpha` not between 0 and 1: refuse with a `ValueError` that names the value. For no values it returns two empty arrays.
- Unpaired and duplicate trials are not used; `evallog status` shows their counts as a warning.
- Missing or changed `study.yaml`: refuse before computing; exit code 1.
- `evallog status` never writes a file.

**Checks**

At least one check for each responsibility, plus two for the interfaces.

| ID | Given | Expect |
|---|---|---|
| STA-1 to STA-3 | Covered by the replay checks (REP-1); see the replay interface check below | Status uses the same pairs as replay |
| STA-4 | Differences −1, 0 and +1 | 0, 0.5 and 1 inside; the returned interval is on the difference scale |
| STA-5 | Fixed inputs and the stored confseq results | Lower and upper match within 1e-6 at every step |
| STA-5 | 50 values of 0, then 150 values of 1, `alpha` 0.05 | The interval first widens at step 155, where the running intersection becomes empty; from there each step has its own interval |
| STA-5 | `alpha` 0.05 and `num_comparisons` 20 | The interval is computed at 0.0025 |
| STA-5 | `correction` `fdr` | Refused |
| STA-6 | Interval [0.02, 0.08], `delta` 0.10 | "no meaningful difference" (checked before "new policy is better") |
| STA-6 | Interval [0.04, 0.21], `delta` 0.10 | "new policy is better" |
| STA-6 | Interval [−0.30, −0.05], `delta` 0.10 | "baseline is better" |
| STA-6 | Decided at pair 37, with 60 pairs given | 37 steps; `stopping_point` 37; `pairs_used` 37 |
| STA-7 | No pairs | "no data"; no steps |
| STA-7 | 100 pairs, no rule holds, `max_trials` 100 | "inconclusive"; `stopping_point` 100 |
| STA-7 | 40 pairs, no rule holds, `max_trials` 100 | "keep going"; `stopping_point` `None`; `pairs_used` 40 |
| STA-8 | Any input | `pair_index` runs from 1; lower ≤ upper; the interval never widens (except at a step where the running intersection is empty); every decision is one of the six strings |
| STA-9 | 1,000 simulated sequences with a known mean | The interval misses the true mean at some step in at most alpha of them, within simulation error |
| STA-9 | 1,000 simulated studies of two equal policies | A winner is called in at most alpha of them, within simulation error |
| CLI-1 | 1 settled, 1 "keep going" and 1 "no data" comparison | 3 rows; STOP only on the settled one; each row has its reason |
| CLI-1 | A comparison whose interval widens at pair 12 | A warning that names the comparison and pair 12; no such warning for the other comparisons |
| CLI-2 | One comparison says "baseline is better" | Exit code 3; the JSON parses and has one object per comparison |
| CLI-2 | No "baseline is better", one "keep going" | Exit code 4 |
| CLI-2 | All settled, one of them "inconclusive" | Exit code 0 |
| Interface: replay | The bundled sample, original order | Replay decisions and stopping points match `evallog status` |
| Interface: report | A trajectory with `stopping_point` 12 | The summary row shows the interval of step 12 |

**Open questions**

- Abhishek: `steps` stop at the deciding pair. Does the evidence plot work with that? **Resolved (yes):** `src/evallog/report/plots.py` plots steps `1..len(steps)`, handles 1-step and multi-step trajectories, and marks `stopping_point` with a `STOP @ N` callout (verified in `tests/test_plots.py`).
- Should `extract_paired_trials` and the shared types move to `evallog.stats` or a shared module? Not needed before the freeze.
- Who computes the intervals for paper results (open question in Data import)? No STA responsibility covers it now.

## Report and dashboard

**Purpose:** Replay recorded trials (in original chronological/file order or seeded random orders) through the sequential decision rules, turn study results into a self-contained HTML report, colorblind-safe evidence plots, and a CSV summary, and expose the optional local Streamlit dashboard (`evallog dashboard`, `src/evallog/dashboard.py`).

**Responsibilities**

- Order recorded pairs chronologically (stable sort by `timestamp`, breaking ties by `trials.csv` file order) or generate `N` seeded random shuffles of complete pairs (REP-1).
- Replay each ordered sequence through `STA-8` to capture the stopping point, decision, and undecided comparisons (REP-2).
- Compare each replay decision against the full-data result and compute hypothetical trials saved (REP-3).
- Aggregate stopping-point distributions and agreement rates across random replay orders (REP-4).
- Expose replay via CLI (`evallog replay`) and Python API (REP-5), and provide a small offline example dataset runnable on a laptop (REP-6).
- Build the comparison summary table (decision, pairs used, interval, stopping point), keeping undecided (`keep going`, `inconclusive`) and `no data` rows visible (REP-7).
- Format plain-language one-sentence conclusions with `alpha` and a citable study-rules/method summary (REP-8).
- Aggregate failure-mode counts per policy from recorded trials, handling empty values cleanly (REP-9).
- Plot colorblind-safe evidence curves with direct labels, `0`/`±delta` thresholds, and stopping points (REP-10, shared by replay and report).
- Write a self-contained HTML report readable when magnified (REP-11) and a machine-readable CSV summary table (REP-12).
- Provide a CLI command (`evallog report`) and Python API for report generation and handle missing or tampered study inputs cleanly (REP-13).

**Inputs**

| Input | Kind and shape | Required |
|---|---|---|
| Study | A study folder loaded via Logger (`study.yaml` + `trials.csv` verified by `STU-7`) | Yes (except bundled sample demo) |
| Sequential trajectories | Per-comparison interval history after each pair, stopping point, final decision, and pair/unpaired/duplicate counts (`STA-8`) | Yes (for report) |
| Replay order & seed | `original` order, or `random` with integer `n_orders >= 1` and integer `seed` | For `replay` |
| Output path | Folder or file prefix for report outputs (defaults to `<study>/reports/`) | No |

What each input provides:

- **Study & trials:** `baseline`, `policies`, `tasks`, `metric`, `alpha`, `delta`, `max_trials`, `correction`, plus trial rows (`timestamp`, `policy`, `task`, `pair_id`, `failure_mode`, metric values) in file order.
- **Sequential trajectories (`STA-8`):** for each comparison (`policy` vs. `baseline` on `task`), the sequence of `(pair_index, lower, upper, decision)` after every complete pair, `stopping_point`, `decision`, and counts of complete, unpaired, and duplicate trials.

**Outputs**

| Case | Output | To |
|---|---|---|
| Single-order replay | Per-comparison stopping point, decision, agreement with full-data result, trials saved, and optional evidence plot; exit code 0 | User, Python caller |
| Random-order replay (`N` shuffles) | Stopping-point distribution (min/median/max), undecided count, agreement rate, and trials-saved summary per comparison; exit code 0 | User, Python caller |
| Report generated | Self-contained `.html` report (status table, conclusions, method summary, failure counts, embedded evidence plot) and `.csv` summary in `reports/`; exit code 0 | User, paper/dashboard |
| Undecided or 0-trial study | Valid report/replay output showing `keep going`, `inconclusive`, or `no data` explicitly | User |
| Refused: missing/tampered study, invalid replay args, or `correction: fdr` | Nothing written; plain-language message stating what failed; non-zero exit code | User |

**Interfaces**

| With | Report and dashboard sends | Report and dashboard gets back |
|---|---|---|
| User, through CLI (`click`) and Python API | Summaries, `.html` / `.csv` paths, plain-language errors, and exit code | CLI options (`--study`, `--sample`, `--order`, `--n-orders`, `--seed`, `--plot`, `--json`, `--out`, `--no-plot`) and Python API (`run_replay`, `replay_study`, `run_report`, `generate_report`) |
| LIBERO rollouts and logger (`STU-7`, `STU-8`, `LOG-8`) | Study name or path | Verified `study.yaml` settings, comparison list, and trials in file order (or error if missing/tampered) |
| Statistics engine (`STA-8`) | Ordered complete pairs (for replay) or full study trials + settings (for report) | Per-pair `(pair_index, lower, upper, decision)` sequence, `stopping_point`, `final_decision`, and pair/unpaired/duplicate counts |

**Use-case evidence**

- Issue #12 Replay Records: evaluate when a conclusion would have been reached in original order or across random orders, compare with full-data results, and run offline laptop demos (Avery, Taylor, Dr. Lee, David, Priya).
- Issue #13 Generate a Report: present all comparisons including undecided ones, plain-language conclusions with `alpha`, colorblind-safe/magnifier-friendly charts and tables, failure counts, citable method notes, and CSV export (Morgan, Dr. Elena, Tom, Ivan, Quinn, Alex, Majilong, Leo).
- `design/constitution.md` and `doc/project_description.md`: colorblind-safe plotting palette, Phase 1 static HTML report, and Replay protocol.

**Failure or uncertainty behavior**

- Undecided (`keep going`, `inconclusive`, or `no data`) comparisons: always display explicitly in replay summaries, HTML tables, and CSV exports; record 0 trials saved in replay.
- `0` trials or `0` complete pairs: generate a valid report/replay output showing `"no data"` and skip random-order savings stats for that comparison.
- Empty or missing `failure_mode` values: render `"None recorded"` instead of raising an error.
- Missing, unreadable, or modified `study.yaml` (`STU-7` fingerprint mismatch): refuse before reading/writing outputs and return a non-zero exit code.
- Invalid replay options (`n_orders < 1`, invalid `seed`) or `correction: fdr`: refuse before running and state the allowed values.
- Missing `reports/` directory: create it automatically; if writing fails, leave no partial files and return a non-zero exit code.

**Checks**

At least one check for each responsibility, plus two for the interfaces.

| ID | Given | Expect |
|---|---|---|
| REP-1 | Two batch-timestamped trials sharing one `timestamp` vs. RoboArena trials with distinct timestamps | LIBERO preserves `trials.csv` order; RoboArena sorts chronologically; two shuffles with `n=100, seed=42` match identically |
| REP-2 | A recorded study replayed in original order through `STA-8` | Stopping pair, decision, and undecided comparisons match live `evallog status` (#10) |
| REP-3 | A 50-pair comparison stopping at pair 18 with the same decision as pair 50, plus an undecided comparison | Agreement is `True` and `32` trials saved for the first; undecided and `0` trials saved for the second |
| REP-4 | 100 seeded shuffles of `data/libero_full_trials.csv` | Summary reports min/median/max stopping points, undecided count, and agreement rate in `[0, 1]` |
| REP-5 | Running `evallog replay` (CLI) and `run_replay(...)` / `replay_study(...)` (Python API) with the same study and seed | Both return identical stopping points, decisions, and agreement stats; exit code 0 |
| REP-6 | Replaying the bundled offline example dataset on a machine without network access | Completes in seconds with no extra downloads |
| REP-7 | A study with 1 settled, 1 `keep going`, and 1 `no data` comparison | Summary table contains all 3 rows with exact pair counts, intervals, and stopping points |
| REP-8 | A settled comparison at `alpha=0.05` (`metric=success`, `delta=0.10`, `max_trials=100`, `fwer`) | Plain-language one-sentence conclusion names policies, task, decision, and `5%` error rate, alongside the citable method summary |
| REP-9 | Trials containing `"grasp_fail"`, `"timeout"`, and blank `failure_mode` values, plus a study with all blank `failure_mode` | Non-blank failure counts match per policy; all-blank study renders `"None recorded"` cleanly |
| REP-10 | `STA-8` trajectories for a 0-pair comparison and a 20-comparison study | Plots use colorblind-safe palette plus direct text labels and distinct line styles/markers, draw `0` and `±delta`, and mark stopping points |
| REP-11 | Generating an HTML report for a valid study | Single self-contained `.html` embeds status table, method note, and evidence plot with zero external asset links and remains legible when zoomed |
| REP-12 | Generating a CSV summary for a valid study | `.csv` parses cleanly with `pandas`/`csv`, has one row per comparison, and matches the HTML table |
| REP-13 | A valid study vs. a tampered or missing `study.yaml` | Valid study writes `.html` and `.csv` and exits 0; missing/tampered study writes nothing, states what failed, and exits non-zero |
| Interface: Logger (`STU-7`/`STU-8`/`LOG-8`) | Logger rejects a modified `study.yaml` | `evallog replay` and `evallog report` write nothing and exit non-zero |
| Interface: Statistics engine (`STA-8`) | `STA-8` returns per-pair intervals and `stopping_point=12` | Evidence plot marks pair `12` and CSV/HTML match `STA-8` decision and interval |

**Open questions**

- None for the current version (replaying records under alternate study settings remains deferred to the Future Version of `design/use_cases.md`; the local Streamlit dashboard is implemented as an optional extra `evallog[dashboard]` in `src/evallog/dashboard.py`).
- *Settled during implementation:*
  - `STA-8` contract: `evallog.stats.evaluate_sequence` returns `ComparisonTrajectory(steps: tuple[StepRecord, ...], stopping_point, decision, pairs_used)` from `evallog.model`, while `extract_paired_trials` provides `unpaired_count` and `duplicate_count`.
  - Logger contract (`STU-7`, `STU-8`, `LOG-8`): `evallog.study.load_verified_study` verifies `study.yaml.sha256` and returns `(StudyConfig, list[Trial], Path)`.
  - `REP-3` full-data reference: evaluated sequentially via `STA-8` over all available pairs (`max_trials=max(config.max_trials, len(pairs))`).
  - Multi-comparison evidence plots (`REP-10`): `src/evallog/report/plots.py` renders a 2-column small-multiples grid (`1` column for 1 comparison) embedded inline as SVG in `report.html`.
  - CLI exit codes (`REP-5`, `REP-13`): `1` for missing/tampered studies, unsupported `fdr`, or I/O failures; `2` for invalid CLI options or arguments.

## Interactions: Import Existing Records

How the components work together for Issue #11 Import Existing Records:

1. The user runs `evallog import` with a file and a study.
2. Data import refuses the file if it was already imported. Then it reads the file and checks the required columns. If one is missing, it stops and names the column.
3. Data import replaces policy aliases with standard names.
4. For each row, Data import asks `schema.py` whether the row is valid, then asks `check_against_study` whether it fits the study. Invalid rows go to the rejected file with their reasons.
5. Data import sends all valid rows to TrialStore at once. TrialStore writes them to `trials.csv`, or writes nothing if it fails.
6. Data import prints the counts and sets the exit code. The user can then run `evallog status` to see the decisions from the Statistics engine.

## Interactions: Create a Study and Log a Trial

1. The user runs `evallog init`. The logger fills defaults, checks the settings, gets the comparisons from the Statistics engine (STA-1), and writes the study folder.
2. After each trial, the user runs `evallog add` (or a script calls the API).
3. The logger checks the fingerprint, checks the entry with `schema.py`, and checks it against the study.
4. TrialStore fills in `trial_id`, `study_id` and the timestamp, and appends the row to `trials.csv`.
5. The logger prints the trial ID and any warnings. The user can then run `evallog status`.

## Interactions: Replay Records

1. The user runs `evallog replay` (or calls the Python replay API) with a study and either `original` order or `random` with `n_orders` and `seed`.
2. Report and dashboard asks Logger (`STU-7`, `STU-8`, `LOG-8`) for the verified study settings, comparison list, and recorded trials. If `study.yaml` is missing or tampered, it prints the reason and stops.
3. For each comparison, Replay orders the complete pairs chronologically (`timestamp` with file-order tie-breaking) or generates `N` seeded pair shuffles (`REP-1`), and sends each ordered sequence to the Statistics engine (`STA-8`).
4. Replay compares each sequence's decision and stopping point against the full-data result, computes hypothetical trials saved, and aggregates random-order distributions (`REP-2`–`REP-4`).
5. Replay prints or returns the summary and optionally draws the shared evidence plot (`REP-10`).

## Interactions: Generate a Report

1. The study owner runs `evallog report` (or calls the Python report API) for a study.
2. Report and dashboard loads the verified settings and trials from Logger (`STU-7`, `STU-8`, `LOG-8`) and obtains per-comparison decisions, intervals, and stopping points from the Statistics engine (`STA-8`).
3. Report builds the comparison summary table (keeping `keep going`, `inconclusive`, and `no data` visible), formats plain-language conclusions and the citable method summary, and counts `failure_mode` values per policy (`REP-7`–`REP-9`).
4. Report draws the colorblind-safe evidence plot (`REP-10`), writes the self-contained HTML report and CSV summary into `reports/` (`REP-11`, `REP-12`), and prints the output paths (`REP-13`).

## Interactions: Check Comparison Decisions

How the components work together for Issue #10 Check Comparison Decisions:

1. The user runs `evallog status` (or a script runs `evallog status --json`).
2. The CLI loads the study with `load_verified_study`. If `study.yaml` is missing or changed, it prints why and exits with code 1.
3. For each comparison in `StudyConfig.comparisons`, `extract_paired_trials` pairs the trials in `timestamp` order and counts unpaired and duplicate trials.
4. The Statistics engine gets the first `max_trials` pairs and returns the interval after each pair and the decision (`evaluate_sequence`).
5. `status_from_trajectory` and `format_conclusion` turn each result into a row with a one-line reason.
6. The CLI prints the table with STOP for settled comparisons, or the JSON, and exits with 0, 3 or 4.

## Preliminary plan

All four components build in layers around three fixed contracts (`Trial` in `src/evallog/schema.py`, `StudyConfig` in `src/evallog/study.py`, and `ComparisonTrajectory` / `SequenceEvaluator` in `src/evallog/model.py`):

1. **Foundation (`LIBERO rollouts and logger`, Hao):** Implement `schema.py`, `study.py` (`create_study`, `create_from_file`, `load_verified_study` with `study.yaml.sha256` verification), `store.py` (`CsvTrialStore` append-only writes with `fcntl.flock`), `logger.py` (`log_trial`, `check_against_study`, `pair_warnings`), and LIBERO data-generation scripts (`scripts/`).
2. **Ingestion (`Data import`, Suhang):** Implement `io/aliases.py`, `io/csv_import.py`, `io/roboarena.py`, `io/study_import.py` (duplicate-import tracking via `imports.txt`, `.rejected.csv` output, batch `CsvTrialStore.append_many`), and `io/paper_results.py` (`read_paper_results`, `join_with_trials`).
3. **Sequential Statistics & Replay (`Statistics engine`, Kevin; `Report and dashboard`, Abhishek):**
   - `model.py` defines the types every layer shares: the six decision strings, `PairedTrial`, and the trajectory contracts (`StepRecord`, `ComparisonTrajectory`, `SequenceEvaluator`). It imports only the standard library; `replay.py` re-exports these names.
   - `replay.py` defines shared pairing (`extract_paired_trials`), `original`/`random` replay (`replay_comparison`, `replay_study`), and offline `sample_data/`.
   - `stats/` (`cs.py`, `decision.py`, `engine.py`) implements `betting_cs` (verified against `confseq` fixtures and simulations), `decide_step`, and `evaluate_sequence`, plus `status.py` (`compute_status`, `format_status_table`, `status_to_json`, exit codes `0`/`3`/`4`).
4. **Reporting, Plotting, Dashboard & Unified CLI (`Report and dashboard` + shared `cli.py`):**
   - `report/` (`summary.py`, `plots.py`, `export.py`, `_files.py`) computes `ReportData`, Okabe-Ito small-multiples SVG/PNG plots, and atomic self-contained `report.html` + `summary.csv`.
   - `dashboard.py` provides the optional local Streamlit UI (`evallog[dashboard]`) reusing `load_verified_study`, `log_trial`, `compute_status`, and `render_evidence_plot_png`.
   - `cli.py` exposes `init`, `add`, `import`, `status`, `replay`, `report`, and `dashboard` over a single Click CLI.
5. **Verification & Deferred Scope:** Automated `pytest` suites (including `@pytest.mark.slow` error-rate simulations), `ruff check .`, `ruff format --check .`, and `lint-imports` run in CI on Python 3.12 and 3.13. Future Version items (`correction: fdr` / e-BH, trial corrections, and paper-count confidence intervals) remain cleanly decoupled beyond this release.
