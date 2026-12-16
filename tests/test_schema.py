import pytest

from evallog.schema import find_problems, parse_trial


@pytest.fixture
def valid_row():
    return {
        "trial_id": "t1",
        "study_id": "s1",
        "source": "sim",
        "timestamp": "2026-11-14T03:41:48+00:00",
        "policy": "pi05_base",
        "task": "libero_10_0",
        "success": "1",
        "pair_id": "p1",
    }


# 1. Smoke test
def test_smoke(valid_row):
    """
    author: Haollll
    reviewer: HangSensei
    category: smoke test
    """
    problems = find_problems(valid_row)
    assert isinstance(problems, list)


# 2. One-shot test
def test_one_shot(valid_row):
    """
    author: Haollll
    reviewer: HangSensei
    category: one-shot test
    """
    trial, problems = parse_trial(valid_row)

    assert trial is not None
    assert trial.success == 1
    assert trial.source == "sim"
    assert problems == []


# 3. Pattern test
@pytest.mark.parametrize("source", ["real", "sim", "roboarena"])
def test_pattern(valid_row, source):
    """
    author: Haollll
    reviewer: HangSensei
    category: pattern test
    """
    valid_row["source"] = source

    assert find_problems(valid_row) == []


# 4. Edge test
@pytest.mark.parametrize(
    "progress, expected_valid",
    [
        ("0", True),
        ("1", True),
        ("-0.01", False),
        ("1.01", False),
    ],
)
def test_edge(valid_row, progress, expected_valid):
    """
    author: Haollll
    reviewer: HangSensei
    category: edge test
    """
    valid_row["progress"] = progress
    problems = find_problems(valid_row)

    if expected_valid:
        assert problems == []
    else:
        assert len(problems) == 1
        assert problems[0].field == "progress"
        assert problems[0].severity == "error"
