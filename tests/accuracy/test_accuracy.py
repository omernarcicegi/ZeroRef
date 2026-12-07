"""The findings on hand-labeled fixture projects match their labels exactly.

Each folder below ``tests/fixtures/accuracy`` is a workspace with a
``zeroref.toml``. Its sources say which findings to expect with
``zr-expect:`` comments (see ``labels.py``); every other declaration is
expected to have none. A fixture whose parse errors are on purpose says so
with a marker file, and labels what they keep from being evaluated.
"""

import shutil
from pathlib import Path

import pytest

from tests.accuracy.labels import (
    RESULTS,
    actual,
    actual_unevaluated,
    compare,
    compare_unevaluated,
    labels_in,
    unevaluated_labels_in,
)
from zeroref.config.loader import load_config
from zeroref.pipeline import run_analysis

FIXTURES = Path(__file__).parents[1] / "fixtures" / "accuracy"
PROJECTS = sorted(path.name for path in FIXTURES.iterdir() if path.is_dir())
PARSE_ERRORS_EXPECTED = "expect-parse-errors.txt"


@pytest.mark.parametrize("project", PROJECTS)
def test_findings_match_the_labels(project: str, tmp_path: Path) -> None:
    root = tmp_path / project
    shutil.copytree(FIXTURES / project, root)

    run = run_analysis(load_config(root / "zeroref.toml"), workers=1)
    comparison = compare(labels_in(root), [actual(item, root) for item in run.result.findings])
    RESULTS[project] = comparison
    missed_unevaluated, unexpected_unevaluated = compare_unevaluated(
        unevaluated_labels_in(root),
        [actual_unevaluated(item, root) for item in run.result.unevaluated],
    )

    assert bool(run.result.problems) is (root / PARSE_ERRORS_EXPECTED).exists()
    assert [str(item) for item in comparison.unexpected] == [], "false positives"
    assert [str(item) for item in comparison.missed] == [], "missed findings"
    assert comparison.wrongly_marked() == []
    assert [str(item) for item in unexpected_unevaluated] == [], "wrongly not evaluated"
    assert [str(item) for item in missed_unevaluated] == [], "wrongly evaluated"
