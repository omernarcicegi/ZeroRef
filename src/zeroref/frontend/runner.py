"""Extraction of facts from many compile jobs in parallel worker processes."""

from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import cache

from clang.cindex import Index, TranslationUnitLoadError

from zeroref.discovery import CompileJob
from zeroref.frontend.clang_session import create_index
from zeroref.frontend.extractor import extract_facts
from zeroref.frontend.ti_compat import OverlayCache, compat_args, parse_with_overlay
from zeroref.model import TranslationUnitFacts

# Jobs sent to a worker at a time; small, because one unit can take seconds.
_CHUNK_SIZE = 2


@dataclass(frozen=True, slots=True)
class JobFailure:
    """A compile job whose translation unit could not be built."""

    job: CompileJob
    reason: str


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    facts: tuple[TranslationUnitFacts, ...]  # in the order of the jobs
    failures: tuple[JobFailure, ...]


@dataclass(frozen=True, slots=True)
class _Session:
    index: Index
    overlays: OverlayCache


def run_extraction(jobs: Sequence[CompileJob], *, workers: int) -> ExtractionResult:
    """Parse every job and extract its facts, using ``workers`` processes."""
    if workers < 1:
        raise ValueError(f"workers must be at least 1, not {workers}")
    if workers == 1 or len(jobs) <= 1:
        outcomes = [_extract(job) for job in jobs]
    else:
        with ProcessPoolExecutor(min(workers, len(jobs))) as pool:
            outcomes = list(pool.map(_extract, jobs, chunksize=_CHUNK_SIZE))
    return ExtractionResult(
        facts=tuple(item for item in outcomes if isinstance(item, TranslationUnitFacts)),
        failures=tuple(item for item in outcomes if isinstance(item, JobFailure)),
    )


def _extract(job: CompileJob) -> TranslationUnitFacts | JobFailure:
    session = _session()
    args = compat_args(job.core, job.configuration)
    try:
        tu = parse_with_overlay(session.index, job.main_file, args, session.overlays)
    except (OSError, TranslationUnitLoadError) as error:
        return JobFailure(job, str(error))
    return extract_facts(tu, job)


@cache
def _session() -> _Session:
    """The index and overlay cache of this process, shared by all of its jobs."""
    return _Session(create_index(), OverlayCache())
