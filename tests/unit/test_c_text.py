from zeroref.c_text import directive_ranges


def covered(raw: bytes) -> list[bytes]:
    return [raw[start:end] for start, end in directive_ranges(raw)]


def test_a_directive_runs_to_the_end_of_its_line() -> None:
    assert covered(b"int a;\n  #pragma RETAIN(a)\nint b;\n") == [b"  #pragma RETAIN(a)"]


def test_a_backslash_continues_a_directive_on_the_next_line() -> None:
    raw = b"#define SUM(x) \\\n    ((x) + total)\nint total;\n"

    assert covered(raw) == [b"#define SUM(x) \\\n    ((x) + total)"]


def test_a_backslash_continues_a_directive_over_a_windows_line_end() -> None:
    raw = b"#define SUM(x) \\\r\n    ((x) + total)\r\nint total;\r\n"

    assert covered(raw) == [b"#define SUM(x) \\\r\n    ((x) + total)\r"]


def test_a_hash_in_a_comment_or_string_starts_no_directive() -> None:
    raw = b'/*\n#define A 1\n*/\nconst char *s = "\\\n#x";\n'

    assert covered(raw) == []
