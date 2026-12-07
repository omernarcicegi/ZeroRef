import io
import json
import re
import shutil
import sys
import tomllib
from pathlib import Path

import pytest

from zeroref.cli import main
from zeroref.config.loader import load_config
from zeroref.errors import ExitCode
from zeroref.model import Core

FIXTURES = Path(__file__).parents[1] / "fixtures" / "ccs"


@pytest.fixture(autouse=True)
def no_default_product_roots(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the TI products installed on this computer out of the tests."""
    monkeypatch.setattr("zeroref.cli.default_product_roots", tuple)


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "workspace"
    shutil.copytree(FIXTURES / "workspace", target)
    monkeypatch.chdir(target)
    return target.resolve()


def test_init_writes_a_workspace_with_every_project(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["init", "--from-ccs", "cpu1_app", "cm_app", "--configuration", "CPU1_FLASH"])

    config = load_config(workspace / "zeroref.toml")
    assert exit_code == ExitCode.OK
    assert [project.analyzed_configuration.name for project in config.projects] == [
        "CPU1_FLASH",
        "CM_RAM",
    ]
    assert "2 projects and 3 build configurations" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("names", "message"),
    [
        (
            (),
            "cpu1_app: its build configurations differ (CPU1_RAM, CPU1_FLASH); choose the one "
            "to analyze with --configuration NAME",
        ),
        (
            ("CPU1_RAM", "CPU1_FLASH"),
            "cpu1_app: more than one --configuration names one of its "
            "build configurations (CPU1_RAM, CPU1_FLASH)",
        ),
        (("CPU1_FLSH",), "cpu1_app: its build configurations differ (CPU1_RAM, CPU1_FLASH)"),
    ],
    ids=["none", "two", "a typo"],
)
def test_init_needs_one_configuration_to_analyze_when_they_differ(
    workspace: Path, capsys: pytest.CaptureFixture[str], names: tuple[str, ...], message: str
) -> None:
    options = [item for name in names for item in ("--configuration", name)]

    exit_code = main(["init", "--from-ccs", "cpu1_app", *options])

    assert exit_code == ExitCode.ERROR
    assert message in capsys.readouterr().err
    assert not (workspace / "zeroref.toml").exists()


class Terminal(io.StringIO):
    """Typed answers on standard input that is a terminal."""

    def isatty(self) -> bool:
        return True


def analyzed_configurations(workspace: Path) -> list[str]:
    config = load_config(workspace / "zeroref.toml")
    return [project.analyzed_configuration.name for project in config.projects]


def test_init_asks_on_a_terminal_which_configuration_to_analyze(
    workspace: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "stdin", Terminal("3\nflash\n2\n"))

    exit_code = main(["init", "--from-ccs", "cpu1_app"])

    assert exit_code == ExitCode.OK
    assert analyzed_configurations(workspace) == ["CPU1_FLASH"]
    assert capsys.readouterr().err.startswith(
        "cpu1_app: the build configurations differ. Which one should be analyzed?\n"
        "  1) CPU1_RAM\n"
        "  2) CPU1_FLASH\n"
        "choice [1-2]: choice [1-2]: choice [1-2]: "
    )


def test_a_configuration_can_be_typed_by_its_name(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "stdin", Terminal("CPU1_RAM\n"))

    main(["init", "--from-ccs", "cpu1_app"])

    assert analyzed_configurations(workspace) == ["CPU1_RAM"]


def test_a_terminal_closed_without_an_answer_chooses_nothing(
    workspace: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "stdin", Terminal(""))

    exit_code = main(["init", "--from-ccs", "cpu1_app"])

    assert exit_code == ExitCode.ERROR
    assert "cpu1_app: no build configuration was chosen" in capsys.readouterr().err
    assert not (workspace / "zeroref.toml").exists()


def test_the_configuration_option_answers_before_the_terminal_is_asked(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "stdin", Terminal(""))

    main(["init", "--from-ccs", "cpu1_app", "--configuration", "CPU1_FLASH"])

    assert analyzed_configurations(workspace) == ["CPU1_FLASH"]


def test_a_configuration_name_that_no_project_has_is_reported(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(
        [
            *("init", "--from-ccs", "cpu1_app", "cm_app"),
            *("--configuration", "CPU1_FLASH", "--configuration", "CM_FLASH"),
        ]
    )

    assert exit_code == ExitCode.OK
    assert (
        "warning: --configuration CM_FLASH names no build configuration of the imported projects"
    ) in capsys.readouterr().err


@pytest.fixture
def alike_example(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The blinky example, with CPU1 configurations that build alike."""
    target = tmp_path / "examples"
    shutil.copytree(FIXTURES / "examples", target)
    spec = target / "blinky/CCS/blinky.projectspec"
    text = spec.read_text(encoding="utf-8")
    options = dict(
        re.findall(r'<configuration name="(CPU1_\w+)" compilerBuildOptions="([^"]*)"', text)
    )
    text = text.replace(options["CPU1_FLASH"], options["CPU1_RAM"])
    text = text.replace(
        'applicableConfigurations="CPU1_RAM"', 'applicableConfigurations="CPU1_RAM,CPU1_FLASH"'
    )
    text = text.replace(
        'applicableConfigurations="CPU1_FLASH,CPU1_EXTRA"', 'applicableConfigurations=""'
    )
    spec.write_text(text, encoding="utf-8")
    monkeypatch.chdir(target)
    return target.resolve()


@pytest.mark.parametrize(
    ("options", "analyzed"),
    [((), "CPU1_RAM"), (("--configuration", "CPU1_FLASH"), "CPU1_FLASH")],
    ids=["the first", "the named one"],
)
def test_init_analyzes_one_of_configurations_that_build_alike(
    alike_example: Path, options: tuple[str, ...], analyzed: str
) -> None:
    exit_code = main(["init", "--from-ccs", "blinky/CCS", *options])

    written = tomllib.loads((alike_example / "zeroref.toml").read_text(encoding="utf-8"))
    projects = {project["name"]: project for project in written["projects"]}
    assert exit_code == ExitCode.OK
    assert projects["blinky_cpu1"]["configuration"] == analyzed


def test_a_configuration_is_only_chosen_from_ccs_projects(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["init", "--configuration", "Debug"])

    assert exit_code == ExitCode.ERROR
    assert "--configuration is only used with --from-ccs" in capsys.readouterr().err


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


@pytest.fixture
def plain_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder of C files that is not a CCS project."""
    root = tmp_path / "bms"
    (root / "include").mkdir(parents=True)
    (root / "include/app.h").write_text("extern int g_count;\n", encoding="utf-8")
    (root / "main.c").write_text(
        '#include "app.h"\nint g_count;\nint g_unused;\nint main(void) { return g_count; }\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(root)
    return root.resolve()


def test_init_without_ccs_projects_configures_the_source_tree(
    plain_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["init"])

    config = load_config(plain_tree / "zeroref.toml")
    configuration = config.projects[0].configurations[0]
    assert exit_code == ExitCode.OK
    assert config.projects[0].name == "bms"
    assert (configuration.core, configuration.include_dirs) == (
        Core.C28X,
        (plain_tree / "include",),
    )
    assert "with 1 project and 1 build configuration" in capsys.readouterr().out


def test_init_takes_the_core_of_the_source_tree(plain_tree: Path) -> None:
    main(["init", "--core", "cm"])

    assert load_config(plain_tree / "zeroref.toml").projects[0].configurations[0].core is Core.CM


def test_init_scans_the_folder_of_the_output(
    plain_tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(plain_tree.parent)

    exit_code = main(["init", "--output", "bms/zeroref.toml"])

    assert exit_code == ExitCode.OK
    assert load_config(plain_tree / "zeroref.toml").projects[0].root == plain_tree


def test_init_rejects_a_folder_without_c_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    exit_code = main(["init"])

    assert exit_code == ExitCode.ERROR
    assert "no C source" in capsys.readouterr().err
    assert not (tmp_path / "zeroref.toml").exists()


def test_init_points_out_ccs_projects_in_the_source_tree(
    plain_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (plain_tree / ".cproject").write_text("", encoding="utf-8")

    main(["init"])

    assert "warning: bms: found CCS project files (.cproject)" in capsys.readouterr().err


def test_init_core_cannot_be_combined_with_ccs_projects(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["init", "--from-ccs", "cm_app", "--core", "cm"])

    assert raised.value.code == ExitCode.ERROR
    assert "--core: not allowed with argument --from-ccs" in capsys.readouterr().err


INSTALL_DIR = "COM_TI_C2000WARE_INSTALL_DIR"


def install_c2000ware(root: Path, version: str) -> Path:
    product = root / "c2000" / f"C2000Ware_{version.replace('.', '_')}"
    (product / ".metadata").mkdir(parents=True)
    metadata = {"name": "C2000WARE", "version": version, "includePaths": [".."]}
    (product / ".metadata/sdk.json").write_text(json.dumps(metadata), encoding="utf-8")
    return product.resolve()


@pytest.fixture
def product_project(workspace: Path) -> str:
    """cm_app, built with C2000Ware 5.02 from the folder CCS found it in."""
    project_file = workspace / "cm_app/.project"
    text = project_file.read_text(encoding="utf-8")
    project_file.write_text(
        text.replace("file:/opt/ti/c2000/C2000Ware_5_02_00_00", f"$%7B{INSTALL_DIR}%7D"),
        encoding="utf-8",
    )
    return "cm_app"


def test_init_takes_the_install_folder_of_a_product_from_a_product_root(
    workspace: Path, product_project: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    product = install_c2000ware(tmp_path / "ti", "5.02.00.00")

    exit_code = main(
        ["init", "--from-ccs", product_project, "--product-root", str(tmp_path / "ti")]
    )

    text = (workspace / "zeroref.toml").read_text(encoding="utf-8")
    output = capsys.readouterr()
    assert exit_code == ExitCode.OK
    assert tomllib.loads(text)["variables"][INSTALL_DIR] == product.as_posix()
    load_config(workspace / "zeroref.toml")
    assert f"found C2000WARE 5.02.00.00 in {product}" in output.out
    assert "note: edit the configuration" not in output.err


def test_init_offers_the_installed_versions_when_none_fits(
    workspace: Path, product_project: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    product = install_c2000ware(tmp_path / "ti", "26.01.00.00")

    main(["init", "--from-ccs", product_project, "--product-root", str(tmp_path / "ti")])

    text = (workspace / "zeroref.toml").read_text(encoding="utf-8")
    assert f'# {INSTALL_DIR} = "{product.as_posix()}"  # C2000WARE 26.01.00.00' in text
    assert "--product-root" in capsys.readouterr().err


def test_init_names_the_folders_it_searched_when_it_finds_no_product(
    workspace: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()

    main(["init", "--from-ccs", "cm_app", "--product-root", str(empty)])

    assert f"no TI products found in {empty}" in capsys.readouterr().out


def test_init_product_root_needs_ccs_projects(
    plain_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["init", "--product-root", "ti"])

    assert exit_code == ExitCode.ERROR
    assert "--product-root" in capsys.readouterr().err
    assert not (plain_tree / "zeroref.toml").exists()


def test_init_rejects_a_product_root_that_is_not_a_folder(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["init", "--from-ccs", "cm_app", "--product-root", "missing"])

    assert exit_code == ExitCode.ERROR
    assert "missing" in capsys.readouterr().err
    assert not (workspace / "zeroref.toml").exists()
