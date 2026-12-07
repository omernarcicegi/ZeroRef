import os
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

import pytest

from zeroref import pipeline
from zeroref.config.schema import WorkspaceConfig
from zeroref.discovery import CompileJob
from zeroref.errors import ParseSetupError
from zeroref.frontend.runner import JobFailure, Outcome
from zeroref.frontend.runner import run_extraction as real_run_extraction
from zeroref.model import RuleId, TranslationUnitFacts
from zeroref.pipeline import run_analysis, worker_count
from zeroref.report import AnalyzedConfiguration, RunSummary
from zeroref.suppression import UnknownKeepRule

PHOTO = {
    "types.h": "typedef struct { int a; int b; } myType_t;\n",
    "main.c": (
        '#include "types.h"\n'
        "myType_t cursorVar = { .a = 0, .b = 10 };\n"
        "int main(void) { return cursorVar.a; }\n"
    ),
}


def workspace(
    root: Path, files: Mapping[str, str], projects: Sequence[str] = ("app",)
) -> WorkspaceConfig:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    resolved = root.resolve()
    return WorkspaceConfig.model_validate(
        {
            "schema_version": 1,
            "root": resolved,
            "vendor": ["vendor/**"],
            "projects": [
                {
                    "name": name,
                    "root": resolved,
                    "configurations": [
                        {"name": "Debug", "core": "c28x"},
                        {"name": "Release", "core": "c28x"},
                    ],
                }
                for name in projects
            ],
        }
    )


def normalized(path: Path) -> str:
    return os.path.normcase(os.path.realpath(path))


def test_written_but_never_read_member_is_found(tmp_path: Path) -> None:
    run = run_analysis(workspace(tmp_path, PHOTO), workers=1)

    (finding,) = run.result.findings
    assert finding.rule is RuleId.WRITE_ONLY_MEMBER
    assert finding.symbol.qualified_name == "myType_t::b"
    assert [span.start.line for span in finding.related] == [2]
    assert not run.result.degraded


def test_a_variable_that_is_only_initialized_is_unused(tmp_path: Path) -> None:
    # Its initializer belongs to its declaration, unlike that of a member,
    # which writes the member from the declaration of another object.
    files = {"main.c": "int initialized = 5;\nint main(void) { return 0; }\n"}

    run = run_analysis(workspace(tmp_path, files), workers=1)

    assert [(item.rule, item.symbol.name) for item in run.result.findings] == [
        (RuleId.UNUSED_GLOBAL, "initialized")
    ]


def test_summary_counts_what_was_analyzed(tmp_path: Path) -> None:
    run = run_analysis(workspace(tmp_path, PHOTO), workers=2)

    # Only the first of the workspace's two configurations, which are alike, is built.
    assert run.summary == RunSummary(
        projects=1,
        configurations=(AnalyzedConfiguration("app", "Debug", ("Release",)),),
        translation_units=1,
    )


def test_unknown_rules_in_keep_markers_of_project_files_are_listed(tmp_path: Path) -> None:
    files = {
        **PHOTO,
        "keep.c": "int spare; // zeroref:keep(unused-globl)\n",
        "vendor/lib.c": "int other; // zeroref:keep(nope)\n",
    }

    run = run_analysis(workspace(tmp_path, files), workers=1)

    assert run.unknown_keep_rules == (
        UnknownKeepRule(normalized(tmp_path / "keep.c"), 1, "unused-globl"),
    )


def test_a_file_shared_by_projects_warns_once(tmp_path: Path) -> None:
    files = {**PHOTO, "keep.c": "int spare; // zeroref:keep(unused-globl)\n"}

    run = run_analysis(workspace(tmp_path, files, ("cpu1", "cpu2")), workers=1)

    assert [item.rule for item in run.unknown_keep_rules] == ["unused-globl"]


def fail_in_main(jobs: Sequence[CompileJob], *, workers: int) -> Iterator[Outcome]:
    for outcome in real_run_extraction(jobs, workers=workers):
        if isinstance(outcome, TranslationUnitFacts) and outcome.main_file.endswith("main.c"):
            yield JobFailure(next(job for job in jobs if job.main_file.name == "main.c"), "x")
        else:
            yield outcome


def fail_every_job(jobs: Sequence[CompileJob], *, workers: int) -> Iterator[Outcome]:
    return (JobFailure(job, "cannot open file") for job in jobs)


def test_a_unit_that_cannot_be_built_degrades_the_analysis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pipeline, "run_extraction", fail_in_main)

    run = run_analysis(workspace(tmp_path, {**PHOTO, "other.c": "int other;\n"}), workers=1)

    (problem,) = run.result.problems
    assert (problem.configuration, problem.failure) == ("Debug", "x")
    assert problem.main_file == normalized(tmp_path / "main.c")
    assert run.result.degraded


def test_an_analysis_that_parsed_nothing_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pipeline, "run_extraction", fail_every_job)

    with pytest.raises(ParseSetupError, match="cannot open file"):
        run_analysis(workspace(tmp_path, PHOTO), workers=1)


def test_zero_workers_means_one_per_processor() -> None:
    assert worker_count(0) == (os.cpu_count() or 1)


def test_a_worker_count_is_kept() -> None:
    assert worker_count(3) == 3
