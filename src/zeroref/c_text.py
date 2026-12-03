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
