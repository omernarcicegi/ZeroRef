"""Byte-level views of C source that hide comments and string literals."""

import re

_KEPT = rb"[^\n]"
_BLANK = b" "

# Comments, including one left open at the end of the file, and string and
# character literals.
COMMENT_OR_STRING = re.compile(
    rb"/\*.*?\*/|/\*.*|//[^\n]*|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", re.DOTALL
)
COMMENT_START = b"/"


def blank(raw: bytes, hidden: re.Pattern[bytes] = COMMENT_OR_STRING) -> bytes:
    """``raw`` with what ``hidden`` matches turned into spaces, keeping every offset and line."""
    return hidden.sub(lambda match: re.sub(_KEPT, _BLANK, match.group()), raw)


def blank_comments(raw: bytes) -> bytes:
    """``raw`` with its comments turned into spaces and its string literals kept."""
    return COMMENT_OR_STRING.sub(
        lambda match: (
            re.sub(_KEPT, _BLANK, match.group())
            if match.group().startswith(COMMENT_START)
            else match.group()
        ),
        raw,
    )


# A preprocessor directive, with the lines that backslashes continue it onto.
# A backslash before CR LF continues the line too, as the compiler reads it.
_DIRECTIVE = re.compile(rb"^[ \t]*#(?:[^\n\\]|\\(?:\r\n|[\s\S]))*", re.MULTILINE)


def directive_ranges(raw: bytes) -> list[tuple[int, int]]:
    """The byte ranges of the preprocessor directives of C source ``raw``, in order."""
    return [match.span() for match in _DIRECTIVE.finditer(blank(raw))]
