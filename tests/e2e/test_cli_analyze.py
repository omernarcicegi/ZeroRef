import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROJECTS = Path(__file__).parents[1] / "fixtures" / "c" / "projects"
OK, FINDINGS, ERROR = 0, 1, 2


def copy_project(name: str, tmp_path: Path) -> Path:
    workspace = tmp_path / name
    shutil.copytree(PROJECTS / name, workspace)
    return workspace


def zeroref(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    # Reports may hold Turkish text, which the console code page of Windows lacks.
    return subprocess.run(
        [sys.executable, "-m", "zeroref", *args],
        cwd=cwd,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def test_unused_member_of_the_photo_is_one_finding(tmp_path: Path) -> None:
    workspace = copy_project("photo_case1", tmp_path)

    result = zeroref(workspace, "analyze")

    assert result.returncode == FINDINGS, result.stderr
    assert result.stdout == (
        "types.h:4:29: warning: member 'b' of 'myType_t' is never used [unused-member]\n"
        "\n"
        "findings: 1 (automatic: 1, manual: 0, uncertain: 0)\n"
    )


def test_initialized_member_of_the_photo_is_write_only_with_a_note(tmp_path: Path) -> None:
    workspace = copy_project("photo_case2", tmp_path)

    result = zeroref(workspace, "analyze")

    assert result.returncode == FINDINGS, result.stderr
    assert result.stdout.splitlines()[:2] == [
        "types.h:4:29: warning: member 'b' of 'myType_t' is written but never read "
        "[write-only-member]",
        "main.c:3:33: note: 'b' is written here",
    ]


def test_build_configurations_that_differ_need_a_choice(tmp_path: Path) -> None:
    workspace = copy_project("ifdef_debug", tmp_path)

    result = zeroref(workspace, "analyze")

    assert result.returncode == ERROR
    assert 'with a line configuration = "Debug" under [[projects]]' in result.stderr


def test_member_read_only_in_another_configuration_is_uncertain(tmp_path: Path) -> None:
    # Release is analyzed; cursorVar.b is read only in the DEBUG branch of the Debug build.
    workspace = copy_project("ifdef_debug", tmp_path)

    result = zeroref(workspace, "analyze", "--config", "release.toml")

    assert result.returncode == FINDINGS
    assert (
        "types.h:4:29: warning: member 'b' of 'myType_t' is never used "
        "[unused-member] [uncertain] [manual: inactive-mention]"
    ) in result.stdout.splitlines()


def test_a_global_read_only_in_a_file_of_another_configuration_is_uncertain(
    tmp_path: Path,
) -> None:
    # Release is analyzed; only the Debug build compiles trace.c, which reads gTraceLevel.
    workspace = copy_project("ifdef_debug", tmp_path)

    result = zeroref(workspace, "analyze", "--config", "release.toml")

    assert (
        "main.c:4:5: warning: global variable 'gTraceLevel' is never used "
        "[unused-global] [uncertain] [manual: inactive-mention]"
    ) in result.stdout.splitlines()
    assert "build configuration of app: Release (not analyzed: Debug)" in result.stdout


def test_a_global_read_only_in_a_header_of_another_configuration_is_uncertain(
    tmp_path: Path,
) -> None:
    # Only trace.c, which Release does not build, includes trace.h, which reads gTraceMask.
    workspace = copy_project("ifdef_debug", tmp_path)

    result = zeroref(workspace, "analyze", "--config", "release.toml")

    assert (
        "main.c:5:5: warning: global variable 'gTraceMask' is never used "
        "[unused-global] [uncertain] [manual: inactive-mention]"
    ) in result.stdout.splitlines()


def test_members_of_layout_sensitive_records_need_manual_review(tmp_path: Path) -> None:
    workspace = copy_project("layout_zoo", tmp_path)

    result = zeroref(workspace, "analyze")

    reasons = {
        line.split("'")[1]: line.rpartition("[manual: ")[2]
        for line in result.stdout.splitlines()
        if " warning: " in line
    }
    assert reasons == {
        "spareVolatile": "layout-sensitive(volatile)]",
        "written": "layout-sensitive(union)]",
        "spareUnion": "layout-sensitive(union)]",
        "spareBits": "layout-sensitive(bitfield)]",
        "spareSection": "layout-sensitive(section)]",
        "spareCast": "layout-sensitive(pointer-cast)]",
    }


def test_vendor_code_is_read_but_never_reported(tmp_path: Path) -> None:
    workspace = copy_project("vendor_tree", tmp_path)

    result = zeroref(workspace, "analyze")

    assert (result.returncode, result.stdout) == (OK, "no findings\n")


def test_parse_errors_degrade_the_report(tmp_path: Path) -> None:
    workspace = copy_project("broken_include", tmp_path)

    result = zeroref(workspace, "analyze")

    lines = result.stdout.splitlines()
    assert result.returncode == FINDINGS
    assert lines[0] == "main.c:1:10: error: 'board.h' file not found"
    assert "DEGRADED" in lines[1]
    assert lines[2].endswith("[uncertain] [manual: degraded]")


def test_members_of_a_type_that_is_not_known_are_not_evaluated(tmp_path: Path) -> None:
    """The fields are read and incremented, but clang drops every use of them."""
    workspace = copy_project("unknown_type", tmp_path)

    result = zeroref(workspace, "analyze")

    lines = result.stdout.splitlines()
    assert result.returncode == OK, result.stderr
    assert lines[4:6] == [
        "types.h:9:12: note: member 'overVoltage' of 'faultCounters_t' could not be evaluated: "
        "its declaration has an error, such as an unknown type [unused-member]",
        "types.h:10:12: note: member 'underVoltage' of 'faultCounters_t' could not be evaluated: "
        "its declaration has an error, such as an unknown type [unused-member]",
    ]
    assert lines[-1] == "no findings; not evaluated: 2"


def test_symbols_that_are_not_evaluated_stay_out_of_the_baseline(tmp_path: Path) -> None:
    workspace = copy_project("unknown_type", tmp_path)

    result = zeroref(workspace, "baseline")

    assert result.returncode == OK, result.stderr
    assert json.loads((workspace / "zeroref-baseline.json").read_text())["findings"] == []


def test_turkish_report(tmp_path: Path) -> None:
    workspace = copy_project("photo_case2", tmp_path)

    result = zeroref(workspace, "analyze", "--lang", "tr")

    assert result.stdout.splitlines() == [
        "types.h:4:29: warning: 'myType_t' içindeki 'b' üyesine yazılıyor ama hiç okunmuyor "
        "[write-only-member]",
        "main.c:3:33: note: 'b' burada yazılıyor",
        "",
        "bulgular: 1 (otomatik: 1, elle: 0, belirsiz: 0)",
    ]


def test_html_report_is_written_to_a_file(tmp_path: Path) -> None:
    workspace = copy_project("photo_case2", tmp_path)

    result = zeroref(workspace, "analyze", "--format", "html", "--output", "report.html")

    html = (workspace / "report.html").read_text(encoding="utf-8")
    assert result.returncode == FINDINGS
    assert result.stdout == f"report written to {workspace.resolve() / 'report.html'}\n"
    assert "myType_t" in html
    assert html.startswith("<!DOCTYPE html>")


def test_html_report_is_named_by_its_date_and_time_in_a_folder(tmp_path: Path) -> None:
    workspace = copy_project("photo_case1", tmp_path)

    result = zeroref(workspace, "analyze", "--format", "html")

    [report] = (workspace / "zeroref-reports").iterdir()
    assert re.fullmatch(r"zeroref-report_\d{8}_\d{6}\.html", report.name)
    assert result.stdout == f"report written to {report.resolve()}\n"


def test_text_report_can_be_written_to_a_file(tmp_path: Path) -> None:
    workspace = copy_project("photo_case1", tmp_path)

    zeroref(workspace, "analyze", "--output", "report.txt")

    assert (workspace / "report.txt").read_bytes().startswith(b"types.h:4:29: warning:")


def test_findings_do_not_fail_when_asked_not_to(tmp_path: Path) -> None:
    workspace = copy_project("photo_case1", tmp_path)

    result = zeroref(workspace, "analyze", "--fail-on", "none")

    assert result.returncode == OK


def test_failing_on_new_findings_needs_a_baseline(tmp_path: Path) -> None:
    workspace = copy_project("photo_case1", tmp_path)

    result = zeroref(workspace, "analyze", "--fail-on", "new")

    assert result.returncode == ERROR
    assert result.stderr.startswith("error: --fail-on new needs a baseline")
    assert result.stderr.rstrip().endswith("[ZR-C004]")


def test_a_missing_configuration_is_an_error(tmp_path: Path) -> None:
    result = zeroref(tmp_path, "analyze")

    assert result.returncode == ERROR
    assert "configuration file not found" in result.stderr


@pytest.mark.parametrize("args", [["--debug", "analyze"], ["analyze", "--debug", "--jobs", "2"]])
def test_global_options_go_before_or_after_the_command(tmp_path: Path, args: list[str]) -> None:
    workspace = copy_project("photo_case1", tmp_path)

    result = zeroref(workspace, *args)

    assert result.returncode == FINDINGS, result.stderr


def test_baseline_lets_only_new_dead_code_fail(tmp_path: Path) -> None:
    workspace = copy_project("photo_case1", tmp_path)
    created = zeroref(workspace, "baseline", "--output", "zeroref-baseline.json")
    types = workspace / "types.h"
    original = types.read_text(encoding="utf-8")

    known = zeroref(workspace, "analyze", "--baseline", "zeroref-baseline.json")
    types.write_text("\n\n/* moved */\n" + original, encoding="utf-8", newline="\n")
    shifted = zeroref(workspace, "analyze", "--baseline", "zeroref-baseline.json")
    types.write_text(original.replace("int b;", "int b; int c;"), encoding="utf-8", newline="\n")
    added = zeroref(workspace, "analyze", "--baseline", "zeroref-baseline.json")

    assert created.returncode == OK, created.stderr
    assert (known.returncode, shifted.returncode, added.returncode) == (OK, OK, FINDINGS)
    assert known.stdout == "no findings\nknown findings hidden by the baseline: 1\n"
    assert added.stdout.splitlines()[0].startswith("types.h:4:36: warning: member 'c'")


def test_baseline_from_the_configuration_makes_new_findings_the_default(tmp_path: Path) -> None:
    workspace = copy_project("photo_case1", tmp_path)
    config = workspace / "zeroref.toml"
    text = config.read_text(encoding="utf-8")
    config.write_text(f'baseline = "known.json"\n{text}', encoding="utf-8", newline="\n")

    created = zeroref(workspace, "baseline")
    result = zeroref(workspace, "analyze")

    entries = json.loads((workspace / "known.json").read_text(encoding="utf-8"))["findings"]
    assert (
        created.stdout
        == f"baseline written to {workspace.resolve() / 'known.json'} (findings: 1)\n"
    )
    assert entries == [{"rule": "unused-member", "symbol": "myType_t::b", "file": "types.h"}]
    assert result.returncode == OK


def test_baseline_is_written_next_to_the_configuration_by_default(tmp_path: Path) -> None:
    workspace = copy_project("photo_case1", tmp_path)

    zeroref(tmp_path, "baseline", "--config", str(workspace / "zeroref.toml"))

    assert (workspace / "zeroref-baseline.json").is_file()


def test_a_configured_baseline_that_does_not_exist_is_an_error(tmp_path: Path) -> None:
    workspace = copy_project("photo_case1", tmp_path)

    result = zeroref(workspace, "analyze", "--baseline", "missing.json")

    assert result.returncode == ERROR
    assert "cannot read" in result.stderr
