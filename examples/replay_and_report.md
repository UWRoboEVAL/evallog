# Check status, replay trials, and generate reports

This example shows how to check stopping decisions, replay recorded trials in original or random orders, plot evidence trajectories, and export HTML and CSV reports.

1. [Offline sample demo](#1-offline-sample-demo) (no study setup or downloads needed).
2. [Full 1,500-trial LIBERO-10 study](#2-full-1500-trial-libero-10-study) (continuing from [examples/import_data.md](import_data.md)).
3. [Python API](#3-python-api).

Before you start, install evallog as shown in the [README](../README.md#install).

## 1. Offline sample demo

`evallog` bundles a 450-trial LIBERO-10 subset (`pi05_base`, `pi05_nas50`, `pi05_noise015` across 3 tasks). You can run `replay` and `report` with `--sample` anywhere, even offline:

```console
$ evallog replay --sample
Study: libero-sample | baseline: pi05_base | order: original
  pi05_nas50 | libero_10_0: baseline is better (stop=41, pairs=41/50, saved=9, agrees=yes)
  pi05_nas50 | libero_10_3: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
  pi05_nas50 | libero_10_4: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
  pi05_noise015 | libero_10_0: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
  pi05_noise015 | libero_10_3: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
  pi05_noise015 | libero_10_4: baseline is better (stop=37, pairs=37/50, saved=13, agrees=yes)
```

Replay the same complete pairs across 100 seeded random arrival orders to measure stopping-point variability and agreement with the full-data result:

```console
$ evallog replay --sample --order random --n-orders 100 --seed 42
Study: libero-sample | baseline: pi05_base | order: random (n=100, seed=42)
  pi05_nas50 | libero_10_0: settled=100/100, undecided=0, stop(min/med/max)=33/45/49, med_saved=5, agree=100.0%
  pi05_nas50 | libero_10_3: settled=0/100, undecided=100, stop(min/med/max)=none, med_saved=0, agree=100.0%
  pi05_nas50 | libero_10_4: settled=0/100, undecided=100, stop(min/med/max)=none, med_saved=0, agree=100.0%
  pi05_noise015 | libero_10_0: settled=0/100, undecided=100, stop(min/med/max)=none, med_saved=0, agree=100.0%
  pi05_noise015 | libero_10_3: settled=0/100, undecided=100, stop(min/med/max)=none, med_saved=0, agree=100.0%
  pi05_noise015 | libero_10_4: settled=100/100, undecided=0, stop(min/med/max)=23/34/41, med_saved=16, agree=100.0%
```

Save a standalone colorblind-safe evidence plot (`.svg` or `.png`, original order) or generate a full HTML report and CSV summary:

```console
$ evallog replay --sample --plot sample_evidence.svg
Study: libero-sample | baseline: pi05_base | order: original
  pi05_nas50 | libero_10_0: baseline is better (stop=41, pairs=41/50, saved=9, agrees=yes)
  pi05_nas50 | libero_10_3: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
  pi05_nas50 | libero_10_4: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
  pi05_noise015 | libero_10_0: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
  pi05_noise015 | libero_10_3: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
  pi05_noise015 | libero_10_4: baseline is better (stop=37, pairs=37/50, saved=13, agrees=yes)
Evidence plot written to sample_evidence.svg
$ evallog report --sample --out sample_reports
HTML report: sample_reports/report.html
CSV summary: sample_reports/summary.csv
```

## 2. Full 1,500-trial LIBERO-10 study

Assuming you created `libero/` and imported `data/libero_full_trials.csv` as shown in [examples/import_data.md](import_data.md), `evallog status` checks all 20 comparisons with Bonferroni control (`0.05 / 20 = 0.0025` per comparison):

```console
$ evallog status --study libero
Study: libero | baseline: pi05_base | metric: success
Error rate: 0.05 for the study, 0.0025 per comparison (20 comparisons, Bonferroni)

      pi05_nas50    | libero_10_0 | keep going         | 50 pairs | [-0.584, +0.022]
      On libero_10_0, pi05_nas50 vs. pi05_base on success is still undecided after 50 pairs at a 5% study error rate; keep collecting trials.
      ...
STOP  pi05_noise015 | libero_10_4 | baseline is better | 42 pairs | [-0.648, -0.008]
      On libero_10_4, pi05_base outperforms pi05_noise015 on success, tested at a 5% study error rate (42 pairs; interval [-0.648, -0.008]).
      ...
STOP  pi05_noise015 | libero_10_8 | baseline is better | 38 pairs | [-0.788, -0.006]
      On libero_10_8, pi05_base outperforms pi05_noise015 on success, tested at a 5% study error rate (38 pairs; interval [-0.788, -0.006]).
      pi05_noise015 | libero_10_9 | keep going         | 50 pairs | [-0.430, +0.092]
      On libero_10_9, pi05_noise015 vs. pi05_base on success is still undecided after 50 pairs at a 5% study error rate; keep collecting trials.
```

In scripts and CI, `evallog status` returns exit code `0` when every comparison is settled without a baseline win, `3` when at least one comparison says `baseline is better` (as above), and `4` when comparisons remain open without a baseline win. Pass `--json` for machine-readable output:

```console
$ evallog status --study libero --json
{
  "study_id": "libero",
  "alpha": 0.05,
  "num_comparisons": 20,
  "per_comparison_alpha": 0.0025,
  "exit_code": 3,
  "comparisons": [
    ...
    {
      "policy": "pi05_noise015",
      "task": "libero_10_8",
      "decision": "baseline is better",
      "settled": true,
      "pairs_used": 38,
      "stopping_point": 38,
      "lower": -0.788,
      "upper": -0.006000000000000005,
      "unpaired_count": 0,
      "duplicate_count": 0,
      "interval_reset_pair": null,
      "reason": "On libero_10_8, pi05_base outperforms pi05_noise015 on success, tested at a 5% study error rate (38 pairs; interval [-0.788, -0.006])."
    },
    ...
  ]
}
```

Replay the 20 comparisons in original order (saving `8` and `12` pairs on the two settled tasks) and across 100 random pair shuffles (`seed=0`):

```console
$ evallog replay --study libero --order original --plot libero_evidence.svg
Study: libero | baseline: pi05_base | order: original
  ...
  pi05_noise015 | libero_10_4: baseline is better (stop=42, pairs=42/50, saved=8, agrees=yes)
  ...
  pi05_noise015 | libero_10_8: baseline is better (stop=38, pairs=38/50, saved=12, agrees=yes)
  pi05_noise015 | libero_10_9: keep going (stop=undecided, pairs=50/50, saved=0, agrees=yes)
Evidence plot written to libero_evidence.svg
$ evallog replay --study libero --order random --n-orders 100 --seed 0
Study: libero | baseline: pi05_base | order: random (n=100, seed=0)
  ...
  pi05_noise015 | libero_10_4: settled=100/100, undecided=0, stop(min/med/max)=30/41/47, med_saved=9, agree=100.0%
  ...
  pi05_noise015 | libero_10_8: settled=35/100, undecided=65, stop(min/med/max)=23/43/49, med_saved=0, agree=35.0%
  pi05_noise015 | libero_10_9: settled=0/100, undecided=100, stop(min/med/max)=none, med_saved=0, agree=100.0%
```

Finally, write the self-contained HTML report (with an embedded 20-panel Okabe-Ito evidence grid and failure-mode counts) and matching CSV summary into `libero/reports/`:

```console
$ evallog report --study libero
HTML report: libero/reports/report.html
CSV summary: libero/reports/summary.csv
```

Pass `--no-plot` to omit the inline SVG plot from `report.html` or `--out PATH` to choose another output folder.

## 3. Python API

The Python functions share the same fingerprint checks, pairing rules, and `evaluate_sequence` calls as the CLI:

```python
from pathlib import Path
import tempfile

from evallog.cli import run_replay, run_report
from evallog.replay import load_sample_study, replay_study
from evallog.stats import evaluate_sequence
from evallog.status import compute_status, exit_code

# 1. Compute live comparison status on the bundled offline sample
config, trials = load_sample_study()
statuses = compute_status(config, trials)
print("status exit code:", exit_code(statuses))
for status in statuses:
    print(
        f"  {status.policy} | {status.task}: "
        f"{status.decision} (stop={status.stopping_point}, pairs={status.pairs_used})"
    )

# 2. Replay 100 seeded random orders
summary = replay_study(
    config,
    trials,
    evaluate=evaluate_sequence,
    order="random",
    n_orders=100,
    seed=42,
)
for item in summary.comparisons:
    if item.n_settled > 0:
        print(
            f"  random {item.policy} | {item.task}: settled={item.n_settled}/{item.n_orders}, "
            f"stop={item.min_stopping_point}/{item.median_stopping_point:g}/{item.max_stopping_point}, "
            f"agree={item.agreement_rate:.1%}"
        )

# 3. Run high-level CLI equivalents (use study="path/to/study" for a real study folder)
orig = run_replay(sample=True, order="original")
with tempfile.TemporaryDirectory() as out_dir:
    files = run_report(sample=True, output_dir=Path(out_dir) / "reports")
    print(
        "report rows:",
        len(files.data.rows),
        "orig comparisons:",
        len(orig.comparisons),
    )
```

```text
status exit code: 3
  pi05_nas50 | libero_10_0: baseline is better (stop=41, pairs=41)
  pi05_nas50 | libero_10_3: keep going (stop=None, pairs=50)
  pi05_nas50 | libero_10_4: keep going (stop=None, pairs=50)
  pi05_noise015 | libero_10_0: keep going (stop=None, pairs=50)
  pi05_noise015 | libero_10_3: keep going (stop=None, pairs=50)
  pi05_noise015 | libero_10_4: baseline is better (stop=37, pairs=37)
  random pi05_nas50 | libero_10_0: settled=100/100, stop=33/45/49, agree=100.0%
  random pi05_noise015 | libero_10_4: settled=100/100, stop=23/34/41, agree=100.0%
report rows: 6 orig comparisons: 6
```
