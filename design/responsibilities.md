# System Responsibilities

Add the responsibilities from your use cases here. Then we group them into components together.

Start your IDs with a short prefix, such as IMP for import.

| ID | Responsibility | Use case | Owner |
|---|---|---|---|
| IMP-1 | Read a CSV file, with optional column renames | #11 | Suhang |
| IMP-2 | Read RoboArena sessions as trials, one per policy, paired by session | #11 | Suhang |
| IMP-3 | Replace policy aliases with standard names | #11, Paper counts | Suhang |
| IMP-4 | Check each row against the trial rules | #9, #11 | Hao (`schema.py`) |
| IMP-5 | Reject rows whose policy or task is not in the study, with the reason | #11 | Suhang |
| IMP-6 | Add all valid rows at once, in file order | #11 | Suhang |
| IMP-7 | Save invalid rows and their reasons to a separate file | #11 | Suhang |
| IMP-8 | Refuse a file that was already imported | #11 | Suhang |
| IMP-9 | Print how many rows were imported and rejected, and an exit code | #11 | Suhang |
| IMP-10 | Read a file of paper results | Paper counts | Suhang |
| IMP-11 | Check paper counts: trials above 0, successes between 0 and trials | Paper counts | Suhang |
| IMP-12 | Join paper results with our trials by policy name | Paper counts | Suhang |
| STA-1 | List the comparisons from the study settings (each policy against the baseline, on each task); their number is K | #10 | Hao (`study.py`), Kevin |
| STA-2 | Pair trials by task and `pair_id`, in the order the pairs became complete; trials sorted by `timestamp`, ties in row order | #10 | Abhishek (`replay.py`), Kevin |
| STA-3 | Use the first of duplicate trials; count unpaired and duplicate trials for each comparison | #10 | Abhishek (`replay.py`), Kevin |
| STA-4 | Compute the paired difference (policy − baseline) on the study metric and map it to [0, 1] | #10 | Kevin |
| STA-5 | Compute a betting confidence sequence for one comparison at alpha / K (Bonferroni) | #10 | Kevin |
| STA-6 | Apply the decision rules in order and keep the first decision | #10 | Kevin |
| STA-7 | Report "no data" and "inconclusive" | #10 | Kevin |
| STA-8 | Record the interval after each pair and the pair where the decision was reached | #10, #12, #13 | Kevin |
| STA-9 | Check coverage and type I error on simulated trials; compare with confseq fixtures | #10 | Kevin |
| CLI-1 | Print the status table with STOP and a one-line reason | #10 | Kevin |
| CLI-2 | Write a JSON result and set the exit code (0 / 3 / 4) | #10 | Kevin |
| REP-1 | Order recorded pairs chronologically or generate N seeded random pair shuffles | #12 | Abhishek |
| REP-2 | Replay each ordered sequence through `STA-8` to capture the stopping point, decision, and undecided comparisons | #12 | Abhishek |
| REP-3 | Compare each replay decision against the full-data result and compute trials saved | #12 | Abhishek |
| REP-4 | Aggregate stopping-point distributions and agreement rates across random replay orders | #12 | Abhishek |
| REP-5 | Expose replay via CLI and Python API | #12 | Abhishek |
| REP-6 | Provide a small offline example dataset runnable on a laptop | #12 | Abhishek |
| REP-7 | Build the comparison summary table (decision, pairs used, interval, stopping point), keeping undecided and no-data rows visible | #13 | Abhishek |
| REP-8 | Format plain-language one-sentence conclusions (with `alpha`) and a citable study-rules/method summary | #13 | Abhishek |
| REP-9 | Aggregate failure-mode counts per policy from recorded trials, handling empty values cleanly | #13 | Abhishek |
| REP-10 | Plot colorblind-safe evidence curves with direct labels, `0`/`±delta` thresholds, and stopping points | #12, #13 | Abhishek |
| REP-11 | Write a self-contained HTML report readable when magnified | #13 | Abhishek |
| REP-12 | Write a machine-readable CSV summary table for dashboards and papers | #13 | Abhishek |
| REP-13 | Provide a CLI command and Python API for report generation and handle missing or tampered study inputs cleanly | #13 | Abhishek |
| STU-1 | Fill missing settings with defaults (alpha 0.05, delta 0.10, max_trials 100, correction fwer) | #8 | Hao |
| STU-2 | Check every setting and report each problem with its allowed values | #8 | Hao |
| STU-3 | Write the study folder: `study.yaml` with a one-line explanation above each setting, and an empty `trials.csv` | #8 | Hao |
| STU-4 | Create a study from an existing `study.yaml` and a new name | #8 | Hao |
| STU-5 | Refuse to create a study over an existing folder, and leave its files unchanged | #8 | Hao |
| STU-6 | Print the folder path, the number of comparisons (from `STA-1`), and which settings came from defaults | #8 | Hao |
| STU-7 | Save a fingerprint of `study.yaml`, and check it whenever a study is read | #8–#13 | Hao |
| STU-8 | Load a study's settings and paths for the other components (Python API) | #8–#13 | Hao |
| LOG-1 | Check a trial against the study: the policy is the baseline or a listed policy, the task is listed, the metric's column is present | #9, #11 | Hao |
| LOG-2 | Fill `trial_id`, `study_id` and a UTC timestamp when they are missing | #9, #11 | Hao |
| LOG-3 | Append one trial or many trials at once to `trials.csv` through TrialStore, never changing earlier rows | #9, #11 | Hao |
| LOG-4 | Keep every saved row after a crash or power loss (write whole rows only) | #9 | Hao |
| LOG-5 | Warn when a trial has no `pair_id`, or when its policy already has a trial with the same task and `pair_id` (see `STA-3`) | #9 | Hao |
| LOG-6 | Warn when the two trials of a pair have different `condition_id` | #9 | Hao |
| LOG-7 | Log the same way from the Python API and the CLI (`evallog add`); print a confirmation, or one message per problem | #9 | Hao |
| LOG-8 | Read all trials of a study for the other components (TrialStore) | #9–#13 | Hao |
| LIB-1 | Convert LeRobot evaluation output into trial rows (`scripts/pilot_to_csv.py`, done) | Data | Hao |
| LIB-2 | Run π0.5 with Gaussian action noise as a policy variant (`scripts/eval_with_noise.py`, done) | Data | Hao |
| LIB-3 | Provide 1,500 LIBERO-10 trials: baseline, n_action_steps=50, and noise σ=0.15 (`data/libero_full_trials.csv`, done) | Data | Hao |
