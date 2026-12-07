import shutil
from pathlib import Path

import pytest

from zeroref.config.ccs_import import (
    ImportedConfiguration,
    ImportedProject,
    configurations_differ,
    import_ccs_projects,
)
from zeroref.config.products import InstalledProduct
from zeroref.errors import CcsImportError
from zeroref.model import Core

FIXTURES = Path(__file__).parents[2] / "fixtures" / "ccs"
SDK = "/opt/ti/c2000/C2000Ware_5_02_00_00"
SETTINGS_MODULE = "org.eclipse.cdt.core.settings"
# The compiler options of the two CPU1 configurations of the blinky projectspec.
RAM_OPTIONS = (
    "--opt_level=off -I${PROJECT_ROOT}/device -I${DLIB_ROOT} "
    "-I${PROJECT_ROOT}/device/driverlib/inc --cla_support=cla2 --define RAM --define=DEBUG "
    "-DCPU1 --diag_warning=225"
)
FLASH_OPTIONS = (
    "--opt_level=off -I${PROJECT_ROOT}/device -I${DLIB_ROOT} --define=_FLASH -DCPU1 "
    "--tmu_support=tmu0"
)


@pytest.fixture
def ccs(tmp_path: Path) -> Path:
    target = tmp_path / "ccs"
    shutil.copytree(FIXTURES, target)
    return target.resolve()


def import_one(path: Path) -> ImportedProject:
    (project,) = import_ccs_projects(path)
    return project


def configurations(project: ImportedProject) -> dict[str, ImportedConfiguration]:
    return {configuration.name: configuration for configuration in project.configurations}


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def has_warning(project: ImportedProject, *parts: str) -> bool:
    return any(all(part in warning for part in parts) for warning in project.warnings)


@pytest.fixture
def cpu1(ccs: Path) -> ImportedProject:
    return import_one(ccs / "workspace/cpu1_app")


@pytest.fixture
def blinky(ccs: Path) -> dict[str, ImportedProject]:
    projects = import_ccs_projects(ccs / "examples/blinky/CCS/blinky.projectspec")
    return {project.name: project for project in projects}


def test_cproject_configurations_are_imported_in_order(ccs: Path, cpu1: ImportedProject) -> None:
    assert cpu1.name == "cpu1_app"
    assert cpu1.root == ccs / "workspace/cpu1_app"
    assert [(item.name, item.core) for item in cpu1.configurations] == [
        ("CPU1_RAM", Core.C28X),
        ("CPU1_FLASH", Core.C28X),
    ]


@pytest.mark.parametrize("entry", ["", ".cproject", ".project"])
def test_project_folder_or_its_files_can_be_given(ccs: Path, entry: str) -> None:
    project = import_one(ccs / "workspace/cpu1_app" / entry)

    assert project.name == "cpu1_app"


def test_include_paths_drop_tool_and_product_paths(cpu1: ImportedProject) -> None:
    assert configurations(cpu1)["CPU1_FLASH"].include_dirs == (
        "${PROJECT_ROOT}",
        "${DLIB_ROOT}",
        "${PROJECT_LOC}/inc",
        "${PROJECT_BUILD_DIR}/syscfg",
    )


def test_product_include_path_is_reported(cpu1: ImportedProject) -> None:
    assert has_warning(cpu1, "${COM_TI_C2000WARE_INCLUDE_PATH}", "include_dirs")


def test_defines_are_unquoted(cpu1: ImportedProject) -> None:
    assert configurations(cpu1)["CPU1_RAM"].defines == ("CPU1", "BOARD_NAME=LAUNCHXL")


def test_configuration_macros_apply_to_their_own_configuration(cpu1: ImportedProject) -> None:
    assert {name: item.defines[-1] for name, item in configurations(cpu1).items()} == {
        "CPU1_RAM": "BOARD_NAME=LAUNCHXL",
        "CPU1_FLASH": "BOARD_NAME=CONTROLCARD",
    }
    assert "BOARD" not in cpu1.variables
    assert not has_warning(cpu1, "BOARD")


def test_architecture_options_become_compiler_options(cpu1: ImportedProject) -> None:
    architecture = (
        "--large_memory_model",
        "--unified_memory",
        "--silicon_version=28",
        "--float_support=fpu64",
        "--cla_support=cla2",
        "--tmu_support=tmu0",
    )

    assert {name: item.compiler_options for name, item in configurations(cpu1).items()} == {
        # Without an ABI option the ELF output format implies EABI.
        "CPU1_RAM": (*architecture, "--abi=eabi"),
        "CPU1_FLASH": (*architecture, "--abi=coffabi"),
    }


def test_arm_toolchain_builds_for_the_cm_core(ccs: Path) -> None:
    project = import_one(ccs / "workspace/cm_app")

    (configuration,) = project.configurations
    assert configuration.core is Core.CM
    assert configuration.compiler_options == (
        "--silicon_version=7M4",
        "--code_state=16",
        "--float_support=none",
        "--little_endian",
        "--abi=eabi",
    )
    assert configuration.include_dirs == (
        "${PROJECT_ROOT}",
        "${C2000WARE_ROOT}/driverlib/f2838x/driverlib_cm",
    )


def test_products_are_reported(ccs: Path) -> None:
    project = import_one(ccs / "workspace/cm_app")

    assert has_warning(project, "CCS products (sysconfig, C2000WARE)")


def test_linked_resources_become_sources(cpu1: ImportedProject) -> None:
    assert cpu1.sources == (
        "**",
        "${C2000WARE_ROOT}/device_support/f2838x/common/source/device.c",
        "${PROJECT_LOC}/../shared/common/**",
    )


def test_excluded_resources_follow_links_and_folders(cpu1: ImportedProject) -> None:
    assert {name: item.exclude for name, item in configurations(cpu1).items()} == {
        "CPU1_RAM": (
            "2838x_FLASH_lnk_cpu1.cmd",
            "${C2000WARE_ROOT}/device_support/f2838x/common/source/device.c",
            "vendor_libs/**",
        ),
        "CPU1_FLASH": (
            "2838x_RAM_lnk_cpu1.cmd",
            "${PROJECT_LOC}/../shared/common/test_hooks.c",
        ),
    }


def test_macro_using_a_configuration_macro_belongs_to_each_configuration(ccs: Path) -> None:
    cproject = ccs / "workspace/cpu1_app/.cproject"
    macro = '<stringMacro name="CLB_DEBUG" type="VALUE_TEXT" value="1"/>'
    label = '<stringMacro name="LABEL" type="VALUE_TEXT" value="board_${BOARD}"/>'
    edit(cproject, macro, macro + label)
    edit(cproject, "BOARD_NAME=${BOARD}", "BOARD_NAME=${LABEL}")

    project = import_one(ccs / "workspace/cpu1_app")

    assert {name: item.defines[-1] for name, item in configurations(project).items()} == {
        "CPU1_RAM": "BOARD_NAME=board_LAUNCHXL",
        "CPU1_FLASH": "BOARD_NAME=board_CONTROLCARD",
    }
    assert "LABEL" not in project.variables


def test_project_and_build_variables_are_imported(cpu1: ImportedProject) -> None:
    assert dict(cpu1.variables) == {
        "C2000WARE_ROOT": SDK,
        "DLIB_ROOT": "${C2000WARE_ROOT}/driverlib/f2838x/driverlib",
        "SYSCONFIG_ROOT": "${CCS_INSTALL_ROOT}/utils/sysconfig",
        "CLB_DEBUG": "1",
    }


def test_variable_pointing_to_a_missing_folder_is_reported(cpu1: ImportedProject) -> None:
    assert has_warning(cpu1, "C2000WARE_ROOT", SDK, "does not exist")
    assert not has_warning(cpu1, "SYSCONFIG_ROOT")


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        ("file:/C:/ti/c2000", "C:/ti/c2000"),
        ("file://fileserver/ti/c2000", "//fileserver/ti/c2000"),
        ("file:/opt/My%20SDK", "/opt/My SDK"),
        ("PARENT-2-PROJECT_LOC/sdk", "${PROJECT_LOC}/../../sdk"),
        ("WORKSPACE_LOC/libs", "${WORKSPACE_LOC}/libs"),
        ("$%7BSDK_ROOT%7D/x", "${SDK_ROOT}/x"),
        ("my-sdk/x", "my-sdk/x"),
        ("$%7Bworkspace_loc:/${ProjName}/inc%7D", "${PROJECT_LOC}/inc"),
        ("$%7Benv_var:SDK_HOME%7D/x", "${SDK_HOME}/x"),
        ("$%7BBuildDirectory%7D/gen", "${PROJECT_BUILD_DIR}/gen"),
        ("$%7BPARENT-2-PROJECT_LOC%7D/sdk", "${PROJECT_LOC}/../../sdk"),
    ],
)
def test_eclipse_locations_are_decoded(ccs: Path, location: str, expected: str) -> None:
    project_file = ccs / "workspace/cpu1_app/.project"
    entry = f"<variable><name>EXTRA</name><value>{location}</value></variable>"
    edit(project_file, "</variableList>", entry + "</variableList>")

    project = import_one(project_file)

    assert project.variables["EXTRA"] == expected


def test_absolute_link_location_is_a_source(ccs: Path) -> None:
    project_file = ccs / "workspace/cpu1_app/.project"
    link = "<link><name>ext.c</name><type>1</type><location>D:\\libs\\ext.c</location></link>"
    edit(project_file, "</linkedResources>", link + "</linkedResources>")

    project = import_one(project_file)

    assert project.sources[-1] == "D:/libs/ext.c"


def test_include_path_of_another_project_is_reported(ccs: Path) -> None:
    edit(ccs / "workspace/cpu1_app/.cproject", "${ProjName}/inc", "common_lib/inc")

    project = import_one(ccs / "workspace/cpu1_app")

    assert (
        configurations(project)["CPU1_RAM"].include_dirs[-1] == "${PROJECT_LOC}/../common_lib/inc"
    )
    assert has_warning(project, "common_lib")


def test_parent_reference_in_an_include_path_goes_up_from_its_variable(ccs: Path) -> None:
    edit(ccs / "workspace/cpu1_app/.cproject", "${DLIB_ROOT}", "${PARENT-1-PROJECT_LOC}/common/inc")

    project = import_one(ccs / "workspace/cpu1_app")

    assert "${PROJECT_LOC}/../common/inc" in configurations(project)["CPU1_RAM"].include_dirs
    assert not has_warning(project, "PARENT")


def test_unsupported_eclipse_variable_is_skipped(ccs: Path) -> None:
    edit(ccs / "workspace/cpu1_app/.cproject", "${DLIB_ROOT}", "${resource_loc:/lib/inc}")

    project = import_one(ccs / "workspace/cpu1_app")

    assert "${DLIB_ROOT}" not in configurations(project)["CPU1_RAM"].include_dirs
    assert has_warning(project, "${resource_loc:/lib/inc}")


def test_projectspec_projects_and_cores(blinky: dict[str, ImportedProject], ccs: Path) -> None:
    assert {name: project.root for name, project in blinky.items()} == {
        "blinky_cpu1": ccs / "examples/blinky/CCS",
        "blinky_cm": ccs / "examples/blinky/CCS",
    }
    assert [item.core for item in blinky["blinky_cm"].configurations] == [Core.CM]


@pytest.mark.parametrize("device", ["Generic CortexM4 Device", "Cortex-M4.TMS320F28388D"])
def test_cortex_m_device_spellings_build_for_the_cm_core(ccs: Path, device: str) -> None:
    spec = ccs / "examples/blinky/CCS/blinky.projectspec"
    edit(spec, 'device="Cortex M.TMS320F28388D"', f'device="{device}"')

    projects = {project.name: project for project in import_ccs_projects(spec)}

    assert [item.core for item in projects["blinky_cm"].configurations] == [Core.CM]


def test_projectspec_sources_are_the_listed_files(blinky: dict[str, ImportedProject]) -> None:
    assert blinky["blinky_cpu1"].sources == (
        "../../device/device.h",
        "../../device/device.c",
        "../../device/pinmux.h",
        "../../cmd/ram.cmd",
        "../../cmd/flash.cmd",
        "../../driverlib/**",
        "../blinky_cpu1.c",
        "local.h",
    )


def test_projectspec_include_dirs_point_to_original_folders(
    blinky: dict[str, ImportedProject],
) -> None:
    assert configurations(blinky["blinky_cpu1"])["CPU1_RAM"].include_dirs == (
        "${PROJECT_ROOT}",
        "${PROJECT_ROOT}/../../device",
        "${DLIB_ROOT}",
        "${PROJECT_ROOT}/../../driverlib/inc",
        "${PROJECT_BUILD_DIR}/syscfg",
    )


def test_projectspec_options_merge_project_and_configuration(
    blinky: dict[str, ImportedProject],
) -> None:
    ram = configurations(blinky["blinky_cpu1"])["CPU1_RAM"]

    assert ram.defines == ("RAM", "DEBUG", "CPU1")
    assert ram.compiler_options == (
        "--silicon_version=28",
        "--large_memory_model",
        "--unified_memory",
        "--float_support=fpu64",
        "--cla_support=cla2",
        "--abi=eabi",
    )


def test_projectspec_arm_options_are_normalized(blinky: dict[str, ImportedProject]) -> None:
    (configuration,) = blinky["blinky_cm"].configurations

    assert configuration.compiler_options == (
        "--float_support=none",
        "--silicon_version=7M4",
        "--little_endian",
    )


def test_projectspec_files_limited_to_configurations_are_excluded_elsewhere(
    blinky: dict[str, ImportedProject],
) -> None:
    assert {name: item.exclude for name, item in configurations(blinky["blinky_cpu1"]).items()} == {
        "CPU1_RAM": ("../../cmd/flash.cmd", "../../driverlib/**"),
        "CPU1_FLASH": ("../../cmd/ram.cmd", "../../driverlib/**"),
    }


def test_projectspec_variables_are_relative_to_the_spec(
    blinky: dict[str, ImportedProject],
) -> None:
    assert dict(blinky["blinky_cpu1"].variables) == {
        "DLIB_ROOT": "${PROJECT_LOC}/../../driverlib",
        "EXAMPLES_ROOT": "${PROJECT_LOC}/../..",
        "SDK_ROOT": "${COM_TI_C2000WARE_INSTALL_DIR}",
        "GENERATE_DIAGRAM": "0",
    }


def test_projectspec_sysconfig_output_points_to_the_created_project(
    blinky: dict[str, ImportedProject],
) -> None:
    # CCS generates SysConfig output in the project it creates, not next to the projectspec.
    assert has_warning(
        blinky["blinky_cpu1"], "SysConfig", "CPU1_RAM, CPU1_FLASH", "import that project"
    )
    assert not has_warning(blinky["blinky_cm"], "SysConfig")


def test_missing_sysconfig_output_of_a_ccs_project_is_reported(ccs: Path) -> None:
    shutil.rmtree(ccs / "workspace/cpu1_app/CPU1_FLASH")

    project = import_one(ccs / "workspace/cpu1_app")

    assert has_warning(project, "SysConfig", "CPU1_FLASH", "build the project in CCS")


@pytest.mark.parametrize(("chosen", "warned"), [("CPU1_FLASH", True), ("CPU1_RAM", False)])
def test_only_the_analyzed_configuration_needs_sysconfig_output(
    ccs: Path, chosen: str, *, warned: bool
) -> None:
    shutil.rmtree(ccs / "workspace/cpu1_app/CPU1_FLASH")

    (project,) = import_ccs_projects(ccs / "workspace/cpu1_app", choose=lambda *_, **__: chosen)

    assert has_warning(project, "SysConfig", "CPU1_FLASH") is warned


def test_the_chooser_picks_among_configurations_that_differ(ccs: Path) -> None:
    asked: list[tuple[str, tuple[str, ...], bool]] = []

    def choose(project: str, names: tuple[str, ...], *, alike: bool) -> str:
        asked.append((project, names, alike))
        return "CPU1_FLASH"

    projects = import_ccs_projects(ccs / "workspace/cpu1_app", choose=choose)
    single = import_ccs_projects(ccs / "workspace/cm_app", choose=choose)

    assert [project.configuration for project in (*projects, *single)] == ["CPU1_FLASH", None]
    assert asked == [("cpu1_app", ("CPU1_RAM", "CPU1_FLASH"), False)]


@pytest.fixture
def alike_blinky(ccs: Path) -> Path:
    """The blinky projectspec with CPU1 configurations that build alike."""
    spec = ccs / "examples/blinky/CCS/blinky.projectspec"
    edit(spec, FLASH_OPTIONS, RAM_OPTIONS)
    edit(
        spec,
        'applicableConfigurations="CPU1_RAM"',
        'applicableConfigurations="CPU1_RAM,CPU1_FLASH"',
    )
    edit(spec, 'applicableConfigurations="CPU1_FLASH,CPU1_EXTRA"', 'applicableConfigurations=""')
    return spec


def analyzed_cpu1(spec: Path, chosen: str | None) -> str | None:
    asked: list[bool] = []

    def choose(_project: str, _names: tuple[str, ...], *, alike: bool) -> str | None:
        asked.append(alike)
        return chosen

    projects = {project.name: project for project in import_ccs_projects(spec, choose=choose)}
    assert asked == [True]
    return projects["blinky_cpu1"].configuration


def test_the_first_of_configurations_that_build_alike_is_analyzed(alike_blinky: Path) -> None:
    assert analyzed_cpu1(alike_blinky, None) == "CPU1_RAM"


def test_a_configuration_named_among_ones_alike_is_analyzed(alike_blinky: Path) -> None:
    assert analyzed_cpu1(alike_blinky, "CPU1_FLASH") == "CPU1_FLASH"


def test_of_configurations_alike_the_first_with_sysconfig_output_is_analyzed(
    alike_blinky: Path,
) -> None:
    (alike_blinky.parent / "CPU1_FLASH/syscfg").mkdir(parents=True)

    assert analyzed_cpu1(alike_blinky, None) == "CPU1_FLASH"


def test_without_a_chooser_configurations_that_differ_stay_unchosen(cpu1: ImportedProject) -> None:
    assert cpu1.configuration is None


def configuration(
    name: str, *include_dirs: str, defines: tuple[str, ...] = ()
) -> ImportedConfiguration:
    return ImportedConfiguration(name, Core.C28X, include_dirs=include_dirs, defines=defines)


def test_configurations_alike_but_for_their_build_folders_do_not_differ() -> None:
    ram = configuration("CPU1_RAM", "${PROJECT_ROOT}/CPU1_RAM/syscfg", "${PROJECT_BUILD_DIR}/gen")
    flash = configuration(
        "CPU1_FLASH", "${PROJECT_ROOT}/CPU1_FLASH/syscfg", "${PROJECT_BUILD_DIR}/gen"
    )

    assert not configurations_differ((ram, flash))


def test_build_folders_written_with_backslashes_are_alike() -> None:
    def with_option(name: str) -> ImportedConfiguration:
        option = f"--include_path=${{PROJECT_ROOT}}\\{name}\\syscfg"
        return ImportedConfiguration(name, Core.C28X, compiler_options=(option,))

    assert not configurations_differ((with_option("CPU1_RAM"), with_option("CPU1_FLASH")))


@pytest.mark.parametrize(
    ("ram", "flash"),
    [
        (configuration("CPU1_RAM"), configuration("CPU1_FLASH", defines=("_FLASH",))),
        (
            configuration("CPU1_RAM", "${PROJECT_ROOT}/CPU1_RAM_OLD/syscfg"),
            configuration("CPU1_FLASH", "${PROJECT_ROOT}/CPU1_FLASH_OLD/syscfg"),
        ),
        (configuration("CPU1_RAM"), ImportedConfiguration("CPU1_FLASH", Core.CLA)),
    ],
    ids=["defines", "folders that only start like the build folders", "core"],
)
def test_configurations_that_build_differently_differ(
    ram: ImportedConfiguration, flash: ImportedConfiguration
) -> None:
    assert configurations_differ((ram, flash))


def test_two_files_with_one_name_in_one_folder_are_reported(ccs: Path) -> None:
    (ccs / "examples/alt").mkdir()
    (ccs / "examples/alt/device.h").write_text("int alt;\n", encoding="utf-8")
    spec = ccs / "examples/blinky/CCS/blinky.projectspec"
    anchor = '<file action="copy" path="../../device/device.c" targetDirectory="device" />'
    second = '\n    <file action="copy" path="../../alt/device.h" targetDirectory="device" />'
    edit(spec, anchor, anchor + second)

    projects = {project.name: project for project in import_ccs_projects(spec)}

    assert has_warning(
        projects["blinky_cpu1"], "device.h", "../../device/device.h", "../../alt/device.h"
    )


def test_folder_with_a_projectspec_is_imported(ccs: Path) -> None:
    projects = import_ccs_projects(ccs / "examples/blinky/CCS")

    assert [project.name for project in projects] == ["blinky_cpu1", "blinky_cm"]


def test_entity_expansion_is_rejected(ccs: Path) -> None:
    with pytest.raises(CcsImportError, match=r"entities\.projectspec"):
        import_ccs_projects(ccs / "unsafe/entities.projectspec")


def test_malformed_xml_is_reported_with_its_file(ccs: Path) -> None:
    (ccs / "workspace/cpu1_app/.cproject").write_text("<cproject>", encoding="utf-8")

    with pytest.raises(CcsImportError, match=r"\.cproject.*invalid XML"):
        import_ccs_projects(ccs / "workspace/cpu1_app")


def test_missing_path_is_reported(ccs: Path) -> None:
    with pytest.raises(CcsImportError, match="not found"):
        import_ccs_projects(ccs / "nothing-here")


def test_folder_without_a_ccs_project_is_reported(ccs: Path) -> None:
    with pytest.raises(CcsImportError, match="no CCS project"):
        import_ccs_projects(ccs / "workspace/shared")


def test_unsupported_toolchain_is_reported(ccs: Path) -> None:
    edit(ccs / "workspace/cm_app/.cproject", "TMS470_20.2.exe.DebugToolchain", "MSP430.exe.X")

    with pytest.raises(CcsImportError, match=r"CM_RAM.*toolchain"):
        import_ccs_projects(ccs / "workspace/cm_app")


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("", "no project"),
        ('<project device="x"><configuration name="A"/></project>', "has no name"),
        ('<project name="lonely" device="x"/>', "lonely has no build configuration"),
    ],
)
def test_incomplete_projectspec_is_reported(tmp_path: Path, body: str, message: str) -> None:
    spec = tmp_path / "broken.projectspec"
    spec.write_text(f"<projectSpec>{body}</projectSpec>", encoding="utf-8")

    with pytest.raises(CcsImportError, match=message):
        import_ccs_projects(spec)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("", "no build configuration"),
        (
            f'<storageModule moduleId="{SETTINGS_MODULE}"><cconfiguration/></storageModule>',
            "incomplete",
        ),
    ],
)
def test_incomplete_cproject_is_reported(tmp_path: Path, body: str, message: str) -> None:
    (tmp_path / ".cproject").write_text(f"<cproject>{body}</cproject>", encoding="utf-8")

    with pytest.raises(CcsImportError, match=message):
        import_ccs_projects(tmp_path)


def test_file_that_is_not_a_ccs_project_is_reported(ccs: Path) -> None:
    with pytest.raises(CcsImportError, match=r"main\.c is not"):
        import_ccs_projects(ccs / "workspace/cpu1_app/main.c")


def test_unreadable_projectspec_is_reported(tmp_path: Path) -> None:
    (tmp_path / "folder.projectspec").mkdir()

    with pytest.raises(CcsImportError, match="cannot read"):
        import_ccs_projects(tmp_path)


def test_project_without_project_file_is_named_after_its_folder(ccs: Path) -> None:
    folder = ccs / "workspace/renamed"
    shutil.copytree(ccs / "workspace/cpu1_app", folder)
    (folder / ".project").unlink()

    project = import_one(folder)

    assert (project.name, project.sources) == ("renamed", ("**",))


def test_link_without_a_location_is_ignored(cpu1: ImportedProject, ccs: Path) -> None:
    project_file = ccs / "workspace/cpu1_app/.project"
    edit(
        project_file,
        "</linkedResources>",
        "<link><name>lost.c</name><type>1</type></link></linkedResources>",
    )

    assert import_one(project_file).sources == cpu1.sources


def test_variable_with_an_unusable_name_is_skipped(ccs: Path) -> None:
    project_file = ccs / "workspace/cpu1_app/.project"
    entry = "<variable><name>my.var</name><value>/x</value></variable>"
    edit(project_file, "</variableList>", entry + "</variableList>")

    project = import_one(project_file)

    assert "my.var" not in project.variables
    assert has_warning(project, "my.var")


def test_variable_with_an_unresolvable_value_is_skipped(ccs: Path) -> None:
    project_file = ccs / "workspace/cpu1_app/.project"
    entry = "<variable><name>EXTRA</name><value>$%7Bresource_loc:/x%7D</value></variable>"
    edit(project_file, "</variableList>", entry + "</variableList>")

    project = import_one(project_file)

    assert "EXTRA" not in project.variables
    assert has_warning(project, "EXTRA", "${resource_loc:/x}")


def test_project_variable_and_macro_with_two_values_are_reported(ccs: Path) -> None:
    project_file = ccs / "workspace/cpu1_app/.project"
    entry = "<variable><name>CLB_DEBUG</name><value>0</value></variable>"
    edit(project_file, "</variableList>", entry + "</variableList>")

    project = import_one(project_file)

    assert project.variables["CLB_DEBUG"] == "0"
    assert has_warning(project, "CLB_DEBUG", "0", "1")


def test_option_values_from_another_compiler_version_are_read(ccs: Path) -> None:
    edit(
        ccs / "workspace/cpu1_app/.cproject",
        'value="com.ti.ccstudio.buildDefinitions.C2000_22.6.compilerID.FLOAT_SUPPORT.fpu64"',
        'value="com.ti.ccstudio.buildDefinitions.C2000_18.12.compilerID.FLOAT_SUPPORT.fpu32"',
    )

    project = import_one(ccs / "workspace/cpu1_app")

    assert "--float_support=fpu32" in configurations(project)["CPU1_RAM"].compiler_options


def test_escaped_quotes_in_projectspec_defines_are_kept(tmp_path: Path) -> None:
    spec = tmp_path / "quotes.projectspec"
    options = '--define=FW_VERSION=\\"1.2\\" -IC:\\ti\\inc -I\\\\server\\inc'
    spec.write_text(
        f'<projectSpec><project name="p" device="x">'
        f"<configuration name=\"A\" compilerBuildOptions='{options}'/></project></projectSpec>",
        encoding="utf-8",
    )

    (configuration,) = import_one(spec).configurations

    assert configuration.defines == ('FW_VERSION="1.2"',)
    assert configuration.include_dirs[-2:] == ("C:/ti/inc", "//server/inc")


def test_relative_projectspec_include_follows_placement(ccs: Path) -> None:
    spec = ccs / "examples/blinky/CCS/blinky.projectspec"
    edit(spec, "-I${PROJECT_ROOT}/device --define=DEBUG", "-I../device --define=DEBUG")

    projects = {project.name: project for project in import_ccs_projects(spec)}

    (configuration,) = projects["blinky_cm"].configurations
    assert configuration.include_dirs[1:] == ("${PROJECT_ROOT}/../../device", "${DLIB_ROOT}/inc")


def test_unbalanced_quote_in_options_still_imports(tmp_path: Path) -> None:
    spec = tmp_path / "quote.projectspec"
    options = '--define="BROKEN -DCPU1'
    spec.write_text(
        f'<projectSpec><project name="p" device="x">'
        f"<configuration name=\"A\" compilerBuildOptions='{options}'/></project></projectSpec>",
        encoding="utf-8",
    )

    (configuration,) = import_one(spec).configurations

    assert "CPU1" in configuration.defines


def test_header_folder_from_a_variable_stays_a_variable(blinky: dict[str, ImportedProject]) -> None:
    (configuration,) = blinky["blinky_cm"].configurations

    assert configuration.include_dirs == (
        "${PROJECT_ROOT}",
        "${PROJECT_ROOT}/../../device",
        "${DLIB_ROOT}/inc",
    )


def test_relative_include_path_is_relative_to_the_build_folder(ccs: Path) -> None:
    # CCS runs the compiler in the configuration's build folder.
    edit(ccs / "workspace/cpu1_app/.cproject", "${DLIB_ROOT}", "../inc")

    project = import_one(ccs / "workspace/cpu1_app")

    assert configurations(project)["CPU1_RAM"].include_dirs[1] == "${PROJECT_ROOT}/inc"


INSTALL_DIR = "COM_TI_C2000WARE_INSTALL_DIR"


def installed(root: Path, version: str, folder: str = "") -> InstalledProduct:
    path = root / (folder or f"C2000Ware_{version.replace('.', '_')}")
    path.mkdir(parents=True)
    return InstalledProduct("C2000WARE", version, path)


@pytest.fixture
def sdk_project(ccs: Path) -> Path:
    """cpu1_app built with C2000Ware 5.02 from the folder CCS found it in."""
    project = ccs / "workspace/cpu1_app"
    edit(
        project / ".project",
        "file:/opt/ti/c2000/C2000Ware_5_02_00_00",
        "$%7BCOM_TI_C2000WARE_INSTALL_DIR%7D",
    )
    edit(project / ".cproject", 'value="PRODUCTS="', 'value="PRODUCTS=C2000WARE:5.2.0.00;"')
    return project


def test_installed_product_gives_its_install_folder(sdk_project: Path, tmp_path: Path) -> None:
    product = installed(tmp_path / "ti", "5.02.00.00")

    (project,) = import_ccs_projects(sdk_project, installed=[product])

    assert project.variables[INSTALL_DIR] == product.root.as_posix()
    assert project.variables["C2000WARE_ROOT"] == f"${{{INSTALL_DIR}}}"


def test_include_path_and_symbols_of_an_installed_product_add_nothing(
    sdk_project: Path, tmp_path: Path
) -> None:
    product = installed(tmp_path / "ti", "5.02.00.00")

    (project,) = import_ccs_projects(sdk_project, installed=[product])

    assert (
        "${COM_TI_C2000WARE_INCLUDE_PATH}" not in configurations(project)["CPU1_RAM"].include_dirs
    )
    assert project.warnings == ()
    assert project.product_candidates == {}


def test_product_of_another_version_is_offered_but_not_used(
    sdk_project: Path, tmp_path: Path
) -> None:
    product = installed(tmp_path / "ti", "26.01.00.00")

    (project,) = import_ccs_projects(sdk_project, installed=[product])

    assert INSTALL_DIR not in project.variables
    assert project.product_candidates == {INSTALL_DIR: (product,)}
    assert has_warning(project, "C2000WARE 5.2.0.00", "26.01.00.00", INSTALL_DIR, "--product-root")
    assert not has_warning(project, "CCS products")
    assert has_warning(project, "${COM_TI_C2000WARE_INCLUDE_PATH}")


def test_product_installed_twice_is_not_chosen_between(sdk_project: Path, tmp_path: Path) -> None:
    first = installed(tmp_path / "ti", "5.02.00.00")
    second = installed(tmp_path / "other", "5.2", folder="c2000/C2000Ware_5_02_00_00")

    (project,) = import_ccs_projects(sdk_project, installed=[first, second])

    assert INSTALL_DIR not in project.variables
    assert project.product_candidates == {INSTALL_DIR: (first, second)}
    assert has_warning(project, "more than one folder", first.root.as_posix(), INSTALL_DIR)


def test_configurations_with_two_versions_of_a_product_get_neither(
    sdk_project: Path, tmp_path: Path
) -> None:
    cproject = sdk_project / ".cproject"
    text = cproject.read_text(encoding="utf-8")
    second = text.index('value="PRODUCTS=C2000WARE:5.2.0.00;"', text.index("CPU1_FLASH"))
    cproject.write_text(
        text[:second] + text[second:].replace("5.2.0.00", "5.4.0.00", 1), encoding="utf-8"
    )
    older = installed(tmp_path, "5.02.00.00")
    newer = installed(tmp_path, "5.04.00.00")

    (project,) = import_ccs_projects(sdk_project, installed=[older, newer])

    assert INSTALL_DIR not in project.variables
    assert project.product_candidates == {INSTALL_DIR: (older, newer)}
    assert has_warning(project, "different versions", "5.2.0.00", "5.4.0.00", INSTALL_DIR)


def test_product_that_is_not_installed_is_reported(sdk_project: Path) -> None:
    (project,) = import_ccs_projects(sdk_project)

    assert project.product_candidates == {}
    assert has_warning(project, "C2000WARE 5.2.0.00", "not found", INSTALL_DIR, "--product-root")


def test_install_folder_the_project_gives_is_kept(sdk_project: Path, tmp_path: Path) -> None:
    own = f"<variable><name>{INSTALL_DIR}</name><value>file:/opt/sdk</value></variable>"
    edit(sdk_project / ".project", "</variableList>", own + "</variableList>")

    (project,) = import_ccs_projects(sdk_project, installed=[installed(tmp_path, "5.02.00.00")])

    assert project.variables[INSTALL_DIR] == "/opt/sdk"
    assert not has_warning(project, "--product-root")


def test_install_folder_nothing_uses_is_left_out(ccs: Path, tmp_path: Path) -> None:
    product = installed(tmp_path, "5.02.00.00")

    (project,) = import_ccs_projects(ccs / "workspace/cm_app", installed=[product])

    assert INSTALL_DIR not in project.variables
    assert has_warning(project, "CCS products (sysconfig)")
    assert not has_warning(project, "CCS product C2000WARE")


def test_projectspec_product_without_a_version_takes_the_one_installed(
    ccs: Path, tmp_path: Path
) -> None:
    spec = ccs / "examples/blinky/CCS/blinky.projectspec"
    edit(spec, "-I${DLIB_ROOT}", "-I${SDK_ROOT}/driverlib")
    product = installed(tmp_path, "26.01.00.00")

    projects = import_ccs_projects(spec, installed=[product])

    assert projects[0].variables[INSTALL_DIR] == product.root.as_posix()
    assert "${SDK_ROOT}/driverlib" in configurations(projects[0])["CPU1_RAM"].include_dirs


def test_product_listed_twice_is_required_once(ccs: Path, tmp_path: Path) -> None:
    spec = ccs / "examples/blinky/CCS/blinky.projectspec"
    edit(spec, 'products="sysconfig;C2000WARE"', 'products="C2000WARE;sysconfig;C2000WARE"')
    edit(spec, "-I${DLIB_ROOT}", "-I${SDK_ROOT}/driverlib")
    product = installed(tmp_path, "26.01.00.00")

    projects = import_ccs_projects(spec, installed=[product])

    assert projects[0].variables[INSTALL_DIR] == product.root.as_posix()
