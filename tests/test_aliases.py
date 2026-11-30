"""Tests for evallog.io.aliases."""

import pandas as pd
import pytest

from evallog.io.aliases import apply_aliases, read_aliases


def test_read_aliases(tmp_path):
    path = tmp_path / "aliases.csv"
    path.write_text("alias,name\npi0.5,pi05_base\n")
    assert read_aliases(path) == {"pi0.5": "pi05_base"}


def test_read_aliases_empty_file(tmp_path):
    path = tmp_path / "aliases.csv"
    path.write_text("")
    with pytest.raises(ValueError, match="empty"):
        read_aliases(path)


def test_read_aliases_missing_column(tmp_path):
    path = tmp_path / "aliases.csv"
    path.write_text("alias\npi0.5\n")
    with pytest.raises(ValueError, match="name"):
        read_aliases(path)


def test_read_aliases_two_names(tmp_path):
    path = tmp_path / "aliases.csv"
    path.write_text("alias,name\npi0.5,pi05_base\npi0.5,pi05_nas50\n")
    with pytest.raises(ValueError, match="two names"):
        read_aliases(path)


def test_apply_aliases_keeps_other_names():
    policies = pd.Series(["pi0.5", "pi05_nas50"])
    result = apply_aliases(policies, {"pi0.5": "pi05_base"})
    assert list(result) == ["pi05_base", "pi05_nas50"]
