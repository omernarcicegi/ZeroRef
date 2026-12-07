import io
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from zeroref.cli import default_html_report, main
from zeroref.errors import ExitCode, SourceReadError

PROJECTS = Path(__file__).parents[1] / "fixtures" / "c" / "projects"


def copy_project(name: str, tmp_path: Path) -> Path:
    workspace = tmp_path / name
    shutil.copytree(PROJECTS / name, workspace)
    return workspace


@pytest.mark.parametrize(("value", "message"), [("x", "not a number"), ("-1", "not be negative")])
def test_job_count_must_be_a_non_negative_number(
    value: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["analyze", "--jobs", value])

    assert stopped.value.code == ExitCode.ERROR
    assert message in capsys.readouterr().err


def test_baseline_of_a_degraded_analysis_warns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = copy_project("broken_include", tmp_path)

    exit_code = main(["baseline", "--config", str(workspace / "zeroref.toml"), "--jobs", "1"])

    assert exit_code == ExitCode.OK
    assert "DEGRADED" in capsys.readouterr().err


def test_a_report_that_cannot_be_written_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = copy_project("photo_case1", tmp_path)
    output = workspace / "missing" / "report.txt"

    exit_code = main(
        ["analyze", "--config", str(workspace / "zeroref.toml"), "--output", str(output)]
    )

    assert exit_code == ExitCode.ERROR
    assert capsys.readouterr().err.rstrip().endswith("[ZR-C006]")


def test_output_streams_that_are_not_files_are_left_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = copy_project("photo_case1", tmp_path)
    stdout = io.StringIO()
    monkeypatch.setattr("sys.stdout", stdout)

    main(["analyze", "--config", str(workspace / "zeroref.toml"), "--lang", "tr"])

    assert "üyesi hiç kullanılmıyor" in stdout.getvalue()


def analyze_in(workspace: Path, monkeypatch: pytest.MonkeyPatch, *options: str) -> int:
    """Run analyze from the workspace folder, so that paths are relative to it."""
    monkeypatch.chdir(workspace)
    return main(["analyze", "--jobs", "1", *options])


def reported(output: str) -> list[str]:
    return [line.split("'")[1] for line in output.splitlines() if ": warning: " in line]


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ((), ["gLegacyUnused", "gAppUnused", "gWrittenInLegacy"]),
        (("--exclude", "app/legacy"), ["gAppUnused", "gWrittenInLegacy"]),
        (("--include", "app/legacy"), ["gLegacyUnused"]),
        (("--include", "app", "--exclude", "app/legacy"), ["gAppUnused", "gWrittenInLegacy"]),
        (("--exclude", "app/leg*", "--exclude", "app/main.c"), []),
    ],
    ids=["everything", "excluded", "included", "included and excluded", "all excluded"],
)
def test_include_and_exclude_limit_the_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    options: tuple[str, ...],
    expected: list[str],
) -> None:
    # A read in the excluded folder still uses gReadInLegacy, and a write there
    # still leaves gWrittenInLegacy written but never read.
    workspace = copy_project("report_scope", tmp_path)

    exit_code = analyze_in(workspace, monkeypatch, *options)

    assert reported(capsys.readouterr().out) == expected
    assert exit_code == (ExitCode.FINDINGS if expected else ExitCode.OK)


def test_the_text_report_names_its_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = copy_project("report_scope", tmp_path)

    analyze_in(workspace, monkeypatch, "--include", "app", "--exclude", "app/legacy")

    assert "report scope: included: app; excluded: app/legacy\n" in capsys.readouterr().out


def test_a_path_to_limit_the_report_must_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = copy_project("report_scope", tmp_path)

    exit_code = analyze_in(workspace, monkeypatch, "--exclude", "app/legacyy")

    assert exit_code == ExitCode.ERROR
    assert "--exclude app/legacyy: no such file or folder" in capsys.readouterr().err


REPORT_TIME = datetime(2026, 12, 7, 9, 6, 17)


def test_default_html_report_is_created_and_named_by_its_date_and_time(tmp_path: Path) -> None:
    report = default_html_report(REPORT_TIME, tmp_path)

    assert report == tmp_path / "zeroref-report_20261207_090617.html"
    assert report.is_file()


def test_default_html_report_of_the_same_second_gets_a_number(tmp_path: Path) -> None:
    for name in ("zeroref-report_20261207_090617.html", "zeroref-report_20261207_090617_2.html"):
        (tmp_path / name).write_text("", encoding="utf-8")

    assert default_html_report(REPORT_TIME, tmp_path) == (
        tmp_path / "zeroref-report_20261207_090617_3.html"
    )


def test_html_report_goes_where_output_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = copy_project("report_scope", tmp_path)

    analyze_in(workspace, monkeypatch, "--format", "html", "--output", "report.html")

    assert (workspace / "report.html").is_file()
    assert not (workspace / "zeroref-reports").exists()


def test_a_report_folder_that_cannot_be_made_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = copy_project("report_scope", tmp_path)
    (workspace / "zeroref-reports").write_text("", encoding="utf-8")

    exit_code = analyze_in(workspace, monkeypatch, "--format", "html")

    error = capsys.readouterr().err
    assert exit_code == ExitCode.ERROR
    assert "cannot create" in error
    assert error.rstrip().endswith("[ZR-C006]")


def test_an_include_path_without_symbols_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Reporting nothing would pass a CI gate that a typo in the glob broke.
    workspace = copy_project("report_scope", tmp_path)

    exit_code = analyze_in(workspace, monkeypatch, "--include", "app/leg*/missing*")

    assert exit_code == ExitCode.ERROR
    assert "--include app/leg*/missing*: no symbol of the analysis is defined there" in (
        capsys.readouterr().err
    )


def test_an_exclude_path_without_symbols_is_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = copy_project("report_scope", tmp_path)

    exit_code = analyze_in(workspace, monkeypatch, "--exclude", "lib*")

    output = capsys.readouterr()
    assert exit_code == ExitCode.FINDINGS
    assert len(reported(output.out)) == len(["gLegacyUnused", "gAppUnused", "gWrittenInLegacy"])
    assert "warning: --exclude lib*: no symbol of the analysis is defined there" in output.err


def test_no_report_folder_is_left_when_the_report_cannot_be_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = copy_project("report_scope", tmp_path)

    def fail(*_: object) -> str:
        raise SourceReadError("cannot read app/main.c")

    monkeypatch.setattr("zeroref.cli.render_html", fail)

    exit_code = analyze_in(workspace, monkeypatch, "--format", "html")

    assert exit_code == ExitCode.ERROR
    assert not (workspace / "zeroref-reports").exists()
