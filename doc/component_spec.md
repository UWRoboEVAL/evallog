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
- Skip policies that are not in the study, and count them (IMP-5).
- Add all valid rows at once, in file order (IMP-6), and save invalid rows with their reasons (IMP-7).
- Refuse a file that was already imported (IMP-8).
- Print the counts and set the exit code (IMP-9).
- Read and check a file of paper results (IMP-10, IMP-11), and join it with our trials by policy name (IMP-12).

**Inputs**

| Input | Kind and shape | Required |
|---|---|---|
| File | Path to a trial CSV file, a RoboArena dump folder, or a paper results CSV file | Yes |
| Format | `csv`, `roboarena` or `paper` | Yes |
| Study | A study folder made by `evallog init` | Yes |
| Task name | Text, such as `roboarena`. All RoboArena trials go under this task | For `roboarena` |
| Alias file | CSV with the columns `alias` and `name`. One alias has only one name | No |
| Column renames | Pairs such as `result=success` | No, `csv` only |

What each file holds:

- **Trial CSV:** one row per trial. It needs `source`, `policy`, `task` and the study's metric column (`success` or `progress`). TrialStore fills in `trial_id`, `study_id` and a missing `timestamp`.
- **RoboArena:** one `metadata.yaml` per session, with `binary_success` (0 or 1) and `partial_success` (0 to 1) for each policy. Evaluator email addresses are not copied.
- **Paper results CSV:** one row per reported result, with `paper`, `policy`, `task`, `successes`, `trials` and `source`. `successes` and `trials` are whole numbers, `trials` is more than 0, and `successes` is at most `trials`. Other columns, such as `note`, are kept.

**Outputs**

| Case | Output | To |
|---|---|---|
| All rows valid | Rows added to `trials.csv` in file order; counts printed; exit code 0 | TrialStore, user |
| Some rows invalid | Valid rows added; invalid rows and their reasons saved to `FILE.rejected.csv`; counts printed; exit code 0 | TrialStore, user |
| Empty file, or header only | Nothing added; a message says the file is empty | User |
| Refused: unreadable file, missing column, file already imported, or `study.yaml` changed | Nothing added; a message says why; a non-zero exit code | User |
| Paper results | Valid paper rows joined with our trials by policy name | Statistics engine |

**Interfaces**

| With | Data import sends | Data import gets back |
|---|---|---|
| User, through the CLI | Counts, messages and the exit code | The command, its options and the file |
| `schema.py` (LIBERO rollouts and logger) | One row | Nothing if the row is valid, or the reason it is invalid |
| TrialStore (LIBERO rollouts and logger) | All valid rows at once | Success, or failure with nothing written |
| Statistics engine | Paper results joined with our trials | Nothing |

**Use-case evidence**

- Issue #11 Import Existing Records: load CSV and RoboArena files as they are, map policy aliases, list invalid rows, keep the file order, and run in a pipeline.
- Issue #9 Log a Trial: logging uses the same row checks as import.
- User stories of Riley and Priya: they check results that papers report. The course also asks for a join of two data sources with different granularity: a paper gives one total per policy, and our trials give one row per trial.

**Failure or uncertainty behavior**

- File missing, unreadable or empty: add nothing and say why.
- Required column missing: add nothing and name the column.
- Invalid row: reject only that row, with its reason.
- Policy not in the study: skip and count it for RoboArena; reject the row for CSV.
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
| IMP-5 | A RoboArena session with a policy not in the study | That trial is skipped and counted |
| IMP-6 | `data/libero_full_trials.csv` | Trials keep the file order |
| IMP-7 | A CSV with 9 valid rows and 1 invalid row | The rejected file holds the invalid row and its reason |
| IMP-8 | The same file imported twice | The second import adds nothing and exits with a non-zero code |
| IMP-9 | A CSV with 9 valid rows and 1 invalid row | Counts: 9 imported, 1 rejected; exit code 0 |
| IMP-10 | A paper results file with 3 rows | 3 paper results |
| IMP-11 | A paper row with 30 successes out of 25 trials | Rejected, with a reason |
| IMP-12 | A paper row and LIBERO trials, both for `pi05_base` | One joined row with both results |
| Interface: `schema.py` | `schema.py` rejects a row | Its reason appears in the rejected file |
| Interface: TrialStore | TrialStore reports a failed write | `trials.csv` unchanged; non-zero exit code |

**Open questions**

- Which exit code does a refused import use? Issue #10 Check Comparison Decisions uses 1 for a program error and 2 for a usage error.
- `schema.py` and TrialStore are not written yet. The interfaces above are what Data import expects from them.
- Who computes the intervals for paper results: the Statistics engine or Data import?

## LIBERO rollouts and logger

**Purpose:** Create a study with fixed settings, record trials, and give the other components one safe way to read a study. It also provides the LIBERO trial data for testing and demos.

**Responsibilities**

- Fill missing settings with defaults (STU-1), check them (STU-2), and write the study folder (STU-3).
- Copy settings from an existing `study.yaml` (STU-4), and refuse to overwrite a study (STU-5).
- Print a summary of the new study (STU-6).
- Save a fingerprint of `study.yaml` and check it on every read (STU-7). Load a study for other components (STU-8).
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
| Study created | A folder with `study.yaml`, its fingerprint, an empty `trials.csv` and `reports/`; a summary; exit code 0 | User |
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
- Study folder already exists, or `study.yaml` changed: refuse.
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
| STU-7 | One character changed in `study.yaml` | The next read fails |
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

- Data import requires only the metric column, but `schema.py` requires `success`. Data import should require it too.
- Which exit codes do refused commands use? Issue #10 uses 1 and 2 for program and usage errors.

## Statistics engine

*To be written by Kevin.*

## Report and dashboard

*To be written by Abhishek.*

## Interactions: Import Existing Records

How the components work together for Issue #11 Import Existing Records:

1. The user runs `evallog import` with a file and a study.
2. Data import reads the file and checks the required columns. If one is missing, it stops and names the column.
3. Data import replaces policy aliases with standard names.
4. For each row, Data import asks `schema.py` whether the row is valid. Invalid rows go to the rejected file with their reasons.
5. Data import sends all valid rows to TrialStore at once. TrialStore writes them to `trials.csv`, or writes nothing if it fails.
6. Data import prints the counts and sets the exit code. The user can then run `evallog status` to see the decisions from the Statistics engine.

## Interactions: Create a Study and Log a Trial

1. The user runs `evallog init`. The logger fills defaults, checks the settings, gets the comparisons from the Statistics engine (STA-1), and writes the study folder.
2. After each trial, the user runs `evallog add` (or a script calls the API).
3. The logger checks the fingerprint, checks the entry with `schema.py`, and checks it against the study.
4. TrialStore fills in `trial_id`, `study_id` and the timestamp, and appends the row to `trials.csv`.
5. The logger prints the trial ID and any warnings. The user can then run `evallog status`.

## Preliminary plan

*To be written together once every component section is in.*
