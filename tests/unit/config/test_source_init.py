from pathlib import Path

import pytest

from zeroref.config.ccs_render import SOURCE_TREE_HEADER, render_config_toml
from zeroref.config.loader import load_config
from zeroref.config.schema import WorkspaceConfig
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
    assert [
        (configuration.name, configuration.core) for configuration in project.configurations
    ] == [(DEFAULT_CONFIGURATION, Core.C28X)]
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


def test_a_missing_folder_is_named_as_missing(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="folder not found"):
        scan_source_tree(tmp_path / "typo", Core.C28X)


def test_headers_sharing_a_name_across_folders_are_pointed_out(workspace: Path) -> None:
    touch(workspace, "main.c", "f28004x/device.h", "f2837xd/device.h", "f2837xd/board.h")

    project = scan_source_tree(workspace, Core.C28X)

    assert project.warnings == (
        "headers with the same name are in more than one include folder (device.h); "
        "remove the folders your build does not use from include_dirs",
    )


def test_ccs_build_output_folders_are_left_out(workspace: Path) -> None:
    touch(
        workspace,
        "main.c",
        "CPU1_RAM/objects.mk",
        "CPU1_RAM/syscfg/board.c",
        "CPU1_RAM/syscfg/board.h",
    )

    configuration = scan_source_tree(workspace, Core.C28X).configurations[0]

    assert configuration.include_dirs == ()
    assert configuration.exclude == ("CPU1_RAM/**",)


def test_only_build_output_is_not_a_source_tree(workspace: Path) -> None:
    touch(workspace, "Debug/objects.mk", "Debug/syscfg/board.c")

    with pytest.raises(ConfigError, match="no C source"):
        scan_source_tree(workspace, Core.C28X)


def test_configuration_name_avoids_a_source_folder_of_the_same_name(workspace: Path) -> None:
    touch(workspace, "debug/trace.c")

    configuration = scan_source_tree(workspace, Core.C28X).configurations[0]

    assert configuration.name.casefold() != "debug"


def write_and_load(workspace: Path, core: Core) -> WorkspaceConfig:
    path = workspace / "zeroref.toml"
    text = render_config_toml(
        [scan_source_tree(workspace, core)], workspace, header=SOURCE_TREE_HEADER
    )
    path.write_text(text, encoding="utf-8")
    return load_config(path)


def compiled(workspace: Path, config: WorkspaceConfig) -> list[tuple[str, Core]]:
    return sorted(
        (job.main_file.relative_to(workspace).as_posix(), job.core)
        for job in discover_sources(config).jobs
    )


def test_rendered_tree_compiles_neither_build_output_nor_skips_sources(workspace: Path) -> None:
    touch(workspace, "debug/trace.c", "Release/objects.mk", "Release/syscfg/board.c")

    assert compiled(workspace, write_and_load(workspace, Core.C28X)) == [
        ("debug/trace.c", Core.C28X)
    ]


def test_rendered_source_tree_loads_and_builds_every_source(workspace: Path) -> None:
    touch(workspace, "src/main.c", "src/comm.c", "include/app.h")

    config = write_and_load(workspace, Core.CM)

    assert (workspace / "zeroref.toml").read_text(encoding="utf-8").startswith(SOURCE_TREE_HEADER)
    assert config.projects[0].configurations[0].include_dirs == (workspace / "include",)
    assert compiled(workspace, config) == [("src/comm.c", Core.CM), ("src/main.c", Core.CM)]
