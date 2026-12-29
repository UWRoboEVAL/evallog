"""Tests for ``evallog.report._files``, the atomic file writers.

``export.py`` and ``plots.py`` both write files atomically. The writers used
to live in ``export.py``, so ``plots.py`` imported ``export.py`` while
``export.py`` imported ``plots.py`` inside a function. They now live in a
module of their own that both import.
"""

import importlib

import pytest


def test_write_text_atomic_creates_parents_and_returns_path(tmp_path):
    from evallog.report._files import write_text_atomic

    target = tmp_path / "nested" / "dir" / "out.txt"
    assert write_text_atomic(target, "héllo\n") == target
    assert target.read_text(encoding="utf-8") == "héllo\n"
    assert not list(target.parent.glob(".*.tmp"))


def test_write_bytes_atomic_replaces_an_existing_file(tmp_path):
    from evallog.report._files import write_bytes_atomic

    target = tmp_path / "out.bin"
    target.write_bytes(b"old")
    assert write_bytes_atomic(target, b"new") == target
    assert target.read_bytes() == b"new"


def test_failed_replace_keeps_the_old_file_and_no_temp(tmp_path, monkeypatch):
    from evallog.report import _files

    target = tmp_path / "out.txt"
    target.write_text("kept", encoding="utf-8")

    def boom(_src, _dst):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(_files.os, "replace", boom)
    with pytest.raises(OSError, match="simulated replace failure"):
        _files.write_text_atomic(target, "lost")

    assert target.read_text(encoding="utf-8") == "kept"
    assert not list(tmp_path.glob(".*.tmp"))


@pytest.mark.parametrize("module", ["evallog.report.export", "evallog.report.plots"])
def test_writers_are_not_left_behind(module):
    loaded = importlib.import_module(module)
    assert not hasattr(loaded, "_write_bytes_atomic")
    assert not hasattr(loaded, "_write_text_atomic")


def test_export_imports_plots_at_module_level():
    """``export.py`` no longer hides its import of ``plots`` inside a function."""
    import ast
    from pathlib import Path

    from evallog.report import export

    tree = ast.parse(Path(export.__file__).read_text(encoding="utf-8"))
    nested = [
        node.lineno
        for function in ast.walk(tree)
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        for node in ast.walk(function)
        if isinstance(node, ast.ImportFrom) and node.module == "evallog.report.plots"
    ]
    assert nested == []
    assert hasattr(export, "render_evidence_plot_html")
