"""Tests for creating, loading and verifying a study (evallog.study)."""

import pytest
from click.testing import CliRunner

from evallog.cli import main
from evallog.schema import FIELDS
from evallog.study import (
    DEFAULTS,
    StudyError,
    create_from_file,
    create_study,
    load_verified_study,
)


@pytest.fixture
def study(tmp_path):
    folder, _, _ = create_study(
        tmp_path, "demo", "pi05_base", ["pi05_nas50", "pi05_noise015"], ["libero_10_0"]
    )
    return folder


def test_init_creates_loadable_study(tmp_path):
    """A new study has every file and loads with matching settings."""
    folder, config, defaults_used = create_study(
        tmp_path, "demo", "pi05_base", ["a", "b"], ["t1", "t2", "t3"]
    )
    assert folder == tmp_path / "demo"
    assert sorted(p.name for p in folder.iterdir()) == [
        "reports",
        "study.yaml",
        "study.yaml.sha256",
        "trials.csv",
    ]
    assert (folder / "trials.csv").read_text() == ",".join(FIELDS) + "\n"
    loaded, trials, _ = load_verified_study(folder)
    assert loaded == config
    assert trials == []
    assert len(loaded.comparisons) == 6
    assert defaults_used == list(DEFAULTS)


def test_study_yaml_has_comment_above_each_setting(study):
    """Every setting line in study.yaml follows one comment line."""
    lines = (study / "study.yaml").read_text().splitlines()
    for number, line in enumerate(lines):
        if line and not line.startswith(("#", "-")):
            assert lines[number - 1].startswith("# ")


def test_invalid_settings_report_every_problem_and_create_nothing(tmp_path):
    """All problems come back at once and no folder is made."""
    with pytest.raises(StudyError) as info:
        create_study(
            tmp_path,
            "bad name",
            "a",
            ["a", "b", "b"],
            [],
            alpha=0.21,
            delta=1,
            max_trials=2.5,
            metric="speed",
            correction="bonf",
        )
    assert len(info.value.problems) == 9
    assert list(tmp_path.iterdir()) == []


def test_alpha_boundaries(tmp_path):
    """alpha 0.20 is accepted; 0 and 0.21 are rejected."""
    create_study(tmp_path, "ok", "b", ["p"], ["t"], alpha=0.20)
    for alpha in (0, 0.21):
        with pytest.raises(StudyError):
            create_study(tmp_path, f"bad{alpha}", "b", ["p"], ["t"], alpha=alpha)
    assert [p.name for p in tmp_path.iterdir()] == ["ok"]


def test_init_twice_fails(study):
    """Creating a study that exists fails and leaves it unchanged."""
    before = (study / "study.yaml").read_bytes()
    with pytest.raises(StudyError, match="already exists") as info:
        create_study(study.parent, "demo", "x", ["y"], ["z"])
    assert info.value.problems == []
    assert (study / "study.yaml").read_bytes() == before


def test_changed_setting_is_refused(study):
    """Changing one value in study.yaml makes the next read fail."""
    path = study / "study.yaml"
    path.write_text(path.read_text().replace("alpha: 0.05", "alpha: 0.06"))
    with pytest.raises(StudyError, match="changed after the study was created"):
        load_verified_study(study)


def test_changed_comment_is_accepted(study):
    """Editing a comment or the spacing is not a change to the settings."""
    path = study / "study.yaml"
    text = path.read_text().replace("# Unique name", "# Edited. Unique name")
    path.write_text(text.replace("alpha: 0.05", "alpha:   0.050"))
    load_verified_study(study)


def test_missing_fingerprint_is_refused(study):
    """A study without study.yaml.sha256 is refused."""
    (study / "study.yaml.sha256").unlink()
    with pytest.raises(StudyError, match="is missing"):
        load_verified_study(study)


def test_create_from_file_copies_settings(study, tmp_path):
    """A study made from another study.yaml has its settings and a new name."""
    _, copy, defaults_used = create_from_file(study / "study.yaml", tmp_path, "copy")
    original, _, _ = load_verified_study(study)
    assert copy.study_id == "copy"
    assert copy.policies == original.policies
    assert copy.alpha == original.alpha
    assert defaults_used == []


def test_cli_init_exit_codes(tmp_path):
    """evallog init exits 0 when created, 2 for bad settings, 1 if it exists."""
    runner = CliRunner()
    args = [
        "init",
        "--dir",
        str(tmp_path),
        "--name",
        "demo",
        "--baseline",
        "b",
        "--policy",
        "p",
        "--task",
        "t",
    ]
    created = runner.invoke(main, args)
    assert created.exit_code == 0
    assert "Comparisons: 1" in created.output
    assert runner.invoke(main, [*args, "--alpha", "0.5"]).exit_code == 2
    assert runner.invoke(main, args).exit_code == 1
