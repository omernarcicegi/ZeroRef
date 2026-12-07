from pathlib import Path
from typing import Any

import pytest

from zeroref.config.schema import WorkspaceConfig
from zeroref.discovery import SourceSet, discover_sources
from zeroref.model import Core, FileKind, FileRole

RAM = {"name": "CPU1_RAM", "core": "c28x"}
FLASH = {"name": "CPU1_FLASH", "core": "c28x"}


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path.resolve() / "workspace"
    (root / "cpu1").mkdir(parents=True)
    return root


def touch(root: Path, *relative_paths: str) -> None:
    for relative in relative_paths:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")


def make_config(
    workspace: Path,
    *,
    configurations: tuple[dict[str, Any], ...] = (RAM,),
    project: dict[str, Any] | None = None,
    **workspace_fields: Any,
) -> WorkspaceConfig:
    project_fields = {
        "name": "cpu1",
        "root": str(workspace / "cpu1"),
        "configurations": list(configurations),
        **(project or {}),
    }
    return WorkspaceConfig.model_validate(
        {"schema_version": 1, "root": str(workspace), "projects": [project_fields]}
        | workspace_fields
    )


def relative_files(source_set: SourceSet, workspace: Path) -> dict[str, FileRole]:
    return {file.path.relative_to(workspace).as_posix(): file.role for file in source_set.files}


def relative_paths(paths: tuple[Path, ...], workspace: Path) -> list[str]:
    return [path.relative_to(workspace).as_posix() for path in paths]


def relative_jobs(source_set: SourceSet, workspace: Path) -> list[tuple[str, str, Core]]:
    return [
        (job.configuration.name, job.main_file.relative_to(workspace).as_posix(), job.core)
        for job in source_set.jobs
    ]


def test_files_are_classified_by_extension(workspace: Path) -> None:
    touch(workspace / "cpu1", "main.c", "main.h", "task.cla", "boot.asm", "util.s", "link.cmd")
    touch(workspace / "cpu1", "notes.txt")

    source_set = discover_sources(make_config(workspace))

    kinds = {file.path.name: file.kind for file in source_set.files}
    assert kinds == {
        "boot.asm": FileKind.ASM,
        "link.cmd": FileKind.LINKER_CMD,
        "main.c": FileKind.C_SOURCE,
        "main.h": FileKind.HEADER,
        "task.cla": FileKind.CLA_SOURCE,
        "util.s": FileKind.ASM,
    }


def test_roles_follow_workspace_globs(workspace: Path) -> None:
    touch(workspace / "cpu1", "driverlib/adc.c", "api/public.h", "app.c")
    config = make_config(workspace, vendor=["**/driverlib/**"], public_api=["**/api/**"])

    source_set = discover_sources(config)

    assert relative_files(source_set, workspace) == {
        "cpu1/api/public.h": FileRole.PUBLIC_API,
        "cpu1/app.c": FileRole.PROJECT,
        "cpu1/driverlib/adc.c": FileRole.VENDOR,
    }


def test_vendor_role_takes_precedence_over_public_api(workspace: Path) -> None:
    touch(workspace / "cpu1", "driverlib/api/regs.h")
    config = make_config(workspace, vendor=["**/driverlib/**"], public_api=["**/api/**"])

    source_set = discover_sources(config)

    assert relative_files(source_set, workspace) == {"cpu1/driverlib/api/regs.h": FileRole.VENDOR}


def test_workspace_exclude_removes_files_and_wins_over_vendor(workspace: Path) -> None:
    touch(workspace / "cpu1", "driverlib/legacy/old.c", "app.c")
    config = make_config(workspace, exclude=["**/legacy/**"])

    source_set = discover_sources(config)

    excluded = workspace / "cpu1/driverlib/legacy/old.c"
    assert relative_files(source_set, workspace) == {"cpu1/app.c": FileRole.PROJECT}
    assert source_set.role_of(excluded) is FileRole.EXCLUDED


def test_cla_sources_are_compiled_for_the_cla_core(workspace: Path) -> None:
    touch(workspace / "cpu1", "main.c", "task.cla", "shared.h")

    source_set = discover_sources(make_config(workspace))

    assert relative_jobs(source_set, workspace) == [
        ("CPU1_RAM", "cpu1/main.c", Core.C28X),
        ("CPU1_RAM", "cpu1/task.cla", Core.CLA),
    ]


def test_build_output_is_skipped_except_sysconfig_output_of_the_analyzed_configuration(
    workspace: Path,
) -> None:
    touch(workspace / "cpu1", "main.c", "CPU1_FLASH/stale.c")
    touch(workspace / "cpu1", "CPU1_RAM/syscfg/board.c", "CPU1_FLASH/syscfg/board.c")
    config = make_config(
        workspace, configurations=(RAM, FLASH), project={"configuration": "CPU1_FLASH"}
    )

    source_set = discover_sources(config)

    assert relative_files(source_set, workspace) == {
        "cpu1/CPU1_FLASH/syscfg/board.c": FileRole.GENERATED,
        "cpu1/CPU1_RAM/syscfg/board.c": FileRole.GENERATED,
        "cpu1/main.c": FileRole.PROJECT,
    }
    assert relative_jobs(source_set, workspace) == [
        ("CPU1_FLASH", "cpu1/CPU1_FLASH/syscfg/board.c", Core.C28X),
        ("CPU1_FLASH", "cpu1/main.c", Core.C28X),
    ]
    assert relative_paths(source_set.other_configuration_files, workspace) == [
        "cpu1/CPU1_RAM/syscfg/board.c"
    ]


@pytest.mark.parametrize("configuration", ["CPU1_RAM", "CPU1_FLASH"])
def test_headers_in_every_build_directory_have_the_generated_role(
    workspace: Path, configuration: str
) -> None:
    source_set = discover_sources(make_config(workspace, configurations=(RAM, FLASH)))

    role = source_set.role_of(workspace / f"cpu1/{configuration}/syscfg/board.h")

    assert role is FileRole.GENERATED


@pytest.mark.parametrize(
    ("analyzed", "expected"),
    [
        (None, [("CPU1_RAM", "cpu1/main.c", Core.C28X)]),
        (
            "CPU1_FLASH",
            [
                ("CPU1_FLASH", "cpu1/flash_only.c", Core.C28X),
                ("CPU1_FLASH", "cpu1/main.c", Core.C28X),
            ],
        ),
    ],
    ids=["the first by default", "the chosen one"],
)
def test_only_the_analyzed_configuration_is_compiled(
    workspace: Path, analyzed: str | None, expected: list[tuple[str, str, Core]]
) -> None:
    touch(workspace / "cpu1", "main.c", "flash_only.c")
    ram = RAM | {"exclude": ["flash_only.c"]}
    config = make_config(
        workspace, configurations=(ram, FLASH), project={"configuration": analyzed}
    )

    assert relative_jobs(discover_sources(config), workspace) == expected


def test_project_exclude_removes_files(workspace: Path) -> None:
    touch(workspace / "cpu1", "tests/test_app.c", "app.c")

    source_set = discover_sources(make_config(workspace, project={"exclude": ["tests/**"]}))

    assert relative_files(source_set, workspace) == {"cpu1/app.c": FileRole.PROJECT}


def test_source_patterns_limit_discovery(workspace: Path) -> None:
    touch(workspace / "cpu1", "src/app.c", "src/app.h", "tools/gen.c")

    source_set = discover_sources(make_config(workspace, project={"sources": ["src/*.c"]}))

    assert relative_files(source_set, workspace) == {"cpu1/src/app.c": FileRole.PROJECT}


def test_hidden_directories_are_skipped(workspace: Path) -> None:
    touch(workspace / "cpu1", ".git/stray.c", "app.c")

    source_set = discover_sources(make_config(workspace))

    assert relative_files(source_set, workspace) == {"cpu1/app.c": FileRole.PROJECT}


def test_absolute_pattern_adds_files_outside_workspace_as_vendor(workspace: Path) -> None:
    sdk = workspace.parent / "sdk"
    touch(sdk, "device/device.c", "device/nested/deep.c")
    sources = ["**", f"{sdk.as_posix()}/device/*.c"]

    source_set = discover_sources(make_config(workspace, project={"sources": sources}))

    files = {file.path: file.role for file in source_set.files}
    assert files == {sdk / "device/device.c": FileRole.VENDOR}
    assert [job.main_file for job in source_set.jobs] == [sdk / "device/device.c"]


def test_file_outside_workspace_has_vendor_role(workspace: Path) -> None:
    source_set = discover_sources(make_config(workspace))

    role = source_set.role_of(workspace.parent / "ti/driverlib/inc/hw_types.h")

    assert role is FileRole.VENDOR


def test_discovery_order_is_deterministic(workspace: Path) -> None:
    touch(workspace / "cpu1", "b.c", "a.c", "sub/c.c")
    config = make_config(workspace)

    first = discover_sources(config)
    second = discover_sources(config)

    assert first == second
    assert relative_jobs(first, workspace) == [
        ("CPU1_RAM", "cpu1/a.c", Core.C28X),
        ("CPU1_RAM", "cpu1/b.c", Core.C28X),
        ("CPU1_RAM", "cpu1/sub/c.c", Core.C28X),
    ]


def test_explicit_absolute_files_are_the_only_sources(workspace: Path) -> None:
    sdk = workspace.parent / "sdk"
    touch(sdk, "common/source/device.c", "common/source/other.c")
    touch(workspace / "cpu1", "app.c", "unlisted.c")
    sources = [(sdk / "common/source/device.c").as_posix(), (workspace / "cpu1/app.c").as_posix()]

    source_set = discover_sources(make_config(workspace, project={"sources": sources}))

    assert [job.main_file for job in source_set.jobs] == sorted(
        [sdk / "common/source/device.c", workspace / "cpu1/app.c"], key=str
    )


def test_absolute_pattern_matches_only_its_file_kinds(workspace: Path) -> None:
    sdk = workspace.parent / "sdk"
    touch(sdk, "inc/adc.h", "inc/adc.c")
    sources = [f"{sdk.as_posix()}/inc/*.h"]

    source_set = discover_sources(make_config(workspace, project={"sources": sources}))

    assert [file.path for file in source_set.files] == [sdk / "inc/adc.h"]


def test_absolute_configuration_exclude_pattern(workspace: Path) -> None:
    touch(workspace / "cpu1", "flash/boot.c", "main.c")
    ram = RAM | {"exclude": [f"{(workspace / 'cpu1').as_posix()}/flash/*.c"]}

    source_set = discover_sources(make_config(workspace, configurations=(ram,)))

    assert relative_jobs(source_set, workspace) == [("CPU1_RAM", "cpu1/main.c", Core.C28X)]


def test_folders_named_like_other_build_outputs_are_discovered(workspace: Path) -> None:
    touch(workspace / "cpu1", "debug/trace.c", "Release/notes.h")

    source_set = discover_sources(make_config(workspace))

    assert relative_files(source_set, workspace) == {
        "cpu1/Release/notes.h": FileRole.PROJECT,
        "cpu1/debug/trace.c": FileRole.PROJECT,
    }


def symlink_or_skip(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError as error:  # Windows without developer mode cannot create symlinks.
        pytest.skip(f"symlinks unavailable: {error}")


def test_symlinked_directory_is_followed(workspace: Path) -> None:
    shared = workspace.parent / "shared"
    touch(shared, "util.c")
    symlink_or_skip(workspace / "cpu1/common", shared)

    source_set = discover_sources(make_config(workspace))

    assert [file.path for file in source_set.files] == [shared / "util.c"]


def test_symlink_cycle_is_walked_once(workspace: Path) -> None:
    touch(workspace / "cpu1", "app.c")
    symlink_or_skip(workspace / "cpu1/loop", workspace / "cpu1")

    source_set = discover_sources(make_config(workspace))

    assert relative_files(source_set, workspace) == {"cpu1/app.c": FileRole.PROJECT}


def test_exclude_matches_the_linked_path_of_a_file(workspace: Path) -> None:
    outside = workspace.parent / "legacy.c"
    touch(workspace.parent, "legacy.c")
    touch(workspace / "cpu1", "main.c")
    (workspace / "cpu1/src").mkdir()
    symlink_or_skip(workspace / "cpu1/src/legacy.c", outside)
    ram = RAM | {"exclude": ["src/legacy.c"]}

    source_set = discover_sources(make_config(workspace, configurations=(ram,)))

    assert relative_jobs(source_set, workspace) == [("CPU1_RAM", "cpu1/main.c", Core.C28X)]


def test_absolute_workspace_glob_matches_files_inside_workspace(workspace: Path) -> None:
    touch(workspace / "cpu1", "sdk/adc.c", "app.c")
    vendor = [f"{(workspace / 'cpu1/sdk').as_posix()}/**"]

    source_set = discover_sources(make_config(workspace, vendor=vendor))

    assert relative_files(source_set, workspace) == {
        "cpu1/app.c": FileRole.PROJECT,
        "cpu1/sdk/adc.c": FileRole.VENDOR,
    }


def test_literal_sources_that_do_not_exist_are_reported(workspace: Path) -> None:
    touch(workspace / "cpu1", "app.c")
    gone = (workspace.parent / "sdk/gone.c").as_posix()
    sources = ["app.c", "lib/missing.c", gone, "src/*.c"]

    source_set = discover_sources(make_config(workspace, project={"sources": sources}))

    assert source_set.missing_sources == (("cpu1", "lib/missing.c"), ("cpu1", gone))


def test_build_output_of_a_project_inside_another_is_neither_built_nor_inactive(
    workspace: Path,
) -> None:
    touch(workspace / "cpu1", "main.c", "lib/Debug/stale.c")
    projects = [
        {"name": "cpu1", "root": str(workspace / "cpu1"), "configurations": [RAM]},
        {
            "name": "lib",
            "root": str(workspace / "cpu1/lib"),
            "configurations": [{"name": "Debug", "core": "c28x"}],
        },
    ]

    source_set = discover_sources(make_config(workspace, projects=projects))

    assert relative_files(source_set, workspace)["cpu1/lib/Debug/stale.c"] is FileRole.GENERATED
    assert relative_jobs(source_set, workspace) == [("CPU1_RAM", "cpu1/main.c", Core.C28X)]
    assert source_set.other_configuration_files == ()


def test_sources_that_only_other_configurations_build_are_listed(workspace: Path) -> None:
    touch(workspace / "cpu1", "main.c", "flash_only.c", "nowhere.c", "flash.h", "flash.asm")
    ram = RAM | {"exclude": ["flash_only.c", "nowhere.c", "flash.h", "flash.asm"]}
    flash = FLASH | {"exclude": ["nowhere.c"]}

    source_set = discover_sources(make_config(workspace, configurations=(ram, flash)))

    assert relative_paths(source_set.other_configuration_files, workspace) == ["cpu1/flash_only.c"]


def test_a_source_that_another_project_builds_is_not_listed(workspace: Path) -> None:
    touch(workspace / "cpu1", "main.c", "shared.c")
    ram = RAM | {"exclude": ["shared.c"]}
    projects = [
        {"name": "cpu1", "root": str(workspace / "cpu1"), "configurations": [ram, FLASH]},
        {"name": "boot", "root": str(workspace / "cpu1"), "configurations": [RAM]},
    ]

    source_set = discover_sources(make_config(workspace, projects=projects))

    assert source_set.other_configuration_files == ()
