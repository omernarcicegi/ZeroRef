import pytest

from zeroref.globs import (
    GlobError,
    compile_glob,
    escape_glob,
    is_absolute_pattern,
    split_static_prefix,
)


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("**/*.c", "main.c", True),
        ("**/*.c", "src/app/main.c", True),
        ("*.c", "src/main.c", False),
        ("src/**", "src/a/b.h", True),
        ("src/**", "other/a.h", False),
        ("a/**/b.c", "a/b.c", True),
        ("a/**/b.c", "a/x/y/b.c", True),
        ("**/driverlib/**", "/opt/ti/driverlib/adc.h", True),
        ("**/driverlib/**", "mydriverlib/adc.h", False),
        ("RSVD*", "rsvd_1", True),
        ("file?.c", "file1.c", True),
        ("file?.c", "file12.c", False),
        ("file[0-9].c", "file7.c", True),
        ("file[!0-9].c", "file7.c", False),
        ("C:/ti/**/*.h", "c:/ti/x/y.h", True),
        ("/abs/*.c", "/abs/main.c", True),
        ("//server/share/*.c", "//server/share/a.c", True),
    ],
)
def test_glob_matching(pattern: str, path: str, expected: bool) -> None:
    glob = compile_glob(pattern)

    assert glob.matches(path) is expected


@pytest.mark.parametrize(
    "pattern",
    ["", "src//a.c", "src/", "a**/b", "src\\a.c", "file[0-9.c", "x[]", "///x"],
)
def test_invalid_patterns_are_rejected(pattern: str) -> None:
    with pytest.raises(GlobError):
        compile_glob(pattern)


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [("/opt/ti/*.h", True), ("C:/ti/*.h", True), ("src/*.c", False), ("**/x", False)],
)
def test_absolute_pattern_detection(pattern: str, expected: bool) -> None:
    assert is_absolute_pattern(pattern) is expected


def test_escaped_text_matches_only_itself() -> None:
    glob = compile_glob(escape_glob("/ws [v2]/a*?.c"))

    assert glob.matches("/ws [v2]/a*?.c")
    assert not glob.matches("/ws v/aXY.c")


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        ("/abs/src/*.c", ("/abs/src", "*.c")),
        ("/abs/file.c", ("/abs/file.c", "")),
        ("/abs/file[0-9].c", ("/abs", "file[0-9].c")),
        ("app/main.c", ("app/main.c", "")),
        ("/*.c", ("/", "*.c")),
        ("C:/*.c", ("C:/", "*.c")),
        ("C:/ti/**/x.h", ("C:/ti", "**/x.h")),
        ("//server/share/**", ("//server/share", "**")),
        (escape_glob("/ws [v2]") + "/src/*.c", ("/ws [v2]/src", "*.c")),
    ],
)
def test_static_prefix_is_the_directory_to_walk(pattern: str, expected: tuple[str, str]) -> None:
    assert split_static_prefix(pattern) == expected
