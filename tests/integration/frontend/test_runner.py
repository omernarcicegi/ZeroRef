from pathlib import Path

import pytest

from tests.integration.frontend.extraction import fact_path, write_sources
from zeroref.config.schema import BuildConfiguration
from zeroref.discovery import CompileJob
from zeroref.frontend.runner import run_extraction
from zeroref.model import Core

SOURCES = {
    "first.c": "int first;\n",
    "second.c": "int second;\nvoid run(void) { second = 1; }\n",
    "third.c": "int third;\n",
}


def job_for(path: Path) -> CompileJob:
    configuration = BuildConfiguration(name="Debug", core=Core.C28X)
    return CompileJob(project="app", configuration=configuration, main_file=path, core=Core.C28X)


@pytest.mark.parametrize("workers", [1, 2])
def test_facts_follow_the_order_of_the_jobs(tmp_path: Path, workers: int) -> None:
    write_sources(tmp_path, SOURCES)
    jobs = [job_for(tmp_path / name) for name in reversed(SOURCES)]

    result = run_extraction(jobs, workers=workers)

    assert [item.main_file for item in result.facts] == [fact_path(job.main_file) for job in jobs]
    assert result.failures == ()


def test_worker_count_does_not_change_the_facts(tmp_path: Path) -> None:
    write_sources(tmp_path, SOURCES)
    jobs = [job_for(tmp_path / name) for name in SOURCES]

    assert run_extraction(jobs, workers=1) == run_extraction(jobs, workers=2)


@pytest.mark.parametrize("workers", [1, 2])
def test_missing_source_is_a_failure_not_a_crash(tmp_path: Path, workers: int) -> None:
    write_sources(tmp_path, SOURCES)
    missing = job_for(tmp_path / "missing.c")
    jobs = [job_for(tmp_path / "first.c"), missing, job_for(tmp_path / "third.c")]

    result = run_extraction(jobs, workers=workers)

    assert [item.main_file for item in result.facts] == [
        fact_path(tmp_path / "first.c"),
        fact_path(tmp_path / "third.c"),
    ]
    (failure,) = result.failures
    assert failure.job == missing
    assert "missing.c" in failure.reason


def test_no_jobs_give_an_empty_result() -> None:
    result = run_extraction([], workers=2)

    assert (result.facts, result.failures) == ((), ())


def test_worker_count_must_be_positive() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        run_extraction([], workers=0)
