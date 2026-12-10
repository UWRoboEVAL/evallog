from evallog.io.aliases import read_aliases

import pytest


def test_read_aliases_conflict(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: edge test

    read alias file where one alias has two different names, check error raise
    """
    path = tmp_path / "tmp_aliases.csv"
    path.write_text("alias,name\n"
                    "pi0.5,pi05_base\n"
                    "pi0.5,pi05_droid\n")
    # try:
    #     read_aliases(path)
    # except ValueError as error:
    #     assert "two names" in str(error)
    # else:
    #     raise AssertionError("read_aliases did not raise an error")
    with pytest.raises(ValueError, match="two names"):
        read_aliases(path)


def test_read_aliases_repeat(tmp_path):
    """
    author: HangSensei
    reviewer: Haollll
    category: one-shot test

    read alias file the one alias is written twice with same name, check one entry
    """
    path = tmp_path / "tmp_aliases.csv"
    path.write_text("alias,name\n"
                    "pi0.5,pi05_base\n"
                    "pi0.5,pi05_base\n")
    aliases = read_aliases(path)
    assert aliases == {"pi0.5": "pi05_base"}