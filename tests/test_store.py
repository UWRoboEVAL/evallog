"""Tests for writing and reading trials (evallog.store)."""

import csv
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from evallog.schema import Trial
from evallog.store import CsvTrialStore, StoreError, load_trials_from_csv, trial_to_row
from evallog.study import create_study

LIBERO_CSV = Path(__file__).resolve().parents[1] / "data" / "libero_full_trials.csv"


@pytest.fixture
def store(tmp_path):
    folder, config, _ = create_study(
        tmp_path,
        "demo",
        "pi05_base",
        ["pi05_nas50", "pi05_noise015"],
        ["libero_10_0", "libero_10_3", "libero_10_4"],
    )
    return CsvTrialStore(folder / "trials.csv", config.study_id)


def row(**overrides):
    base = {
        "source": "sim",
        "policy": "pi05_base",
        "task": "libero_10_0",
        "success": "1",
        "pair_id": "p1",
    }
    return {**base, **overrides}


def test_append_then_read_all_round_trips(store):
    """Appended trials read back the same, in the same order."""
    written = store.append_many(
        [row(pair_id=f"p{i}", progress="0.5") for i in range(3)]
    )
    assert store.read_all() == written
    assert [t.pair_id for t in written] == ["p0", "p1", "p2"]


def test_libero_file_round_trips(store):
    """All 1,500 LIBERO rows go in and come back in file order."""
    with LIBERO_CSV.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    store.append_many(rows)
    expected = [replace(t, study_id="demo") for t in load_trials_from_csv(LIBERO_CSV)]
    assert store.read_all() == expected
    assert len(expected) == 1500


def test_fills_trial_id_study_id_and_timestamp(store):
    """Missing trial_id and timestamp are filled; study_id is always replaced."""
    trial = store.append(row(study_id="other"))
    assert trial.study_id == "demo"
    assert trial.trial_id.startswith("demo-")
    assert trial.timestamp.tzinfo == UTC


def test_batch_with_one_bad_row_writes_nothing(store):
    """One invalid row rejects the whole batch and leaves the file unchanged."""
    before = store.path.read_bytes()
    with pytest.raises(StoreError) as info:
        store.append_many([row(), row(pair_id="p2"), row(success="yes"), row()])
    assert info.value.messages == ["Row 3: success must be 0 or 1, not 'yes'."]
    assert store.path.read_bytes() == before


def test_repeated_trial_id_is_refused(store):
    """A trial_id already in the file, or repeated in a batch, is refused."""
    store.append(row(trial_id="t1"))
    before = store.path.read_bytes()
    with pytest.raises(StoreError) as info:
        store.append_many([row(trial_id="t1"), row(trial_id="t2"), row(trial_id="t2")])
    assert len(info.value.messages) == 2
    assert store.path.read_bytes() == before


def test_trial_to_row_formats_values():
    """success is 0/1, timestamp is UTC to the second, None is blank."""
    trial = Trial(
        trial_id="t1",
        study_id="s",
        source="sim",
        timestamp=datetime(2026, 11, 14, 3, 41, 48, 500000, tzinfo=UTC),
        policy="p",
        task="t",
        success=0,
        progress=0.25,
    )
    result = trial_to_row(trial)
    assert result["success"] == "0"
    assert result["progress"] == "0.25"
    assert result["timestamp"] == "2026-11-14T03:41:48+00:00"
    assert result["pair_id"] == ""
