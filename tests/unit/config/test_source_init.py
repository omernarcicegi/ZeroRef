from pathlib import Path

import pytest

from zeroref.config.ccs_render import SOURCE_TREE_HEADER, render_config_toml
from zeroref.config.loader import load_config
from zeroref.config.source_init import DEFAULT_CONFIGURATION, scan_source_tree
from zeroref.discovery import discover_sources
from zeroref.errors import ConfigError
from zeroref.model import Core


def touch(root: Path, *relative_paths: str) -> None:
    for relative in relative_paths:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "bms"
    root.mkdir()
    return root.resolve()


def test_flat_folder_becomes_one_project_with_one_configuration(workspace: Path) -> None:
    touch(workspace, "main.c", "types.h")

    project = scan_source_tree(workspace, Core.C28X)

    assert project.name == "bms"
    assert project.root == workspace
    assert [(c.name, c.core) for c in project.configurations] == [
        (DEFAULT_CONFIGURATION, Core.C28X)
    ]
    assert project.configurations[0].include_dirs == (".",)
    assert project.warnings == ()


def test_every_folder_holding_a_header_is_an_include_folder(workspace: Path) -> None:
    touch(workspace, "src/main.c", "include/app.h", "include/drivers/adc.h", "src/local.h")

    project = scan_source_tree(workspace, Core.C28X)

    assert project.configurations[0].include_dirs == ("include", "include/drivers", "src")


def test_hidden_folders_are_skipped(workspace: Path) -> None:
    touch(workspace, "main.c", ".git/objects/stale.h", ".cache/old.c")

    project = scan_source_tree(workspace, Core.C28X)

    assert project.configurations[0].include_dirs == ()


def test_a_cla_file_counts_as_a_source(workspace: Path) -> None:
    touch(workspace, "tasks.cla")

    assert scan_source_tree(workspace, Core.CLA).configurations[0].core is Core.CLA


def test_a_folder_without_c_sources_is_rejected(workspace: Path) -> None:
    touch(workspace, "README.md", "only.h", ".hidden/main.c")

    with pytest.raises(ConfigError, match="no C source"):
        scan_source_tree(workspace, Core.C28X)


def test_ccs_project_files_are_pointed_out(workspace: Path) -> None:
    touch(workspace, "main.c", "app/.cproject", "examples/blinky.projectspec")

    project = scan_source_tree(workspace, Core.C28X)

    assert len(project.warnings) == 1
    assert "--from-ccs" in project.warnings[0]
    assert "app/.cproject" in project.warnings[0]
    assert "examples/blinky.projectspec" in project.warnings[0]


def test_rendered_source_tree_loads_and_builds_every_source(workspace: Path) -> None:
    touch(workspace, "src/main.c", "src/comm.c", "include/app.h")
    path = workspace / "zeroref.toml"
    text = render_config_toml(
        [scan_source_tree(workspace, Core.CM)], workspace, header=SOURCE_TREE_HEADER
    )
    path.write_text(text, encoding="utf-8")

    config = load_config(path)

    assert text.startswith(SOURCE_TREE_HEADER)
    assert config.projects[0].configurations[0].include_dirs == (workspace / "include",)
    assert sorted(
        (job.main_file.relative_to(workspace).as_posix(), job.core)
        for job in discover_sources(config).jobs
    ) == [("src/comm.c", Core.CM), ("src/main.c", Core.CM)]
