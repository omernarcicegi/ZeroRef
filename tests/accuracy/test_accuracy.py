"""The findings on hand-labeled fixture projects match their labels exactly.

Each folder below ``tests/fixtures/accuracy`` is a workspace with a
``zeroref.toml``. Its sources say which findings to expect with
``zr-expect:`` comments (see ``labels.py``); every other declaration is
expected to have none.
"""

import shutil
from pathlib import Path

import pytest

from tests.accuracy.conftest import RESULTS
from tests.accuracy.labels import actual, compare, labels_in
from zeroref.config.loader import load_config
from zeroref.pipeline import run_analysis

FIXTURES = Path(__file__).parents[1] / "fixtures" / "accuracy"
PROJECTS = sorted(path.name for path in FIXTURES.iterdir() if path.is_dir())


@pytest.mark.parametrize("project", PROJECTS)
def test_findings_match_the_labels(project: str, tmp_path: Path) -> None:
    root = tmp_path / project
    shutil.copytree(FIXTURES / project, root)

    run = run_analysis(load_config(root / "zeroref.toml"), workers=1)
    comparison = compare(labels_in(root), [actual(item, root) for item in run.result.findings])
    RESULTS[project] = comparison

    assert run.result.problems == ()
    assert [str(item) for item in comparison.unexpected] == [], "false positives"
    assert [f"{item.file}:{item.line}: {item.rule}" for item in comparison.missed] == [], (
        "missed findings"
    )
    assert comparison.wrongly_marked() == []
