from pathlib import Path

import pytest

from zeroref.config.loader import load_config
from zeroref.errors import ConfigError
from zeroref.globs import compile_glob, escape_glob
from zeroref.model import Core, Language, RuleId

PROJECT_HEADER = """\
schema_version = 1

[[projects]]
name = "cpu1"
root = "cpu1"
"""

CONFIGURATION = """
[[projects.configurations]]
name = "CPU1_RAM"
core = "c28x"
"""

MINIMAL = PROJECT_HEADER + CONFIGURATION


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    (tmp_path / "cpu1").mkdir()
    return tmp_path.resolve()


def write_config(workspace: Path, text: str) -> Path:
    path = workspace / "zeroref.toml"
    path.write_text(text, encoding="utf-8")
    return path


def load_error(workspace: Path, text: str) -> str:
    with pytest.raises(ConfigError) as caught:
        load_config(write_config(workspace, text))
    return caught.value.message


def test_minimal_config_resolves_roots(workspace: Path) -> None:
    config = load_config(write_config(workspace, MINIMAL))

    assert config.root == workspace
    assert config.projects[0].root == workspace / "cpu1"
    assert config.projects[0].configurations[0].core is Core.C28X


def test_defaults_are_applied(workspace: Path) -> None:
    config = load_config(write_config(workspace, MINIMAL))

    configuration = config.projects[0].configurations[0]
    assert config.general.language is Language.EN
    assert config.general.fallback_encoding == "cp1254"
    assert config.general.jobs == 0
    assert config.keep.names == ("rsvd*", "reserved*")
    assert config.entry_points == ("main", "c_int00", "_c_int00", "_system_pre_init", "code_start")
    assert config.vendor == ("**/device_support/**", "**/driverlib/**")
    assert config.projects[0].sources == ("**",)
    assert configuration.std == "gnu99"
    assert configuration.target is None
    assert config.rules == {}
    assert config.baseline is None


@pytest.mark.parametrize(
    ("text", "expected_location"),
    [
        (MINIMAL + "nmae = 'x'\n", "projects[0].configurations[0].nmae"),
        (
            MINIMAL + CONFIGURATION.replace("CPU1_RAM", "CPU1_FLASH").replace("c28x", "arm"),
            "projects[0].configurations[1].core",
        ),
        ("verbose = true\n" + MINIMAL, "verbose"),
        (MINIMAL + "[rules]\nunused-membr = false\n", "rules.unused-membr"),
        (MINIMAL + "[general]\njobs = -1\n", "general.jobs"),
        (MINIMAL + "[general]\nfallback_encoding = 'no-such-codec'\n", "general.fallback_encoding"),
        ("vendor = ['src//x']\n" + MINIMAL, "vendor[0]"),
        (MINIMAL + "[keep]\nnames = ['rsvd[']\n", "keep.names[0]"),
        (PROJECT_HEADER, "projects[0].configurations"),
    ],
)
def test_invalid_field_is_reported_with_its_location(
    workspace: Path, text: str, expected_location: str
) -> None:
    message = load_error(workspace, text)

    assert f"  {expected_location}: " in message


@pytest.mark.parametrize("version_line", ["", "schema_version = 2\n"])
def test_unsupported_or_missing_schema_version_is_rejected(
    workspace: Path, version_line: str
) -> None:
    text = MINIMAL.replace("schema_version = 1\n", version_line)

    message = load_error(workspace, text)

    assert "schema_version" in message


def test_duplicate_project_names_are_rejected(workspace: Path) -> None:
    message = load_error(workspace, MINIMAL + MINIMAL.replace("schema_version = 1\n", ""))

    assert "duplicate project name 'cpu1'" in message


def test_duplicate_configuration_names_are_rejected(workspace: Path) -> None:
    message = load_error(workspace, MINIMAL + CONFIGURATION)

    assert "duplicate configuration name 'CPU1_RAM'" in message


def test_all_unresolved_variables_are_listed(workspace: Path) -> None:
    text = MINIMAL + "include_dirs = ['${C2000WARE_ROOT}/driverlib', '${DCL_ROOT}/include']\n"

    message = load_error(workspace, text)

    assert "C2000WARE_ROOT (projects[0].configurations[0].include_dirs[0])" in message
    assert "DCL_ROOT (projects[0].configurations[0].include_dirs[1])" in message


def test_variables_table_takes_precedence_over_environment(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SDK_ROOT", (workspace / "from-env").as_posix())
    text = (
        MINIMAL
        + "include_dirs = ['${SDK_ROOT}/inc']\n"
        + f"[variables]\nSDK_ROOT = '{(workspace / 'from-table').as_posix()}'\n"
    )

    config = load_config(write_config(workspace, text))

    assert config.projects[0].configurations[0].include_dirs == (workspace / "from-table/inc",)


def test_environment_variable_is_used_when_not_in_table(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SDK_ROOT", (workspace / "from-env").as_posix())
    text = MINIMAL + "include_dirs = ['${SDK_ROOT}/inc']\n"

    config = load_config(write_config(workspace, text))

    assert config.projects[0].configurations[0].include_dirs == (workspace / "from-env/inc",)


def test_variables_can_reference_other_variables(workspace: Path) -> None:
    sdk = (workspace / "sdk").as_posix()
    text = (
        MINIMAL
        + "include_dirs = ['${DLIB}']\n"
        + f"[variables]\nSDK = '{sdk}'\nDLIB = '${{SDK}}/driverlib'\n"
    )

    config = load_config(write_config(workspace, text))

    assert config.projects[0].configurations[0].include_dirs == (workspace / "sdk/driverlib",)


def test_variable_cycle_is_reported(workspace: Path) -> None:
    text = MINIMAL + "include_dirs = ['${A}']\n" + "[variables]\nA = '${B}'\nB = '${A}'\n"

    message = load_error(workspace, text)

    assert "cycle" in message


def test_project_builtin_variables_are_resolved(workspace: Path) -> None:
    text = MINIMAL + "include_dirs = ['${PROJECT_ROOT}/device', '${PROJECT_BUILD_DIR}/syscfg']\n"

    config = load_config(write_config(workspace, text))

    assert config.projects[0].configurations[0].include_dirs == (
        workspace / "cpu1/device",
        workspace / "cpu1/CPU1_RAM/syscfg",
    )


def test_relative_paths_resolve_against_config_directory(
    workspace: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path_factory.mktemp("elsewhere"))
    text = MINIMAL + "include_dirs = ['common/include']\n"

    config = load_config(write_config(workspace, text))

    assert config.projects[0].configurations[0].include_dirs == (workspace / "common/include",)


def test_absolute_source_pattern_is_expanded_and_kept_absolute(workspace: Path) -> None:
    sdk = (workspace / "sdk").as_posix()
    text = MINIMAL.replace(
        'root = "cpu1"\n', f"root = 'cpu1'\nsources = ['src/**', '{sdk}/device/*.c']\n"
    )

    config = load_config(write_config(workspace, text))

    assert config.projects[0].sources == ("src/**", f"{sdk}/device/*.c")


def test_invalid_source_pattern_is_reported_with_its_location(workspace: Path) -> None:
    text = MINIMAL.replace('root = "cpu1"\n', "root = 'cpu1'\nsources = ['src/']\n")

    message = load_error(workspace, text)

    assert "projects[0].sources[0]" in message


def test_missing_project_root_directory_is_rejected(workspace: Path) -> None:
    message = load_error(workspace, MINIMAL.replace('root = "cpu1"', 'root = "cpu9"'))

    assert "projects[0].root" in message


def test_invalid_toml_reports_its_location(workspace: Path) -> None:
    message = load_error(workspace, "schema_version = \n")

    assert "line 1" in message


def test_missing_config_file_is_reported(workspace: Path) -> None:
    with pytest.raises(ConfigError) as caught:
        load_config(workspace / "missing.toml")

    assert "not found" in caught.value.message


def test_invalid_item_does_not_add_misleading_length_errors(workspace: Path) -> None:
    message = load_error(workspace, MINIMAL.replace('core = "c28x"', 'core = "arm"'))

    assert message.count("\n  ") == 1
    assert "projects[0].configurations[0].core" in message


def test_validator_messages_have_no_pydantic_prefix(workspace: Path) -> None:
    message = load_error(workspace, MINIMAL + CONFIGURATION)

    assert "Value error" not in message


@pytest.mark.parametrize(
    ("text", "expected_location"),
    [
        ("schema_version = 1\nprojects = []\n", "projects"),
        (PROJECT_HEADER + "configurations = []\n", "projects[0].configurations"),
    ],
)
def test_empty_lists_are_rejected(workspace: Path, text: str, expected_location: str) -> None:
    message = load_error(workspace, text)

    assert f"  {expected_location}: " in message


def test_custom_values_are_accepted(workspace: Path) -> None:
    text = (
        "vendor = ['third_party/**']\n"
        + MINIMAL
        + "[general]\nlanguage = 'tr'\nfallback_encoding = 'utf-8'\njobs = 4\n"
        + "[keep]\nnames = ['spare*']\n"
        + "[rules]\nwrite-only-member = false\n"
    )

    config = load_config(write_config(workspace, text))

    assert config.general.language is Language.TR
    assert config.general.fallback_encoding == "utf-8"
    assert config.general.jobs == 4
    assert config.vendor == ("third_party/**",)
    assert config.keep.names == ("spare*",)
    assert config.rules == {RuleId.WRITE_ONLY_MEMBER: False}


def test_invalid_variable_name_is_rejected(workspace: Path) -> None:
    message = load_error(workspace, MINIMAL + "[variables]\n'1SDK' = 'x'\n")

    assert "  variables: invalid variable name '1SDK'" in message


def test_non_utf8_config_file_is_rejected(workspace: Path) -> None:
    path = workspace / "zeroref.toml"
    path.write_bytes(b"schema_version = 1 # \xfe\n")

    with pytest.raises(ConfigError) as caught:
        load_config(path)

    assert "not valid UTF-8" in caught.value.message


def test_unreadable_config_path_is_reported(workspace: Path) -> None:
    with pytest.raises(ConfigError) as caught:
        load_config(workspace / "cpu1")

    assert "cannot read" in caught.value.message


def test_project_root_outside_workspace_is_rejected(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (tmp_path / "outside").mkdir()
    text = MINIMAL.replace('root = "cpu1"', 'root = "../outside"')

    message = load_error(workspace, text)

    assert "projects[0].root: outside the workspace root" in message


def test_configuration_exclude_patterns_are_expanded(workspace: Path) -> None:
    text = MINIMAL + "exclude = ['${PROJECT_ROOT}/flash/*.c', 'legacy/**']\n"

    config = load_config(write_config(workspace, text))

    assert config.projects[0].configurations[0].exclude == (
        f"{(workspace / 'cpu1').as_posix()}/flash/*.c",
        "legacy/**",
    )


def test_invalid_configuration_exclude_pattern_is_reported(workspace: Path) -> None:
    message = load_error(workspace, MINIMAL + "exclude = ['a**']\n")

    assert "projects[0].configurations[0].exclude[0]" in message


def test_unresolved_project_root_is_not_reported_as_missing(workspace: Path) -> None:
    message = load_error(workspace, MINIMAL.replace('root = "cpu1"', 'root = "${NO_SUCH}/cpu1"'))

    assert "NO_SUCH (projects[0].root)" in message
    assert "directory not found" not in message


def test_variable_values_with_glob_characters_match_literally(tmp_path: Path) -> None:
    workspace = tmp_path.resolve() / "ws [v2]"
    (workspace / "cpu1/src").mkdir(parents=True)
    text = MINIMAL.replace(
        'root = "cpu1"\n', "root = 'cpu1'\nsources = ['${PROJECT_ROOT}/src/*.c']\n"
    )

    config = load_config(write_config(workspace, text))

    (pattern,) = config.projects[0].sources
    assert compile_glob(pattern).matches((workspace / "cpu1/src/main.c").as_posix())


@pytest.mark.parametrize("pattern", ["../shared/*.c", "${PROJECT_ROOT}/../shared/*.c"])
def test_parent_segments_in_patterns_are_resolved(workspace: Path, pattern: str) -> None:
    text = MINIMAL.replace('root = "cpu1"\n', f"root = 'cpu1'\nsources = ['{pattern}']\n")

    config = load_config(write_config(workspace, text))

    assert config.projects[0].sources == (f"{escape_glob(workspace.as_posix())}/shared/*.c",)


def test_workspace_globs_expand_variables(workspace: Path) -> None:
    sdk = (workspace / "sdk").as_posix()
    text = "vendor = ['${SDK}/**']\n" + MINIMAL + f"[variables]\nSDK = '{sdk}'\n"

    config = load_config(write_config(workspace, text))

    assert config.vendor == (f"{escape_glob(sdk)}/**",)


def test_unresolved_variable_in_workspace_glob_is_reported(workspace: Path) -> None:
    message = load_error(workspace, "public_api = ['${API_DIR}/*.h']\n" + MINIMAL)

    assert "API_DIR (public_api[0])" in message


def test_name_patterns_reject_variables(workspace: Path) -> None:
    message = load_error(workspace, MINIMAL + "[keep]\nnames = ['${PREFIX}*']\n")

    assert "  keep.names[0]: " in message


def test_defines_and_compiler_options_expand_variables(workspace: Path) -> None:
    text = (
        MINIMAL
        + "defines = ['BOARD=${BOARD}']\ncompiler_options = ['--silicon_version=${CPU}']\n"
        + "[variables]\nBOARD = 'launchpad'\nCPU = '28'\n"
    )

    config = load_config(write_config(workspace, text))

    configuration = config.projects[0].configurations[0]
    assert configuration.defines == ("BOARD=launchpad",)
    assert configuration.compiler_options == ("--silicon_version=28",)


@pytest.mark.parametrize("name", [".", "..", "a/b", "a\\\\b"])
def test_configuration_name_must_be_a_single_folder_name(workspace: Path, name: str) -> None:
    message = load_error(workspace, MINIMAL.replace('name = "CPU1_RAM"', f'name = "{name}"'))

    assert "  projects[0].configurations[0].name: " in message


def test_project_variables_shadow_workspace_variables_in_their_project(workspace: Path) -> None:
    (workspace / "cpu2").mkdir()
    sdk = (workspace / "sdk").as_posix()
    text = (
        MINIMAL
        + "include_dirs = ['${DLIB}']\n"
        + "[projects.variables]\nDLIB = '${SDK}/driverlib'\n"
        + "[[projects]]\nname = 'cpu2'\nroot = 'cpu2'\n"
        + CONFIGURATION
        + "include_dirs = ['${DLIB}']\n"
        + f"[variables]\nSDK = '{sdk}'\nDLIB = '{sdk}/common'\n"
    )

    config = load_config(write_config(workspace, text))

    assert [project.configurations[0].include_dirs for project in config.projects] == [
        (workspace / "sdk/driverlib",),
        (workspace / "sdk/common",),
    ]


@pytest.mark.parametrize("workspace_table", [True, False])
def test_project_variable_can_extend_the_value_it_shadows(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, workspace_table: bool
) -> None:
    sdk = (workspace / "sdk").as_posix()
    monkeypatch.setenv("SDK", sdk)
    text = (
        MINIMAL
        + "include_dirs = ['${SDK}']\n"
        + "[projects.variables]\nSDK = '${SDK}/f2838x'\n"
        + (f"[variables]\nSDK = '{sdk}'\n" if workspace_table else "")
    )

    config = load_config(write_config(workspace, text))

    assert config.projects[0].configurations[0].include_dirs == (workspace / "sdk/f2838x",)


def test_project_variable_referring_only_to_itself_is_a_cycle(workspace: Path) -> None:
    text = MINIMAL + "include_dirs = ['${LOOP}']\n[projects.variables]\nLOOP = '${LOOP}/x'\n"

    assert "cycle LOOP -> LOOP" in load_error(workspace, text)


def test_project_variables_can_use_project_builtins(workspace: Path) -> None:
    text = (
        MINIMAL
        + "include_dirs = ['${SHARED}']\n"
        + "[projects.variables]\nSHARED = '${PROJECT_ROOT}/../shared'\n"
    )

    config = load_config(write_config(workspace, text))

    assert config.projects[0].configurations[0].include_dirs == (workspace / "shared",)


def test_invalid_project_variable_name_is_rejected(workspace: Path) -> None:
    message = load_error(workspace, MINIMAL + "[projects.variables]\n'1X' = 'y'\n")

    assert "  projects[0].variables: invalid variable name '1X'" in message


TWO_CONFIGURATIONS = (
    PROJECT_HEADER
    + """
[[projects.configurations]]
name = "CPU1_RAM"
core = "c28x"
defines = ["_RAM"]
include_dirs = ["${PROJECT_BUILD_DIR}/syscfg", "cpu1/CPU1_RAM/generated"]

[[projects.configurations]]
name = "CPU1_FLASH"
core = "c28x"
defines = ["_FLASH"]
include_dirs = ["${PROJECT_BUILD_DIR}/syscfg", "cpu1/CPU1_FLASH/generated"]
"""
)


def test_configurations_alike_but_for_their_build_folders_need_no_choice(
    workspace: Path,
) -> None:
    text = TWO_CONFIGURATIONS.replace('"_FLASH"', '"_RAM"')

    config = load_config(write_config(workspace, text))

    assert config.projects[0].analyzed_configuration.name == "CPU1_RAM"


def test_configurations_that_differ_need_a_choice(workspace: Path) -> None:
    message = load_error(workspace, TWO_CONFIGURATIONS)

    assert (
        "projects[0]: the build configurations of cpu1 differ in defines (CPU1_RAM, CPU1_FLASH); "
        'choose the one to analyze with a line configuration = "CPU1_RAM" under [[projects]]'
    ) in message


def test_the_chosen_configuration_is_analyzed(workspace: Path) -> None:
    text = TWO_CONFIGURATIONS.replace(
        'root = "cpu1"\n', 'root = "cpu1"\nconfiguration = "CPU1_FLASH"\n'
    )

    config = load_config(write_config(workspace, text))

    assert config.projects[0].analyzed_configuration.name == "CPU1_FLASH"


def test_a_configuration_that_is_not_defined_cannot_be_chosen(workspace: Path) -> None:
    text = MINIMAL.replace('root = "cpu1"\n', 'root = "cpu1"\nconfiguration = "CPU1_FLSH"\n')

    message = load_error(workspace, text)

    assert (
        "projects[0].configuration: 'CPU1_FLSH' is not a build configuration of cpu1 (CPU1_RAM)"
        in (message)
    )


def test_a_project_with_one_configuration_analyzes_it(workspace: Path) -> None:
    config = load_config(write_config(workspace, MINIMAL))

    assert config.projects[0].analyzed_configuration.name == "CPU1_RAM"


def test_build_folders_are_told_apart_from_folders_that_start_like_them(workspace: Path) -> None:
    text = (
        TWO_CONFIGURATIONS.replace('"_FLASH"', '"_RAM"')
        .replace(
            '"${PROJECT_BUILD_DIR}/syscfg", "cpu1/CPU1_RAM/generated"',
            '"${PROJECT_BUILD_DIR}/syscfg", "cpu1/CPU1_RAM/generated"]\n'
            'exclude = ["${PROJECT_ROOT}/CPU1_RAM_OLD/*.c"',
        )
        .replace(
            '"${PROJECT_BUILD_DIR}/syscfg", "cpu1/CPU1_FLASH/generated"',
            '"${PROJECT_BUILD_DIR}/syscfg", "cpu1/CPU1_FLASH/generated"]\n'
            'exclude = ["${PROJECT_ROOT}/CPU1_FLASH_OLD/*.c"',
        )
    )

    message = load_error(workspace, text)

    assert "the build configurations of cpu1 differ in exclude (CPU1_RAM, CPU1_FLASH)" in message


def test_exclude_patterns_into_each_build_folder_are_alike(workspace: Path) -> None:
    text = (
        TWO_CONFIGURATIONS.replace('"_FLASH"', '"_RAM"')
        .replace(
            '"cpu1/CPU1_RAM/generated"',
            '"cpu1/CPU1_RAM/generated"]\nexclude = ["${PROJECT_BUILD_DIR}/*.c"',
        )
        .replace(
            '"cpu1/CPU1_FLASH/generated"',
            '"cpu1/CPU1_FLASH/generated"]\nexclude = ["${PROJECT_BUILD_DIR}/*.c"',
        )
    )

    config = load_config(write_config(workspace, text))

    assert config.projects[0].analyzed_configuration.name == "CPU1_RAM"


def test_configurations_that_failed_to_expand_are_not_compared(workspace: Path) -> None:
    text = TWO_CONFIGURATIONS.replace('"_FLASH"', '"_RAM"').replace(
        '"cpu1/CPU1_FLASH/generated"', '"cpu1/CPU1_FLASH/generated", "${UNDEFINED_SDK}/inc"'
    )

    message = load_error(workspace, text)

    assert "UNDEFINED_SDK" in message
    assert "differ" not in message
