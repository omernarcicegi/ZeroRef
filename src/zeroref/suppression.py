"""Declarations that the user keeps on purpose.

A ``zeroref:keep`` comment keeps the declaration on its line from every rule,
and ``zeroref:keep(<rule>, ...)`` from the rules it names. A marker alone on
its line keeps the declaration on the next line instead. Configured name
globs keep every declaration whose name they match.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from zeroref.c_text import COMMENT_OR_STRING, COMMENT_START
from zeroref.globs import Glob
from zeroref.model import RuleId, SymbolDecl

_NEWLINE = b"\n"
_RULE_SEPARATOR = ","
_MARKER = re.compile(rb"zeroref:keep(?:\(([^)\n]*)\)|(?![\w(-]))")
_RULES = {rule.value: rule for rule in RuleId}


@dataclass(frozen=True, slots=True)
class KeepMarker:
    rules: frozenset[RuleId] | None  # None keeps from every rule
    own_line: bool = True  # no code before or after the comment
    unknown_rules: tuple[str, ...] = ()  # names in the marker that are no rule

    def covers(self, rule: RuleId) -> bool:
        return self.rules is None or rule in self.rules

    def merged(self, other: "KeepMarker") -> "KeepMarker":
        """The marker that keeps whatever either of the two keeps."""
        rules = None if self.rules is None or other.rules is None else self.rules | other.rules
        return KeepMarker(rules, self.own_line, self.unknown_rules + other.unknown_rules)


@dataclass(frozen=True, slots=True)
class UnknownKeepRule:
    """A name in a keep marker that is no rule, most likely a typo that keeps nothing."""

    path: str
    line: int
    rule: str


def find_keep_markers(raw: bytes) -> dict[int, KeepMarker]:
    """The keep markers in the comments of a C file, by the 1-based line where the comment ends."""
    markers: dict[int, KeepMarker] = {}
    # String literals are matched too, only so that a marker inside one is skipped.
    for token in COMMENT_OR_STRING.finditer(raw):
        if not token.group().startswith(COMMENT_START):
            continue
        line_start = raw.rfind(_NEWLINE, 0, token.start()) + 1
        line_end = raw.find(_NEWLINE, token.end())
        after = raw[token.end() : line_end if line_end >= 0 else len(raw)]
        own_line = not raw[line_start : token.start()].strip() and not after.strip()
        # A block comment above a declaration keeps it, wherever in the block the marker is.
        end_line = raw.count(_NEWLINE, 0, token.end()) + 1
        for match in _MARKER.finditer(raw, token.start(), token.end()):
            marker = _marker(match.group(1), own_line=own_line)
            existing = markers.get(end_line)
            markers[end_line] = marker if existing is None else existing.merged(marker)
    return markers


def is_kept(
    decl: SymbolDecl,
    rule: RuleId,
    markers: Mapping[int, KeepMarker],
    keep_globs: Sequence[Glob],
) -> bool:
    """True if a marker in the file of ``decl`` or a name glob keeps it from ``rule``."""
    # A declaration can run over several lines, such as a return type above the name.
    first_line = min(decl.extent.start.line, decl.span.start.line)
    for line in range(first_line, decl.span.start.line + 1):
        marker = markers.get(line)
        if marker is not None and marker.covers(rule):
            return True
    above = markers.get(first_line - 1)
    if above is not None and above.own_line and above.covers(rule):
        return True
    return any(glob.matches(decl.name) for glob in keep_globs)


def _marker(arguments: bytes | None, *, own_line: bool) -> KeepMarker:
    if arguments is None:
        return KeepMarker(None, own_line)
    text = arguments.decode("ascii", "replace")
    names = [item.strip() for item in text.split(_RULE_SEPARATOR) if item.strip()]
    if not names:  # "zeroref:keep()" reads as a plain marker
        return KeepMarker(None, own_line)
    rules = frozenset(_RULES[name] for name in names if name in _RULES)
    return KeepMarker(rules, own_line, tuple(name for name in names if name not in _RULES))
