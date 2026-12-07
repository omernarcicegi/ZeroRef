"""Glob patterns for paths and symbol names.

Patterns use ``/`` as the separator and support ``*``, ``?``, ``[...]``
(``[!...]`` negates) and ``**`` as a whole segment for any number of
directories. Matching ignores case on every platform so that a Windows
workstation and a Linux CI runner produce the same report.
"""

import re
from dataclasses import dataclass

_DOUBLE_STAR = "**"
_ANY_DIRECTORIES = "(?:[^/]*/)*"
_WINDOWS_DRIVE = re.compile(r"[A-Za-z]:/")
_WINDOWS_DRIVE_ONLY = re.compile(r"[A-Za-z]:")
_UNC_PREFIX = "//"
_GLOB_CHARACTERS = frozenset("*?[")


class GlobError(ValueError):
    """Raised for a malformed glob pattern."""


@dataclass(frozen=True, slots=True)
class Glob:
    pattern: str
    regex: re.Pattern[str]

    def matches(self, path: str) -> bool:
        return self.regex.fullmatch(path) is not None


def is_absolute_pattern(pattern: str) -> bool:
    return pattern.startswith("/") or _WINDOWS_DRIVE.match(pattern) is not None


def has_wildcards(text: str) -> bool:
    return any(char in _GLOB_CHARACTERS for char in text)


def escape_glob(text: str) -> str:
    """Make every character of ``text`` match literally, e.g. a path containing ``[``."""
    return "".join(f"[{char}]" if char in _GLOB_CHARACTERS else char for char in text)


def split_static_prefix(pattern: str) -> tuple[str, str]:
    """Split an absolute pattern into the directory to walk and the remaining glob.

    A pattern without wildcards returns itself and an empty remainder.
    """
    segments = pattern.split("/")
    literals: list[str] = []
    for segment in segments:
        literal = _literal_segment(segment)
        if literal is None:
            break
        literals.append(literal)
    base = "/".join(literals)
    # "C:" alone would mean the current directory of drive C, not its root.
    if not base or _WINDOWS_DRIVE_ONLY.fullmatch(base):
        base += "/"
    return base, "/".join(segments[len(literals) :])


def compile_glob(pattern: str) -> Glob:
    if not pattern:
        raise GlobError("empty pattern")
    if "\\" in pattern:
        raise GlobError(f"'{pattern}': use '/' as the path separator")
    segments = pattern.split("/")
    parts: list[str] = []
    for index, segment in enumerate(segments):
        is_last = index == len(segments) - 1
        if not segment and not _is_root_segment(pattern, index):
            raise GlobError(f"'{pattern}': empty path segment")
        if segment == _DOUBLE_STAR:
            parts.append(".*" if is_last else _ANY_DIRECTORIES)
            continue
        if _DOUBLE_STAR in segment:
            raise GlobError(f"'{pattern}': '**' must be a whole path segment")
        parts.append(_translate_segment(segment, pattern) + ("" if is_last else "/"))
    return Glob(pattern, re.compile("".join(parts), re.IGNORECASE))


def _is_root_segment(pattern: str, index: int) -> bool:
    """Empty leading segments of a POSIX root ``/x`` or a UNC path ``//server/share``."""
    if index == 0:
        return pattern.startswith("/")
    return index == 1 and pattern.startswith(_UNC_PREFIX)


def _literal_segment(segment: str) -> str | None:
    """Return the text a segment matches if it has no wildcards (``[c]`` escapes allowed)."""
    characters: list[str] = []
    index = 0
    while index < len(segment):
        char = segment[index]
        if char in "*?":
            return None
        if char == "[":
            is_escape = index + 2 < len(segment) and segment[index + 2] == "]"
            if not is_escape or segment[index + 1] == "!":
                return None
            characters.append(segment[index + 1])
            index += 3
            continue
        characters.append(char)
        index += 1
    return "".join(characters)


def _translate_segment(segment: str, pattern: str) -> str:
    parts: list[str] = []
    index = 0
    while index < len(segment):
        char = segment[index]
        if char == "*":
            parts.append("[^/]*")
        elif char == "?":
            parts.append("[^/]")
        elif char == "[":
            end = segment.find("]", index + 1)
            if end == -1:
                raise GlobError(f"'{pattern}': unclosed '['")
            parts.append(_translate_class(segment[index + 1 : end], pattern))
            index = end
        else:
            parts.append(re.escape(char))
        index += 1
    return "".join(parts)


def _translate_class(body: str, pattern: str) -> str:
    negate = body.startswith("!")
    if negate:
        body = body[1:]
    if not body:
        raise GlobError(f"'{pattern}': empty character class")
    escaped = "".join(char if char == "-" else re.escape(char) for char in body)
    return f"[^/{escaped}]" if negate else f"[{escaped}]"
