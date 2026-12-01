# System Responsibilities

Add the responsibilities from your use cases here. Then we group them into components together.

Start your IDs with a short prefix, such as IMP for import.

| ID | Responsibility | Use case | Owner |
|---|---|---|---|
| IMP-1 | Read a CSV file, with optional column renames | #11 | Suhang |
| IMP-2 | Read RoboArena sessions as trials, one per policy, paired by session | #11 | Suhang |
| IMP-3 | Replace policy aliases with standard names | #11, Paper counts | Suhang |
| IMP-4 | Check each row against the trial rules | #9, #11 | Hao (`schema.py`) |
| IMP-5 | Skip policies that are not in the study, and count them | #11 | Suhang |
| IMP-6 | Add all valid rows at once, in file order | #11 | Suhang |
| IMP-7 | Save invalid rows and their reasons to a separate file | #11 | Suhang |
| IMP-8 | Refuse a file that was already imported | #11 | Suhang |
| IMP-9 | Print the counts (imported, rejected, skipped, warned) and an exit code | #11 | Suhang |
| IMP-10 | Read a file of paper results | Paper counts | Suhang |
| IMP-11 | Check paper counts: trials above 0, successes between 0 and trials | Paper counts | Suhang |
| IMP-12 | Join paper results with our trials by policy name | Paper counts | Suhang |
| STA-1 | List the comparisons from the study settings (each policy against the baseline, on each task) | #10 | Kevin |
| STA-2 | Pair trials by task and `pair_id`, in the order the pairs became complete | #10 | Kevin |
| STA-3 | Use the first of duplicate trials; count unpaired and duplicate trials | #10 | Kevin |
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
