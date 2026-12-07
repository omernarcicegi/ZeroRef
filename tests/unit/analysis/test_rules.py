import os
import sys
from pathlib import Path

import pytest

from tests.builders import workspace
from zeroref.analysis.rules import AnalysisPolicy, ReportScope, report_scope
from zeroref.errors import ConfigError
from zeroref.model import RuleId

REPORT_RULES = {
    RuleId.UNUSED_MEMBER,
    RuleId.WRITE_ONLY_MEMBER,
    RuleId.UNUSED_GLOBAL,
    RuleId.WRITE_ONLY_GLOBAL,
    RuleId.UNUSED_STATIC,
    RuleId.WRITE_ONLY_STATIC,
}


def test_the_rules_for_members_and_variables_are_on_by_default(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {})

    policy = AnalysisPolicy.from_config(ws.config)

    assert policy.enabled_rules == REPORT_RULES


def test_rules_can_be_turned_off_but_later_rules_not_yet_on(tmp_path: Path) -> None:
    settings = {"rules": {"unused-global": False, "unused-function": True}}
    ws = workspace(tmp_path, {}, settings)

    policy = AnalysisPolicy.from_config(ws.config)

    assert policy.enabled_rules == REPORT_RULES - {RuleId.UNUSED_GLOBAL}


def test_keep_names_come_from_the_configuration(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {}, {"keep": {"names": ["debug*"]}})

    policy = AnalysisPolicy.from_config(ws.config)

    assert [item.pattern for item in policy.keep_names] == ["debug*"]


TREE = ("app/main.c", "app/legacy/old.c", "lib/util.c")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    for name in TREE:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("", encoding="utf-8")
    return tmp_path


def covered(scope: ReportScope, tree: Path) -> list[str]:
    """The files of the tree whose symbols the scope reports."""
    return [
        name for name in TREE if scope.contains(os.path.normcase(os.path.realpath(tree / name)))
    ]


def test_a_scope_without_paths_reports_everything(tree: Path) -> None:
    assert covered(ReportScope(), tree) == list(TREE)


@pytest.mark.parametrize(
    ("include", "exclude", "expected"),
    [
        (["app"], [], ["app/main.c", "app/legacy/old.c"]),
        ([], ["app/legacy/"], ["app/main.c", "lib/util.c"]),
        (["app"], ["app/legacy"], ["app/main.c"]),
        (["app/main.c", "lib"], [], ["app/main.c", "lib/util.c"]),
        ([], ["*/leg*"], ["app/main.c", "lib/util.c"]),
        ([], ["**/*.c"], []),
        (["lib/../app/legacy"], [], ["app/legacy/old.c"]),
        ([os.path.join("app", "leg*")], [], ["app/legacy/old.c"]),
        ([], ["APP/LEG*"], ["app/main.c", "lib/util.c"]),
    ],
    ids=[
        "a folder included",
        "a folder excluded",
        "a folder excluded inside an included one",
        "a file and a folder included",
        "a glob",
        "a glob of every file",
        "a path through another folder",
        "a glob with the separator of the system",
        "a glob in other case",
    ],
)
def test_paths_limit_the_report_to_what_is_in_them(
    tree: Path, include: list[str], exclude: list[str], expected: list[str]
) -> None:
    assert covered(report_scope(include, exclude, tree), tree) == expected


def test_an_absolute_path_does_not_depend_on_the_base(tree: Path) -> None:
    scope = report_scope([str(tree / "lib")], [], tree / "app")

    assert covered(scope, tree) == ["lib/util.c"]


def test_an_absolute_glob_does_not_depend_on_the_base(tree: Path) -> None:
    scope = report_scope([os.path.join(str(tree), "l*")], [], tree / "app")

    assert covered(scope, tree) == ["lib/util.c"]


@pytest.mark.skipif(sys.platform == "win32", reason="links need extra rights on Windows")
@pytest.mark.parametrize("glob", ["link/l*", "{tmp}/link/l*"], ids=["relative", "absolute"])
def test_a_glob_through_a_link_matches_the_real_paths(tmp_path: Path, glob: str) -> None:
    # Facts hold real paths; a folder may be reached through a link, as /var is on macOS.
    tree = tmp_path / "real"
    for name in TREE:
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text("", encoding="utf-8")
    (tmp_path / "link").symlink_to(tree)

    scope = report_scope([glob.format(tmp=tmp_path)], [], tmp_path)

    assert covered(scope, tree) == ["lib/util.c"]


def test_a_glob_of_escaped_characters_only_names_one_path(tree: Path) -> None:
    assert covered(report_scope(["li[b]"], [], tree), tree) == ["lib/util.c"]


def test_a_glob_with_a_wildcard_right_after_the_root_matches(tree: Path) -> None:
    real = tree.resolve()
    glob = os.path.join(real.parts[0], "*", *real.parts[2:], "lib")

    assert covered(report_scope([glob], [], tree), tree) == ["lib/util.c"]


def test_a_glob_through_a_parent_folder_after_a_wildcard_matches(tree: Path) -> None:
    assert covered(report_scope(["app/*/../../lib"], [], tree), tree) == ["lib/util.c"]


def test_an_existing_path_with_glob_characters_names_itself(tmp_path: Path) -> None:
    source = tmp_path / "lib[old]" / "util.c"
    source.parent.mkdir()
    source.write_text("", encoding="utf-8")
    (tmp_path / "libo").mkdir()

    scope = report_scope(["lib[old]"], [], tmp_path)

    assert scope.contains(os.path.normcase(os.path.realpath(source)))
    assert not scope.contains(os.path.normcase(os.path.realpath(tmp_path / "libo" / "util.c")))


def test_paths_that_hold_no_given_file_are_named(tree: Path) -> None:
    scope = report_scope(["app", "x*"], ["lib", "y*"], tree)
    files = [
        os.path.normcase(os.path.realpath(tree / name)) for name in ("app/main.c", "lib/util.c")
    ]

    empty = scope.paths_holding_none(files)

    assert [(item.option, item.given) for item in empty] == [
        ("--include", "x*"),
        ("--exclude", "y*"),
    ]


@pytest.mark.parametrize("path", ["missing", "app/missing.c"])
def test_a_path_without_wildcards_must_exist(tree: Path, path: str) -> None:
    with pytest.raises(ConfigError, match=f"--exclude {path}: no such file or folder"):
        report_scope([], [path], tree)


@pytest.mark.parametrize("path", ["", "app/[", "app/x**"])
def test_a_malformed_path_is_an_error(tree: Path, path: str) -> None:
    with pytest.raises(ConfigError, match="--include"):
        report_scope([path], [], tree)


def test_a_scope_is_limited_only_with_paths(tree: Path) -> None:
    assert (ReportScope().is_limited, report_scope([], ["app"], tree).is_limited) == (False, True)
