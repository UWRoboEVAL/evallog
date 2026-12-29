"""Tests for ``evallog.model``, the home of the shared domain types.

The types and constants used to live in ``evallog.replay``. They moved so that
the statistics engine does not depend on replay or on the study files.
``evallog.replay`` still exports each of them, as the same object, so code
written against the old import path keeps working.
"""

import importlib

import pytest

MOVED_NAMES = (
    "DECISION_NEW_BETTER",
    "DECISION_BASELINE_BETTER",
    "DECISION_NO_DIFF",
    "DECISION_INCONCLUSIVE",
    "DECISION_KEEP_GOING",
    "DECISION_NO_DATA",
    "CONCLUSIVE_DECISIONS",
    "UNDECIDED_DECISIONS",
    "VALID_DECISIONS",
    "PairedTrial",
    "StepRecord",
    "ComparisonTrajectory",
    "SequenceEvaluator",
)
HELPER_NAMES = ("is_plain_int", "validate_supported_correction")


@pytest.mark.parametrize("name", MOVED_NAMES + HELPER_NAMES)
def test_model_defines_name(name):
    model = importlib.import_module("evallog.model")
    assert hasattr(model, name)


@pytest.mark.parametrize("name", MOVED_NAMES)
def test_replay_exports_the_same_object(name):
    model = importlib.import_module("evallog.model")
    replay = importlib.import_module("evallog.replay")
    assert getattr(replay, name) is getattr(model, name)


@pytest.mark.parametrize("name", MOVED_NAMES)
def test_replay_all_lists_moved_name(name):
    replay = importlib.import_module("evallog.replay")
    assert name in replay.__all__


def test_replay_all_names_exist():
    replay = importlib.import_module("evallog.replay")
    missing = [name for name in replay.__all__ if not hasattr(replay, name)]
    assert missing == []


def test_replay_all_keeps_its_own_public_names():
    replay = importlib.import_module("evallog.replay")
    own = {
        "ORDERS",
        "StudyConfig",
        "PairExtraction",
        "SingleReplayResult",
        "RandomRunRecord",
        "RandomReplayResult",
        "StudyReplaySummary",
        "order_trials_chronologically",
        "extract_paired_trials",
        "generate_pair_shuffles",
        "compute_trials_saved",
        "replay_comparison",
        "replay_study",
        "load_sample_study",
    }
    assert own <= set(replay.__all__)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(1, True), (0, True), (-3, True), (True, False), (1.0, False), ("1", False)],
)
def test_is_plain_int(value, expected):
    from evallog.model import is_plain_int

    assert is_plain_int(value) is expected


def test_validate_supported_correction_accepts_fwer():
    from evallog.model import validate_supported_correction

    assert validate_supported_correction("fwer") is None


@pytest.mark.parametrize(
    ("correction", "message"),
    [("fdr", "not supported yet"), ("bonferroni", "Unsupported correction")],
)
def test_validate_supported_correction_rejects_others(correction, message):
    from evallog.model import validate_supported_correction

    with pytest.raises(ValueError, match=message):
        validate_supported_correction(correction)


def test_study_uses_the_model_helper():
    from evallog import model, study

    assert study._is_plain_int is model.is_plain_int
