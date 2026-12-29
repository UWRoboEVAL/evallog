# EVALLOG

## Abstract

Course project for CSE 583 (Software Engineering for Data Science), University of Washington, Autumn 2026.

## What evallog solves

evallog tells you, after every trial, whether you can stop evaluating, for each policy and each task, while keeping the chance of a false conclusion below a level you choose (e.g. 5%).

- Stop early when the result is clear, and spend the saved trials on tasks that are still undecided.
- Compare several new policies against one baseline across many tasks.
- Get a report you can put in a paper: confidence intervals, decisions, and failure modes.

## Who it is for

evallog is for people who compare robot policies and want to run fewer trials:

- **Robot learning researchers** who run trials on a real robot or in simulation and want to stop once the answer is clear.
- **ML engineers** who test many policy versions and want to run evallog in their scripts or CI.
- **Paper reviewers** who want to check a paper's results against public data such as RoboArena.

You need basic Python or command-line skills. You don't need to know the statistics behind it.

## Our approach

```mermaid
flowchart LR
    Init["evallog init<br/>(fixed study.yaml + .sha256)"]
    Live["Live trials<br/>evallog add / log_trial"]
    Bulk["Existing records<br/>evallog import (CSV / RoboArena)"]
    Store["trials.csv<br/>(append-only CsvTrialStore)"]
    Stats["Statistics engine<br/>betting_cs + Bonferroni (alpha / K)"]
    Status["evallog status<br/>STOP / keep going + exit code 0/3/4"]
    Replay["evallog replay<br/>original or random orders + plot"]
    Report["evallog report<br/>report.html + summary.csv + SVG"]
    Dash["evallog dashboard<br/>local Streamlit UI (optional)"]

    Init --> Live
    Init --> Bulk
    Live --> Store
    Bulk --> Store
    Store --> Stats
    Stats --> Status
    Stats --> Replay
    Stats --> Report
    Store --> Dash
    Stats --> Dash
```

1. **Lock study rules upfront:** `evallog init` writes `study.yaml` and verifies its SHA-256 fingerprint (`study.yaml.sha256`) on every read.
2. **Pair and evaluate anytime:** `evallog.stats` computes anytime-valid betting confidence sequences (Waudby-Smith & Ramdas, 2024) on paired differences with study-wide Bonferroni control (`alpha / K`).
3. **Check live, replay, or publish:** `status`, `replay`, and `report` all call the same statistics engine, keeping undecided and no-data comparisons visible across terminal tables, JSON, colorblind-safe Okabe-Ito plots, CSV, and self-contained HTML reports.

## Install

```bash
conda env create -f environment.yaml
conda activate evallog
pip install --no-deps -e .
```

Run the tests with `pytest`, the lint checks with `ruff check .`, the format check with `ruff format --check .` (`ruff format .` fixes the formatting), and the import rules with `lint-imports` (which modules may import which, see `[tool.importlinter]` in `pyproject.toml`). CI runs these checks on Python 3.12 and 3.13, and also fails when test coverage is under 90%.

Optionally, run `pre-commit install` once to run the ruff checks and some basic file checks on every commit (it does not run the tests). If you created the environment before these tools were added, update it with `conda env update -f environment.yaml`.

## Quick start

Create a study that compares a new policy, `pi05_nas50`, with the baseline `pi05_base` on one LIBERO task. Settings you leave out take their defaults:

```console
$ evallog init --name libero-demo --baseline pi05_base --policy pi05_nas50 --task libero_10_0
Created study: /home/you/libero-demo
Comparisons: 1 (1 policy x 1 task, each against baseline pi05_base)
Settings from defaults: metric=success, alpha=0.05, delta=0.1, max_trials=100, correction=fwer
```

This makes the folder `libero-demo/` with `study.yaml` (the settings, fixed from now on), `study.yaml.sha256`, an empty `trials.csv` and `reports/`.

After each trial, add its result. Give both trials of a pair the same `--pair-id`:

```console
$ evallog add libero-demo --policy pi05_base --task libero_10_0 --success 1 --pair-id p1 --condition-id init_00 --source sim
Added trial libero-demo-eab485fc
$ evallog add libero-demo --policy pi05_nas50 --task libero_10_0 --success 0 --pair-id p1 --condition-id init_00 --source sim --failure-mode grasp_fail
Added trial libero-demo-7eaa288b
```

A trial without a pair is saved with a warning. An invalid trial is not saved; every problem is listed and the exit code is 2:

```console
$ evallog add libero-demo --policy pi05_nas50 --task libero_10_0 --success 1 --source sim
Added trial libero-demo-7d102401
Warning: pair_id is missing, so this trial cannot be paired and will not be used in any comparison. Give both trials of a pair the same pair_id.
$ evallog add libero-demo --policy pi0 --task libero_10_0 --success yes --source sim
Error: the trial was not added:
  - success must be 0 or 1, not 'yes'.
  - policy 'pi0' is not in this study. Use the baseline pi05_base or one of the policies: pi05_nas50.
```

Check whether any comparison can stop yet (exit code `4` because the comparison is still open, `0` when all are settled without a baseline win, `3` when the baseline wins):

```console
$ evallog status --study libero-demo
Study: libero-demo | baseline: pi05_base | metric: success
Error rate: 0.05 for the study, 0.05 per comparison (1 comparisons, Bonferroni)

      pi05_nas50 | libero_10_0 | keep going | 1 pairs | [-1.000, +1.000]
      On libero_10_0, pi05_nas50 vs. pi05_base on success is still undecided after 1 pairs at a 5% study error rate; keep collecting trials.

Warnings:
  pi05_nas50 | libero_10_0: 1 unpaired trial in this comparison (no partner with the same pair_id), not used here
```

Generate a self-contained HTML report and CSV summary inside `libero-demo/reports/`:

```console
$ evallog report --study libero-demo
HTML report: libero-demo/reports/report.html
CSV summary: libero-demo/reports/summary.csv
```

Or try an offline replay and report immediately on the bundled LIBERO sample without creating a study first:

```console
$ evallog replay --sample
Study: libero-sample | baseline: pi05_base | order: original
  pi05_nas50 | libero_10_0: baseline is better (stop=41, pairs=41/50, saved=9, agrees=yes)
  pi05_nas50 | libero_10_3: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
  pi05_nas50 | libero_10_4: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
  pi05_noise015 | libero_10_0: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
  pi05_noise015 | libero_10_3: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
  pi05_noise015 | libero_10_4: baseline is better (stop=37, pairs=37/50, saved=13, agrees=yes)
$ evallog report --sample --out sample-reports
HTML report: sample-reports/report.html
CSV summary: sample-reports/summary.csv
```

See [examples/replay_and_report.md](examples/replay_and_report.md) for random-order replay, evidence plots, JSON CI integration, and the Python API.

## Dashboard

The dashboard shows a study in the browser. It needs Streamlit, which is an optional extra. From the repository folder:

```bash
pip install -e '.[dashboard]'
python scripts/make_demo_study.py
evallog dashboard --study demo
```

`make_demo_study.py` creates the study `demo` with the first 24 LIBERO pairs of one comparison, which is still "keep going". On the **Log trial** page, click **✓ Success**, **✗ Failure**, **✓ Success**, **✗ Failure**. The fields fill themselves, and after the fourth click the status says STOP. Stop the dashboard with Ctrl+C.

- **Log trial:** click Success or Failure. The policy, pair ID and condition ID are filled in with the next trial of the pair, or with a new pair, and you can change them. The page shows the new trial ID and any warnings, or every error, and then the status of the task.
- **Status:** every comparison with its decision, pairs and interval, and the evidence plot of the one you choose.
- **Trials:** all trials, newest first, with filters and a CSV download.

The dashboard uses the same checks and the same statistics engine as `evallog add` and `evallog status`. It has no login, so `evallog dashboard` only accepts connections from your own computer.

## Data

We use three data sets. [examples/import_data.md](examples/import_data.md) shows how to get each one and import it into a study.

- **LIBERO** (`data/libero_full_trials.csv`): 1,500 trials that we ran in simulation with LeRobot.
- **RoboArena**: real-robot evaluations, downloaded from [Hugging Face](https://huggingface.co/RoboArena).
- **Paper results** (`data/paper_results.csv`): success counts typed by hand from papers, to compare with our own.

## Team

| Name | GitHub | Contributions |
| --- | --- | --- |
| Hao Lee | [@Haollll](https://github.com/Haollll) | **LIBERO rollouts and logger.** Wrote the LIBERO run scripts, including the one that adds noise, and ran the 1,500 trials. Built the trial format, study setup and trial logging (`evallog init`, `evallog add`). |
| Abhishek Joshi | [@15abhishek](https://github.com/15abhishek) | **Report and dashboard.** Built replay, the plots, and the HTML and CSV reports (`evallog replay`, `evallog report`). Set up the `evallog` command-line tool. Added the LIBERO sample data that comes with the package. |
| Suhang Xu | [@HangSensei](https://github.com/HangSensei) | **Data import.** Built `evallog import` for CSV files and RoboArena data, and added the paper results. Set up packaging and CI. |
| Chi-Lung (Kevin) Ma | [@Kevinma0215](https://github.com/Kevinma0215) | **Statistics engine.** Built the statistics that decide when a comparison can stop (`evallog status`), and checked the error rate in simulation. |

Everyone also wrote user stories, their part of the component spec, and tests for their own code.

## How we used generative AI

We used AI assistants to:

- **Improve design documents:** clean up the formatting and wording of our user stories and use cases.
- **Brainstorm:** explore different ways to implement features and check whether they were feasible.
- **Edit code and documentation:** revise parts of the code, improve formatting, and make documentation clearer and more concise.
- **Review code:** point out possible problems and suggest improvements.
- **Debug:** find the causes of bugs and work through technical problems.

Our team was responsible for the system design, implementation decisions, and testing. A team member reviewed all AI-generated content before it was merged.

## License

[MIT](LICENSE)
