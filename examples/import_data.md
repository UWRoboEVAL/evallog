# Import existing results

This example brings trials that already exist into a study. It uses three data sets:

1. [Our LIBERO trials](#1-our-libero-trials): a CSV file in this repository.
2. [RoboArena trials](#2-roboarena-trials): real-robot evaluations that you download.
3. [Results from papers](#3-results-from-papers): success counts to compare with our own.

Before you start, install evallog as shown in the [README](../README.md#install). Run all commands from the repository folder, since they use the files in `data/`.

## How `evallog import` works

`evallog import` adds many trials at once. It checks each row with the same rules as `evallog add`:

- Valid rows are added to the study.
- Rejected rows are saved next to the file with their reasons, such as `trials.rejected.csv` for `trials.csv`.
- The same file cannot be imported twice.

## 1. Our LIBERO trials

`data/libero_full_trials.csv` has 1,500 LIBERO-10 trials that we ran in simulation with LeRobot. It has the baseline `pi05_base` and two weaker versions of it:

- `pi05_nas50` runs 50 actions before it plans again.
- `pi05_noise015` adds noise to its actions.

Each policy ran 10 tasks, with 50 starting conditions per task.

First, create a study with these policies and tasks:

```console
$ evallog init --name libero --baseline pi05_base \
    --policy pi05_nas50 --policy pi05_noise015 \
    --task libero_10_0 --task libero_10_1 --task libero_10_2 --task libero_10_3 --task libero_10_4 \
    --task libero_10_5 --task libero_10_6 --task libero_10_7 --task libero_10_8 --task libero_10_9
Created study: /home/you/libero
Comparisons: 20 (2 policies x 10 tasks, each against baseline pi05_base)
Settings from defaults: metric=success, alpha=0.05, delta=0.1, max_trials=100, correction=fwer
```

Then import the file:

```console
$ evallog import data/libero_full_trials.csv --study libero
Imported: 1500
Rejected: 0
```

If you import the same file again, nothing is added and the exit code is 1:

```console
$ evallog import data/libero_full_trials.csv --study libero
Error: data/libero_full_trials.csv was already imported into the study libero
Nothing was added.
```

### If your CSV file uses other names

- If a column has another name, such as `result` for `success`, add `--rename result=success`.
- If a policy appears under other names, such as `π0.5-DROID` for `pi05_droid`, add `--aliases data/policy_aliases.csv`. That file has two columns: `alias` and `name`.

## 2. RoboArena trials

[RoboArena](https://huggingface.co/RoboArena) is a public set of real-robot evaluations. In each session, two or more policies run the same instruction in the same scene.

### Download

Download only the session files (3,883 small files), without the videos:

```bash
pip install huggingface_hub
hf download RoboArena/DataDump_07-17-2026 --repo-type dataset --include "evaluation_sessions/*/metadata.yaml" --local-dir roboarena-dump
```

Without a Hugging Face login, the download can stop with `429 Too Many Requests`. Run the same command again a few minutes later and it continues where it stopped. You can also log in first with `hf auth login`.

### Import

Each policy in a session becomes one trial, and the trials of one session form a pair. Each session has its own free-text instruction, so all trials go under one task that you name with `--task`.

Create a study that compares two policies, then import the folder:

```console
$ evallog init --name arena --baseline pi0_fast_droid --policy pi05_droid --task roboarena
Created study: /home/you/arena
Comparisons: 1 (1 policy x 1 task, each against baseline pi0_fast_droid)
Settings from defaults: metric=success, alpha=0.05, delta=0.1, max_trials=100, correction=fwer
$ evallog import roboarena-dump --format roboarena --task roboarena --study arena
Imported: 2049
Rejected: 8734
Rejected rows and their reasons: roboarena-dump.rejected.csv
```

The dump has 21 policies. The rejected trials belong to the other 19 policies, which are not in this study. The `reason` column of `roboarena-dump.rejected.csv` says why, for example `policy 'pi0_droid' is not in this study`.

## 3. Results from papers

`data/paper_results.csv` has success counts typed by hand from papers and docs. Each row is one result: a policy, a task, and its successes out of its trials. The `source` column says where the numbers came from.

This code puts them next to our own counts for the same policy:

```python
from evallog.io.aliases import read_aliases
from evallog.io.csv_import import import_csv
from evallog.io.paper_results import join_with_trials, read_paper_results

aliases = read_aliases("data/policy_aliases.csv")
paper = read_paper_results("data/paper_results.csv", aliases=aliases)
ours = import_csv("data/libero_full_trials.csv")
table = join_with_trials(paper.valid, ours.valid)

columns = ["paper", "policy", "successes", "trials", "our_successes", "our_trials"]
print(table.loc[table["our_trials"] > 0, columns].to_string(index=False))
```

```text
                                                    paper     policy  successes  trials  our_successes  our_trials
                                     LeRobot docs: LIBERO  pi05_base         96     100            480         500
Success Rates Are Not Model Properties (arXiv 2611.38676)  pi05_base        471     500            480         500
Success Rates Are Not Model Properties (arXiv 2611.38676) pi05_nas50        410     500            429         500
```

The papers report one total for LIBERO-10, while our file has one row per trial. So `join_with_trials` adds up all of our trials of a policy, over all 10 tasks. The last line of the code keeps only the policies that we ran.
