import pytest

from evallog.report.summary import format_alpha_percent

# Original function for my reference (simple version)
# def format_alpha_percent(alpha: float) -> str:
#     """Format an alpha level such as ``0.05`` as ``'5%'``."""
#     return f"{alpha * 100:g}%"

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

def test_edge_format_alpha_percent(not_alpha_values):
    """
    author: 15abhishek
    reviewer: Kevinma0215
    category: edge test
    """
    for alpha in not_alpha_values:
        with pytest.raises((ValueError, TypeError)):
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


# Original function for my reference (updated version that handles all edge cases)
# def format_alpha_percent(alpha: float) -> str:
#     """Format an alpha level such as ``0.05`` as ``'5%'``.

#     Rejects non-real inputs (including ``bool``) with ``TypeError``, and rejects
#     values outside ``(0, 1)``, non-finite floats, or values that trigger
#     scientific notation or precision loss under ``:g`` formatting with
#     ``ValueError``.
#     """
#     if isinstance(alpha, bool) or not isinstance(alpha, Real):
#         raise TypeError(f"alpha must be a real number, not {type(alpha).__name__}.")

#     if not (0 < alpha < 1):
#         raise ValueError(
#             f"alpha must be finite and satisfy 0 < alpha < 1, not {alpha!r}."
#         )

#     value = float(alpha)
#     formatted = f"{value * 100:g}"
#     parsed = float(formatted)
#     if (
#         not math.isfinite(value)
#         or "e" in formatted.lower()
#         or not (0.0 < parsed < 100.0)
#         or not math.isclose(parsed / 100.0, value, rel_tol=1e-12, abs_tol=0.0)
#     ):
#         raise ValueError(
#             f"alpha={alpha!r} cannot be formatted accurately without scientific "
#             "notation using ':g'."
#         )
#     return f"{formatted}%"