"""Test that evallog installs and imports."""

import evallog


def test_version():
    """The package has a version string."""
    assert isinstance(evallog.__version__, str)
