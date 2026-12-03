from pathlib import Path

import pytest

from tests.integration.frontend.extraction import fact_path, write_sources
from zeroref.config.schema import BuildConfiguration
from zeroref.discovery import CompileJob
from zeroref.frontend.runner import JobFailure, run_extraction
from zeroref.model import Core, TranslationUnitFacts

SOURCES = {
    "first.c": "int first;\n",
    "second.c": "int second;\nvoid run(void) { second = 1; }\n",
    "third.c": "int third;\n",
}


def extract(jobs: list[CompileJob], workers: int) -> list[TranslationUnitFacts | JobFailure]:
    return list(run_extraction(jobs, workers=workers))


def job_for(path: Path) -> CompileJob:
    configuration = BuildConfiguration(name="Debug", core=Core.C28X)
    return CompileJob(project="app", configuration=configuration, main_file=path, core=Core.C28X)


@pytest.mark.parametrize("workers", [1, 2])
def test_facts_follow_the_order_of_the_jobs(tmp_path: Path, workers: int) -> None:
    write_sources(tmp_path, SOURCES)
    jobs = [job_for(tmp_path / name) for name in reversed(SOURCES)]

    outcomes = extract(jobs, workers)

    assert [item.main_file for item in outcomes if isinstance(item, TranslationUnitFacts)] == [
        fact_path(job.main_file) for job in jobs
    ]


def test_worker_count_does_not_change_the_facts(tmp_path: Path) -> None:
    write_sources(tmp_path, SOURCES)
    jobs = [job_for(tmp_path / name) for name in SOURCES]

    assert extract(jobs, 1) == extract(jobs, 2)


@pytest.mark.parametrize("workers", [1, 2])
def test_missing_source_is_a_failure_not_a_crash(tmp_path: Path, workers: int) -> None:
    write_sources(tmp_path, SOURCES)
    missing = job_for(tmp_path / "missing.c")
    jobs = [job_for(tmp_path / "first.c"), missing, job_for(tmp_path / "third.c")]

    first, failure, third = extract(jobs, workers)

    assert isinstance(first, TranslationUnitFacts)
    assert isinstance(third, TranslationUnitFacts)
    assert (first.main_file, third.main_file) == (
        fact_path(tmp_path / "first.c"),
        fact_path(tmp_path / "third.c"),
    )
    assert isinstance(failure, JobFailure)
    assert failure.job == missing
    assert "missing.c" in failure.reason


def test_no_jobs_give_no_outcomes() -> None:
    assert extract([], 2) == []


def test_worker_count_is_checked_before_any_outcome_is_asked_for() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        run_extraction([], workers=0)


def test_outcomes_arrive_one_at_a_time(tmp_path: Path) -> None:
    write_sources(tmp_path, SOURCES)
    jobs = [job_for(tmp_path / name) for name in SOURCES]

    outcomes = run_extraction(jobs, workers=2)
    first = next(outcomes)
    outcomes.close()  # stops the workers without waiting for the rest

    assert isinstance(first, TranslationUnitFacts)
    assert first.main_file == fact_path(jobs[0].main_file)
