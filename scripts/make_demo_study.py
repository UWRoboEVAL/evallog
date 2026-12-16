"""Create a demo study that is two pairs away from a decision.

The study compares pi05_noise015 with pi05_base on libero_10_8, using the
first 24 pairs of data/libero_full_trials.csv in their original order. That
comparison stops at pair 26, so logging the next two pairs turns "keep going"
into STOP. The dashboard fills in the fields, so that takes four clicks.

Usage:
    python scripts/make_demo_study.py [--name demo] [--dir .]
"""

import argparse
import csv
import sys
from pathlib import Path

from evallog.status import compute_status, format_status_table
from evallog.store import CsvTrialStore, StoreError
from evallog.study import TRIALS_FILE, StudyError, create_study, load_verified_study

DATA_FILE = Path(__file__).resolve().parents[1] / "data" / "libero_full_trials.csv"
BASELINE = "pi05_base"
POLICY = "pi05_noise015"
TASK = "libero_10_8"
PAIRS = 24  # one more pair is still "keep going"; two more pairs stop
PAIRS_TO_LOG = 2


def read_demo_rows() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Return the rows to import and the rows to log by hand, in file order.

    Returns:
        ``(to_import, to_log)``: the rows of the first ``PAIRS`` pairs, and
        those of the next ``PAIRS_TO_LOG`` pairs.

    Raises:
        OSError: The data file cannot be read.
    """
    with DATA_FILE.open(newline="", encoding="utf-8") as handle:
        rows = [
            row
            for row in csv.DictReader(handle)
            if row["task"] == TASK and row["policy"] in (BASELINE, POLICY)
        ]
    pair_ids = list(dict.fromkeys(row["pair_id"] for row in rows))
    first = set(pair_ids[:PAIRS])
    following = set(pair_ids[PAIRS : PAIRS + PAIRS_TO_LOG])
    return (
        [row for row in rows if row["pair_id"] in first],
        [row for row in rows if row["pair_id"] in following],
    )


def make_demo_study(root: Path, name: str) -> Path:
    """Create the study folder ``root/name`` with the first pairs in it.

    Args:
        root: The existing folder to create the study in.
        name: The study name.

    Returns:
        The new study folder.

    Raises:
        StudyError: The name is invalid, ``root`` does not exist, or the study
            already exists.
        StoreError: The trials could not be written.
        OSError: The data file cannot be read, or the folder not written.

    Side effects:
        Creates the study folder and writes its trials.
    """
    folder, config, _ = create_study(root, name, BASELINE, [POLICY], [TASK])
    to_import, _ = read_demo_rows()
    CsvTrialStore(folder / TRIALS_FILE, config.study_id).append_many(to_import)
    return folder


def main() -> None:
    """Create the study, print its status, and say what to log next.

    Side effects:
        Reads the command line, creates the study folder and prints. Exits with
        an error message if the study cannot be created.
    """
    parser = argparse.ArgumentParser(description="Create the demo study.")
    parser.add_argument("--name", default="demo", help="Study name (default: demo).")
    parser.add_argument("--dir", default=".", type=Path, help="Where to create it.")
    args = parser.parse_args()

    try:
        folder = make_demo_study(args.dir, args.name)
        config, trials, _ = load_verified_study(folder)
    except (StudyError, StoreError, OSError) as exc:
        sys.exit(f"Error: {exc}")

    print(f"Created {folder} with {PAIRS} pairs.\n")
    print(format_status_table(config, compute_status(config, trials)))
    print(f"\nOpen the dashboard: evallog dashboard --study {folder}")
    print("On the Log trial page, click these buttons. The fields fill themselves:")
    _, to_log = read_demo_rows()
    for number, row in enumerate(sorted(to_log, key=lambda r: r["pair_id"]), start=1):
        button = "✓ Success" if row["success"] == "1" else "✗ Failure"
        print(f"  {number}. {button}   ({row['policy']}, {row['pair_id']})")
    print("After the last click the status should say STOP.")


if __name__ == "__main__":
    main()
