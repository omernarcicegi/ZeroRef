import shutil
from pathlib import Path

import pytest

from zeroref.cli import main
from zeroref.config.loader import load_config
from zeroref.errors import ExitCode

FIXTURES = Path(__file__).parents[1] / "fixtures" / "ccs"


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "workspace"
    shutil.copytree(FIXTURES / "workspace", target)
    monkeypatch.chdir(target)
    return target.resolve()


def test_init_writes_a_workspace_with_every_project(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["init", "--from-ccs", "cpu1_app", "cm_app"])

    config = load_config(workspace / "zeroref.toml")
    assert exit_code == ExitCode.OK
    assert [project.name for project in config.projects] == ["cpu1_app", "cm_app"]
    assert "2 projects and 3 build configurations" in capsys.readouterr().out


def test_init_prints_import_warnings(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["init", "--from-ccs", "cm_app"])

    assert "warning: cm_app: the project uses CCS products" in capsys.readouterr().err


def test_init_does_not_overwrite_without_force(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace / "zeroref.toml").write_text("keep = 1\n", encoding="utf-8")

    exit_code = main(["init", "--from-ccs", "cm_app"])

    assert exit_code == ExitCode.ERROR
    assert (workspace / "zeroref.toml").read_text(encoding="utf-8") == "keep = 1\n"
    assert "--force" in capsys.readouterr().err


def test_init_overwrites_with_force(workspace: Path) -> None:
    (workspace / "zeroref.toml").write_text("keep = 1\n", encoding="utf-8")

    exit_code = main(["init", "--from-ccs", "cm_app", "--force"])

    assert exit_code == ExitCode.OK
    assert load_config(workspace / "zeroref.toml").projects[0].name == "cm_app"


def test_init_summary_counts_a_single_project(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["init", "--from-ccs", "cm_app"])

    assert "with 1 project and 1 build configuration\n" in capsys.readouterr().out


def test_init_output_must_be_in_a_folder_containing_the_projects(workspace: Path) -> None:
    exit_code = main(["init", "--from-ccs", "cm_app", "--output", "settings/zr.toml"])

    assert exit_code == ExitCode.ERROR
    assert not (workspace / "settings").exists()


def test_init_output_in_a_parent_folder_covers_the_projects(workspace: Path) -> None:
    output = workspace / "custom.toml"

    exit_code = main(["init", "--from-ccs", "cm_app", "--output", str(output)])

    assert exit_code == ExitCode.OK
    assert load_config(output).projects[0].root == workspace / "cm_app"


def test_init_lists_variables_that_still_need_a_value(
    workspace: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("C2000WARE_ROOT", raising=False)
    project_file = workspace / "cm_app/.project"
    text = project_file.read_text(encoding="utf-8")
    project_file.write_text(
        text.replace("<name>C2000WARE_ROOT</name>", "<name>OTHER</name>"), encoding="utf-8"
    )

    exit_code = main(["init", "--from-ccs", "cm_app"])

    assert exit_code == ExitCode.OK
    assert "C2000WARE_ROOT" in capsys.readouterr().err


def test_init_reports_import_errors_and_writes_nothing(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["init", "--from-ccs", "missing"])

    assert exit_code == ExitCode.ERROR
    assert "not found" in capsys.readouterr().err
    assert not (workspace / "zeroref.toml").exists()


def test_init_reports_an_unwritable_output(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace / "taken").mkdir()

    exit_code = main(["init", "--from-ccs", "cm_app", "--output", "taken", "--force"])

    assert exit_code == ExitCode.ERROR
    assert "cannot write" in capsys.readouterr().err
