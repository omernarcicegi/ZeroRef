import pytest

from zeroref.globs import GlobError, compile_glob, is_absolute_pattern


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
    ],
)
def test_glob_matching(pattern: str, path: str, expected: bool) -> None:
    glob = compile_glob(pattern)

    assert glob.matches(path) is expected


@pytest.mark.parametrize(
    "pattern",
    ["", "src//a.c", "src/", "a**/b", "src\\a.c", "file[0-9.c", "x[]"],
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
