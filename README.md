# EVALLOG

## Abstract

Course project for CSE 583 (Software Engineering for Data Science), University of Washington, Autumn 2026.


## What roboeval solves

evallog tells you, after every trial, whether you can stop evaluating, for each policy and each task, while keeping the chance of a false conclusion below a level you choose (e.g. 5%).

- Stop early when the result is clear, and spend the saved trials on tasks that are still undecided.
- Compare several new policies against one baseline across many tasks.
- Get a report you can put in a paper: confidence intervals, decisions, and failure modes.

## Our approach

-flowchart


## Install

```bash
conda env create -f environment.yaml
conda activate evallog
pip install --no-deps -e .
```

Run the tests with `pytest`.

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

## Data

We use three data sets. [examples/import_data.md](examples/import_data.md) shows how to get each one and import it into a study.

- **LIBERO** (`data/libero_full_trials.csv`): 1,500 trials that we ran in simulation with LeRobot.
- **RoboArena**: real-robot evaluations, downloaded from [Hugging Face](https://huggingface.co/RoboArena).
- **Paper results** (`data/paper_results.csv`): success counts typed by hand from papers, to compare with our own.

## Team

| Name | GitHub |
| --- | --- |
| Hao Lee | [@Haollll](https://github.com/Haollll) |
| Abhishek Joshi | [@15abhishek](https://github.com/15abhishek) |
| Suhang Xu | [@HangSensei](https://github.com/HangSensei) |
| Chi-Lung (Kevin) Ma | [@Kevinma0215](https://github.com/Kevinma0215) |

## License

[MIT](LICENSE)
