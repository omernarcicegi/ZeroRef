"""Smoke test over the C2000Ware examples: each one imports, parses and analyzes alike twice.

Fetch the corpus first, then run only these tests, which the default run leaves out:
    uv run python tests/corpus/fetch_corpus.py
    uv run pytest -m corpus tests/corpus
"""

import re
import tomllib
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

from tests.corpus.conftest import SUMMARY
from zeroref.cli import main
from zeroref.config.loader import load_config
from zeroref.discovery import discover_sources
from zeroref.errors import ExitCode
from zeroref.index import UnitProblem
from zeroref.model import FileRole, Language
from zeroref.pipeline import run_analysis
from zeroref.report import Report
from zeroref.report.text import render_text

CORPUS = Path(__file__).resolve().parents[2] / ".corpus-cache" / "c2000ware-core-sdk"
LOCK_FILE = Path(__file__).resolve().parent / "corpus.lock.toml"
CONFIG_NAME = "zeroref-corpus.toml"
# The default vendor globs cover the whole SDK, examples included, which
# would hide every finding. For an example, only the shared device, driver
# and library code is vendor code.
VENDOR = (
    "device_support/*/common/**",
    "device_support/*/headers/**",
    "driverlib/*/driverlib/**",
    "driverlib/*/driverlib_cm/**",
    "libraries/**",
)
# Workers stay few: the corpus run keeps every core of a laptop busy otherwise.
WORKERS = "3"
# The first build configuration of every corpus project; each project has exactly one of them.
ANALYZED_CONFIGURATIONS = ("CPU1_RAM", "CPU2_RAM", "CM_RAM", "FLASH")
SCHEMA_LINE = "schema_version = 1\n"
MISSING_HEADER = re.compile(r"'([^']+)' file not found")

pytestmark = pytest.mark.corpus


def _lock() -> Mapping[str, object]:
    with LOCK_FILE.open("rb") as handle:
        return tomllib.load(handle)


def _specs() -> list[str]:
    if not CORPUS.is_dir():
        return []
    groups = _lock()["example_group"]
    assert isinstance(groups, list)
    return [
        spec.relative_to(CORPUS).as_posix()
        for group in groups
        for spec in sorted((CORPUS / group["path"]).rglob("*.projectspec"))
    ]


def _known_missing() -> dict[str, frozenset[str]]:
    entries = _lock().get("known_missing", [])
    assert isinstance(entries, list)
    return {entry["spec"]: frozenset(entry["headers"]) for entry in entries}


SPECS = _specs()
KNOWN_MISSING = _known_missing()


@pytest.fixture
def config_path() -> Iterator[Path]:
    # The configuration must sit in the corpus root: an example uses files
    # from all over the SDK, and every project must be inside the workspace.
    path = CORPUS / CONFIG_NAME
    yield path
    path.unlink(missing_ok=True)


def test_corpus_is_fetched() -> None:
    assert CORPUS.is_dir(), f"run: uv run python tests/corpus/fetch_corpus.py ({CORPUS})"


def write_config(spec: str, config_path: Path, capsys: pytest.CaptureFixture[str]) -> int:
    """Import the example with ``init`` and make only the shared SDK code vendor code."""
    analyzed = [item for name in ANALYZED_CONFIGURATIONS for item in ("--configuration", name)]
    exit_code = main(
        [
            *("init", "--from-ccs", str(CORPUS / spec), "--output", str(config_path), "--force"),
            *analyzed,
        ]
    )
    capsys.readouterr()
    vendor = ", ".join(f'"{pattern}"' for pattern in VENDOR)
    text = config_path.read_text(encoding="utf-8")
    config_path.write_text(
        text.replace(SCHEMA_LINE, f"{SCHEMA_LINE}vendor = [{vendor}]\n", 1),
        encoding="utf-8",
        newline="\n",
    )
    return exit_code


def missing_headers(problem: UnitProblem) -> set[str]:
    return {
        found.group(1)
        for diagnostic in problem.diagnostics
        if (found := MISSING_HEADER.fullmatch(diagnostic.message))
    }


def explained_by(problem: UnitProblem, known: frozenset[str]) -> bool:
    """True if the unit parsed, only missing headers of ``known`` aside."""
    missing = missing_headers(problem)
    return problem.failure is None and bool(missing) and missing <= known


@pytest.mark.parametrize("spec", SPECS)
def test_example_analyzes_the_same_way_twice(
    spec: str, config_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init = write_config(spec, config_path, capsys)
    config = load_config(config_path)
    sources = discover_sources(config)

    exit_code = main(["analyze", "--config", str(config_path), "--jobs", WORKERS])
    report = capsys.readouterr()
    run = run_analysis(config, workers=int(WORKERS))
    report_again = Report(run.result, config.root, 0, run.unknown_keep_rules)
    again = render_text(report_again, Language.EN, run.summary.configurations)

    assert init == ExitCode.OK
    assert any(sources.role_of(job.main_file) is FileRole.PROJECT for job in sources.jobs), (
        "every unit is vendor code, so the analysis could report nothing"
    )
    assert exit_code in {ExitCode.OK, ExitCode.FINDINGS}, report.err
    assert again == report.out
    known = KNOWN_MISSING.get(spec, frozenset())
    # A unit may fail only because a known header is missing; the errors that
    # follow from it are expected too. Any other failure is a compatibility bug.
    unexplained = [
        f"{problem.configuration} {problem.main_file}: {problem.failure or problem.diagnostics}"
        for problem in run.result.problems
        if not explained_by(problem, known)
    ]
    assert unexplained == []
    # A header listed as missing that is found now must leave the list.
    seen = {header for problem in run.result.problems for header in missing_headers(problem)}
    assert known <= seen
    SUMMARY[spec] = report.out.splitlines()[-1]
