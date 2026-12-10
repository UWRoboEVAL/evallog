import pytest

from evallog.io.aliases import read_aliases


def test_read_aliases_conflict(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: edge test

    input: alias file, pi0.5 has 2 different names
    expected: ValueError saying the alias has two namess
    """
    path = tmp_path / "tmp_aliases.csv"
    path.write_text("alias,name\n"
                    "pi0.5,pi05_base\n"
                    "pi0.5,pi05_droid\n")
    with pytest.raises(ValueError, match="two names"):
        read_aliases(path)


def test_read_aliases_repeat(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: one-shot test

    input: alias file with line pi0.5,pi05_base twice
    expected: one entry, {"pi0.5": "pi05_base"}
    """
    path = tmp_path / "tmp_aliases.csv"
    path.write_text("alias,name\n"
                    "pi0.5,pi05_base\n"
                    "pi0.5,pi05_base\n")
    aliases = read_aliases(path)
    assert aliases == {"pi0.5": "pi05_base"}