"""Tests for summary.py"""

import pytest

from evallog.report.summary import format_alpha_percent


@pytest.fixture
def alpha_values():
    return [0.01, 0.05, 0.10, 0.25, 0.50, 0.99]

@pytest.fixture
def alpha_value_results():
    return ["1%", "5%", "10%", "25%", "50%", "99%"]

@pytest.fixture
def not_alpha_values():
    return [0, 1, 2, -1, 0.00000000001, 0.10000000001, 0.99999999999, None, "five", [1, 2]]

def test_smoke_format_alpha_percent(alpha_values):
    """
    author: 15abhishek
    reviewer: Kevinma0215
    category: smoke test
    """
    alpha = alpha_values[2]
    result = format_alpha_percent(alpha)
    assert result == f"{alpha * 100:g}%"
    assert isinstance(result, str)
    assert result.endswith("%")

def test_one_shot_format_alpha_percent(alpha_values):
    """
    author: 15abhishek
    reviewer: Kevinma0215
    category: one-shot test
    """
    alpha = alpha_values[0]
    result = format_alpha_percent(alpha)
    assert result == "1%"



@pytest.mark.parametrize(
    ("alpha", "err_type", "err_msg"),
    [
        (0, ValueError, "alpha must be finite and satisfy 0 < alpha < 1, not"),
        (1, ValueError, "alpha must be finite and satisfy 0 < alpha < 1, not"),
        (2, ValueError, "alpha must be finite and satisfy 0 < alpha < 1, not"),
        (-1, ValueError, "alpha must be finite and satisfy 0 < alpha < 1, not"),
        (0.00000000001, ValueError, "cannot be formatted accurately without scientific"),
        (0.10000000001, ValueError, "cannot be formatted accurately without scientific"),
        (0.99999999999, ValueError, "cannot be formatted accurately without scientific"),
        (None, TypeError, "alpha must be a real number"),
        ("five", TypeError, "alpha must be a real number"),
        ([1, 2], TypeError, "alpha must be a real number"),
    ]
)

def test_edge_format_alpha_percent(alpha, err_type, err_msg):
    """
    author: 15abhishek
    reviewer: Kevinma0215
    category: edge test
    """
    with pytest.raises(err_type, match=err_msg):
        format_alpha_percent(alpha)

def test_pattern_format_alpha_percent(alpha_values, alpha_value_results):
    """
    author: 15abhishek
    reviewer: Kevinma0215
    category: pattern test
    """
    for alpha, result in zip(alpha_values, alpha_value_results):
        assert format_alpha_percent(alpha) == result
        assert isinstance(result, str)
        assert result.endswith("%")