import shutil
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from zeroref.config.ccs_import import (
    ImportedConfiguration,
    ImportedProject,
    import_ccs_projects,
)
from zeroref.config.ccs_render import render_config_toml
from zeroref.config.loader import load_config
from zeroref.config.products import InstalledProduct
from zeroref.discovery import SourceSet, discover_sources
from zeroref.errors import CcsImportError
from zeroref.model import Core

FIXTURES = Path(__file__).parents[2] / "fixtures" / "ccs"
SDK = "/opt/ti/c2000/C2000Ware_5_02_00_00"


@pytest.fixture
def ccs(tmp_path: Path) -> Path:
    target = tmp_path / "ccs"
    shutil.copytree(FIXTURES, target)
    return target.resolve()


def write_rendered(projects: Sequence[ImportedProject], workspace: Path) -> Path:
    path = workspace / "zeroref.toml"
    path.write_text(render_config_toml(projects, workspace), encoding="utf-8")
    return path


def jobs_below(source_set: SourceSet, workspace: Path) -> set[tuple[str, str, str, Core]]:
    return {
        (
            job.project,
            job.configuration.name,
            job.main_file.relative_to(workspace).as_posix(),
            job.core,
        )
        for job in source_set.jobs
    }


def imported(
    name: str,
    root: Path,
    *,
    include_dirs: tuple[str, ...] = (),
    defines: tuple[str, ...] = (),
    variables: Mapping[str, str] | None = None,
) -> ImportedProject:
    configuration = ImportedConfiguration(
        name="RAM", core=Core.C28X, include_dirs=include_dirs, defines=defines
    )
    return ImportedProject(
        name=name, root=root, variables=variables or {}, configurations=(configuration,)
    )


def render_data(projects: Sequence[ImportedProject], workspace: Path) -> dict[str, Any]:
    return tomllib.loads(render_config_toml(projects, workspace))


def test_imported_workspace_loads_and_builds_the_ccs_jobs(ccs: Path) -> None:
    workspace = ccs / "workspace"
    projects = import_ccs_projects(
        workspace / "cpu1_app", choose=lambda *_, **__: "CPU1_FLASH"
    ) + import_ccs_projects(workspace / "cm_app")

    source_set = discover_sources(load_config(write_rendered(projects, workspace)))

    assert jobs_below(source_set, workspace) == {
        ("cpu1_app", "CPU1_FLASH", "cpu1_app/main.c", Core.C28X),
        ("cpu1_app", "CPU1_FLASH", "cpu1_app/cla_tasks.cla", Core.CLA),
        ("cpu1_app", "CPU1_FLASH", "cpu1_app/vendor_libs/vendor.c", Core.C28X),
        ("cpu1_app", "CPU1_FLASH", "shared/common/util.c", Core.C28X),
        ("cm_app", "CM_RAM", "cm_app/cm_main.c", Core.CM),
    }
    assert source_set.missing_sources == (
        ("cpu1_app", f"{SDK}/device_support/f2838x/common/source/device.c"),
    )


def test_imported_projectspec_loads_and_builds_the_ccs_jobs(ccs: Path) -> None:
    workspace = ccs / "examples"
    projects = import_ccs_projects(workspace / "blinky/CCS", choose=lambda *_, **__: "CPU1_RAM")

    config = load_config(write_rendered(projects, workspace))

    assert jobs_below(discover_sources(config), workspace) == {
        ("blinky_cpu1", "CPU1_RAM", "device/device.c", Core.C28X),
        ("blinky_cpu1", "CPU1_RAM", "blinky/blinky_cpu1.c", Core.C28X),
        ("blinky_cm", "CM_RAM", "blinky/blinky_cm.c", Core.CM),
    }
    assert config.projects[0].configurations[0].include_dirs == (
        workspace / "blinky/CCS",
        workspace / "device",
        workspace / "driverlib",
        workspace / "driverlib/inc",
        workspace / "blinky/CCS/CPU1_RAM/syscfg",
    )


def test_variables_all_projects_agree_on_go_to_the_workspace_table(tmp_path: Path) -> None:
    first = imported(
        "cpu1",
        tmp_path / "cpu1",
        include_dirs=("${LIB}",),
        variables={"SDK": "/sdk", "LIB": "${SDK}/lib", "UNUSED": "/x"},
    )
    second = imported(
        "cm",
        tmp_path / "cm",
        include_dirs=("${LIB}",),
        variables={"SDK": "/sdk", "LIB": "${SDK}/lib_cm"},
    )

    data = render_data((first, second), tmp_path)

    assert data["variables"] == {"SDK": "/sdk"}
    assert [project["variables"] for project in data["projects"]] == [
        {"LIB": "${SDK}/lib"},
        {"LIB": "${SDK}/lib_cm"},
    ]


def test_variable_some_users_do_not_define_stays_with_its_project(tmp_path: Path) -> None:
    defining = imported(
        "cpu1", tmp_path / "cpu1", include_dirs=("${SDK}",), variables={"SDK": "/a"}
    )
    relying = imported("cm", tmp_path / "cm", include_dirs=("${SDK}",))

    text = render_config_toml((defining, relying), tmp_path)

    data = tomllib.loads(text)
    assert data["variables"] == {}
    assert [project.get("variables") for project in data["projects"]] == [{"SDK": "/a"}, None]
    assert '# SDK = ""' in text


def test_undefined_variables_are_left_for_the_user_to_set(tmp_path: Path) -> None:
    project = imported(
        "cpu1", tmp_path / "cpu1", include_dirs=("${SDK_ROOT}/inc", "${PROJECT_ROOT}")
    )

    text = render_config_toml((project,), tmp_path)

    assert '# SDK_ROOT = ""' in text
    assert "# PROJECT_ROOT" not in text
    assert tomllib.loads(text)["variables"] == {}


def test_installed_products_are_offered_for_an_undefined_install_folder(tmp_path: Path) -> None:
    variable = "COM_TI_C2000WARE_INSTALL_DIR"
    latest = InstalledProduct("C2000WARE", "26.01.00.00", Path("C:/ti/C2000Ware_26_01_00_00"))
    older = InstalledProduct("C2000WARE", "5.02.00.00", Path("C:/ti/c2000/C2000Ware_5_02_00_00"))
    project = replace(
        imported("cpu1", tmp_path / "cpu1", include_dirs=(f"${{{variable}}}/driverlib",)),
        product_candidates={variable: (latest, older)},
    )

    text = render_config_toml((project,), tmp_path)

    assert f'# {variable} = "C:/ti/C2000Ware_26_01_00_00"  # C2000WARE 26.01.00.00' in text
    assert f'# {variable} = "C:/ti/c2000/C2000Ware_5_02_00_00"  # C2000WARE 5.02.00.00' in text
    assert f'# {variable} = ""' not in text
    assert tomllib.loads(text)["variables"] == {}


def test_project_paths_are_relative_to_the_workspace(tmp_path: Path) -> None:
    projects = (imported("top", tmp_path), imported("cpu1", tmp_path / "apps/cpu1"))

    data = render_data(projects, tmp_path)

    assert [project["root"] for project in data["projects"]] == [".", "apps/cpu1"]


def test_text_with_special_characters_survives_rendering(tmp_path: Path) -> None:
    define = 'MESSAGE="a\\b\tŞ"'

    data = render_data((imported("cpu1", tmp_path, defines=(define,)),), tmp_path)

    assert data["projects"][0]["configurations"][0]["defines"] == [define]


def test_project_outside_the_workspace_is_rejected(tmp_path: Path) -> None:
    project = imported("cpu1", tmp_path.parent / "elsewhere")

    with pytest.raises(CcsImportError, match=r"cpu1.*outside"):
        render_config_toml((project,), tmp_path)


def test_two_projects_with_one_name_are_rejected(tmp_path: Path) -> None:
    projects = (imported("app", tmp_path / "a"), imported("app", tmp_path / "b"))

    with pytest.raises(CcsImportError, match="app"):
        render_config_toml(projects, tmp_path)


def test_the_analyzed_configuration_is_written_with_the_others_named(ccs: Path) -> None:
    workspace = ccs / "workspace"
    projects = import_ccs_projects(workspace / "cpu1_app", choose=lambda *_, **__: "CPU1_FLASH")

    text = render_config_toml(projects, workspace)

    assert (
        "# The build configuration to analyze; the project also has: CPU1_RAM\n"
        'configuration = "CPU1_FLASH"\n'
    ) in text
