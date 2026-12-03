"""Declarations that the user keeps on purpose.

A ``zeroref:keep`` comment keeps the declaration on its line from every rule,
and ``zeroref:keep(<rule>, ...)`` from the rules it names. A marker alone on
its line keeps the declaration on the next line instead. Configured name
globs keep every declaration whose name they match.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from zeroref.globs import Glob
from zeroref.model import RuleId, SymbolDecl

_NEWLINE = b"\n"
_RULE_SEPARATOR = ","
# String literals are matched too, only so that a marker inside one is skipped.
_COMMENT_OR_STRING = re.compile(
    rb"/\*.*?\*/|/\*.*|//[^\n]*|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", re.DOTALL
)
_COMMENT_START = b"/"
_MARKER = re.compile(rb"zeroref:keep(?:\(([^)\n]*)\)|(?![\w(-]))")
_RULES = {rule.value: rule for rule in RuleId}


@dataclass(frozen=True, slots=True)
class KeepMarker:
    rules: frozenset[RuleId] | None  # None keeps from every rule
    own_line: bool = True  # no code before or after the comment
    unknown_rules: tuple[str, ...] = ()  # names in the marker that are no rule

    def covers(self, rule: RuleId) -> bool:
        return self.rules is None or rule in self.rules


def find_keep_markers(raw: bytes) -> dict[int, KeepMarker]:
    """The keep markers in the comments of a C file, by the 1-based line where the comment ends."""
    markers: dict[int, KeepMarker] = {}
    for token in _COMMENT_OR_STRING.finditer(raw):
        if not token.group().startswith(_COMMENT_START):
            continue
        line_start = raw.rfind(_NEWLINE, 0, token.start()) + 1
        line_end = raw.find(_NEWLINE, token.end())
        after = raw[token.end() : line_end if line_end >= 0 else len(raw)]
        own_line = not raw[line_start : token.start()].strip() and not after.strip()
        # A block comment above a declaration keeps it, wherever in the block the marker is.
        end_line = raw.count(_NEWLINE, 0, token.end()) + 1
        for marker in _MARKER.finditer(raw, token.start(), token.end()):
            markers[end_line] = _marker(marker.group(1), own_line=own_line)
    return markers


def is_kept(
    decl: SymbolDecl,
    rule: RuleId,
    markers: Mapping[int, KeepMarker],
    keep_globs: Sequence[Glob],
) -> bool:
    """True if a marker in the file of ``decl`` or a name glob keeps it from ``rule``."""
    line = decl.span.start.line
    same_line, line_above = markers.get(line), markers.get(line - 1)
    if same_line is not None and same_line.covers(rule):
        return True
    if line_above is not None and line_above.own_line and line_above.covers(rule):
        return True
    return any(glob.matches(decl.name) for glob in keep_globs)


def _marker(arguments: bytes | None, *, own_line: bool) -> KeepMarker:
    if arguments is None:
        return KeepMarker(None, own_line)
    names = [item.strip() for item in arguments.decode("ascii", "replace").split(_RULE_SEPARATOR)]
    rules = frozenset(_RULES[name] for name in names if name in _RULES)
    unknown = tuple(name for name in names if name and name not in _RULES)
    return KeepMarker(rules, own_line, unknown)
