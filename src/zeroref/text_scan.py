"""Names mentioned in text that libclang does not parse.

Assembly and linker command files, inline assembly, pragmas, conditional
directives and code in inactive preprocessor branches can all keep a symbol
alive. The scan works on bytes and never decodes, so files in any encoding
are read alike.
"""

import bisect
import os
import re
import sys
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from zeroref.c_text import blank, blank_comments
from zeroref.discovery import SourceSet
from zeroref.files import read_source
from zeroref.model import FileKind, FileRole, SourcePos, SourceSpan


class MentionKind(StrEnum):
    ASM = "asm"
    LINKER_CMD = "linker_cmd"
    PRAGMA = "pragma"
    PP_DIRECTIVE = "pp_directive"
    INACTIVE = "inactive"


@dataclass(frozen=True, slots=True)
class Mention:
    name: str  # as written
    kind: MentionKind
    pos: SourcePos
    pragma: str | None = None  # for PRAGMA, its name, such as "RETAIN"
    member_access: bool = False  # for INACTIVE, written after "." or "->"
    in_assembler: bool = False  # written in assembler syntax, where C names may carry "_"


_ALL_KINDS = frozenset(MentionKind)


@dataclass(frozen=True, slots=True)
class MentionIndex:
    by_name: Mapping[str, tuple[Mention, ...]]

    def names(self) -> Collection[str]:
        return self.by_name.keys()

    def mentions(
        self, name: str, kinds: Collection[MentionKind] = _ALL_KINDS
    ) -> tuple[Mention, ...]:
        return tuple(item for item in self.by_name.get(name, ()) if item.kind in kinds)


_C_KINDS = frozenset({FileKind.C_SOURCE, FileKind.HEADER, FileKind.CLA_SOURCE})
_TEXT_KINDS = {FileKind.ASM: MentionKind.ASM, FileKind.LINKER_CMD: MentionKind.LINKER_CMD}

_NEWLINE = b"\n"
# In TI assembly ";" starts a comment anywhere and "*" in the first column.
_ASM_HIDDEN = re.compile(rb";[^\n]*|^\*[^\n]*|\"[^\"\n]*\"", re.MULTILINE)
_LINKER_HIDDEN = re.compile(rb"/\*.*?\*/|/\*.*|//[^\n]*|\"[^\"\n]*\"", re.DOTALL)
_C_NAME = re.compile(rb"(?<!\w)[A-Za-z_]\w*")
# Assembly directives and section names start with "."; numbers are not names.
_TEXT_NAME = re.compile(rb"(?<![\w.$])[A-Za-z_]\w*")
_DIRECTIVE = re.compile(
    # A backslash before LF or CR LF continues the directive on the next line.
    rb"^[ \t]*#[ \t]*(if|ifdef|ifndef|elif|elifdef|elifndef|pragma)\b"
    rb"((?:[^\n\\]|\\(?:\r\n|[\s\S]))*)",
    re.MULTILINE,
)
_PRAGMA_DIRECTIVE = b"pragma"
_INCLUDE = re.compile(rb"^[ \t]*#[ \t]*include[ \t]*[<\"]([^>\"\n]+)[>\"]", re.MULTILINE)
_FOLDERS = re.compile(r"[/\\]")
_PRAGMA_TARGET = re.compile(rb"[ \t]*(\w+)[ \t]*\([ \t]*([A-Za-z_]\w*)")
_DEFINED = b"defined"
_MEMBER_ACCESS = re.compile(rb"(?:\.|->)\s*\Z")
# How far back to look for "." or "->" before a name in inactive code.
_ACCESS_LOOKBEHIND = 64
_ASSEMBLER_PREFIX = "_"
# An inline assembly statement and the string literals that make up its code.
_INLINE_ASM = re.compile(
    rb"(?<![\w$])(?:__asm__|__asm|asm)\s*(?:(?:volatile|__volatile__)\s*)?\("
    rb"((?:\s*\"(?:\\.|[^\"\\\n])*\")+)"
)
_STRING_LITERAL = re.compile(rb"\"((?:\\.|[^\"\\\n])*)\"")
_ESCAPE = re.compile(rb"\\.")


class _LineIndex:
    def __init__(self, code: bytes) -> None:
        self._starts = [0]
        self._starts.extend(match.end() for match in re.finditer(_NEWLINE, code))

    def position(self, path: str, offset: int) -> SourcePos:
        line = bisect.bisect_right(self._starts, offset)
        return SourcePos(path, offset, line, offset - self._starts[line - 1] + 1)


def scan_text_mentions(
    source_set: SourceSet,
    inactive: Mapping[str, Sequence[SourceSpan]],
    files_read: Collection[str],
) -> MentionIndex:
    """Mentions in the files of ``source_set`` and in the ``inactive`` ranges, by path.

    ``files_read`` are the files that the analyzed units read. Inactive code as a
    whole are a source that only other build configurations compile, and a file
    that some source includes but no analyzed unit read, such as a header that
    only such a source or an inactive branch includes.
    """
    by_name: dict[str, list[Mention]] = {}
    unbuilt = {_normalized(path) for path in source_set.other_configuration_files}
    # Inactive ranges also come from headers outside the source set, so their
    # role is asked of the classifier.
    c_paths = {path for path in inactive if source_set.role_of(Path(path)) is not FileRole.EXCLUDED}
    for source in source_set.files:
        if source.role is FileRole.EXCLUDED:
            continue
        path = _normalized(source.path)
        if source.kind in _C_KINDS:
            c_paths.add(path)
            continue
        for mention in _text_mentions(path, _TEXT_KINDS[source.kind]):
            _add(by_name, mention)
    sources = {path: read_source(path) for path in sorted(c_paths)}
    included = {name for raw in sources.values() for name in _included_names(raw)}
    for path, raw in sources.items():
        whole = path in unbuilt or (path not in files_read and os.path.basename(path) in included)
        for mention in _c_mentions(path, raw, inactive.get(path, ()), whole=whole):
            _add(by_name, mention)
    return MentionIndex({name: tuple(found) for name, found in by_name.items()})


def _add(by_name: dict[str, list[Mention]], mention: Mention) -> None:
    by_name.setdefault(mention.name, []).append(mention)
    # The TI COFF ABI prefixes C names with an underscore.
    name = mention.name
    if mention.in_assembler and name.startswith(_ASSEMBLER_PREFIX) and len(name) > 1:
        by_name.setdefault(name[1:], []).append(mention)


def _text_mentions(path: str, kind: MentionKind) -> Iterator[Mention]:
    hidden = _ASM_HIDDEN if kind is MentionKind.ASM else _LINKER_HIDDEN
    code = blank(read_source(path), hidden)
    lines = _LineIndex(code)
    for match in _TEXT_NAME.finditer(code):
        yield Mention(
            _name(match.group()), kind, lines.position(path, match.start()), in_assembler=True
        )


def _included_names(raw: bytes) -> Iterator[str]:
    """The file names, without folders and as the system compares them, that ``raw`` includes."""
    for match in _INCLUDE.finditer(blank_comments(raw)):
        name = _FOLDERS.split(match.group(1).decode("ascii", "replace"))[-1]
        yield os.path.normcase(name)


def _c_mentions(
    path: str, raw: bytes, inactive: Sequence[SourceSpan], *, whole: bool
) -> Iterator[Mention]:
    """Mentions in a C file; with ``whole``, the file is inactive code from start to end."""
    code = blank(raw)
    lines = _LineIndex(code)
    asm_kind = MentionKind.INACTIVE if whole else MentionKind.ASM
    yield from _inline_asm_mentions(path, raw, lines, asm_kind)
    ranges = [(0, len(code))] if whole else _merged(inactive)
    conditions: list[tuple[int, int]] = []
    for directive in _DIRECTIVE.finditer(code):
        name, start = directive.group(1), directive.start()
        if name != _PRAGMA_DIRECTIVE:
            conditions.append((start, directive.end()))
            yield from _condition_mentions(path, code, lines, directive)
        elif not _inside(ranges, start):
            yield from _pragma_mentions(path, lines, directive)
    for start, end in ranges:
        for match in _C_NAME.finditer(code, start, end):
            if _inside(conditions, match.start()):
                continue
            before = code[max(0, match.start() - _ACCESS_LOOKBEHIND) : match.start()]
            yield Mention(
                _name(match.group()),
                MentionKind.INACTIVE,
                lines.position(path, match.start()),
                member_access=_MEMBER_ACCESS.search(before) is not None,
            )


def _inline_asm_mentions(
    path: str, raw: bytes, lines: _LineIndex, kind: MentionKind
) -> Iterator[Mention]:
    """Names in the code of inline assembly statements, which C code never sees used."""
    code = blank_comments(raw)
    for statement in _INLINE_ASM.finditer(code):
        for literal in _STRING_LITERAL.finditer(code, statement.start(1), statement.end(1)):
            # Escapes such as "\n" would otherwise glue a letter to the next name.
            text = blank(code[literal.start(1) : literal.end(1)], _ESCAPE)
            for match in _TEXT_NAME.finditer(text):
                position = lines.position(path, literal.start(1) + match.start())
                yield Mention(_name(match.group()), kind, position, in_assembler=True)


def _condition_mentions(
    path: str, code: bytes, lines: _LineIndex, directive: re.Match[bytes]
) -> Iterator[Mention]:
    # Clang counts the evaluated conditions of an inactive branch as inactive
    # code too, so every condition is a directive mention wherever it is.
    for match in _C_NAME.finditer(code, directive.start(2), directive.end(2)):
        if match.group() != _DEFINED:
            yield Mention(
                _name(match.group()), MentionKind.PP_DIRECTIVE, lines.position(path, match.start())
            )


def _pragma_mentions(path: str, lines: _LineIndex, directive: re.Match[bytes]) -> Iterator[Mention]:
    target = _PRAGMA_TARGET.match(directive.group(2))
    if target is None:  # a pragma without a symbol, or one naming the next declaration
        return
    offset = directive.start(2) + target.start(2)
    yield Mention(
        _name(target.group(2)),
        MentionKind.PRAGMA,
        lines.position(path, offset),
        pragma=_name(target.group(1)),
    )


def _merged(spans: Sequence[SourceSpan]) -> list[tuple[int, int]]:
    """The byte ranges of ``spans``, sorted, with overlaps joined.

    Spans of several configurations can overlap.
    """
    merged: list[tuple[int, int]] = []
    for start, end in sorted((item.start.offset, item.end_offset) for item in spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _inside(ranges: Sequence[tuple[int, int]], offset: int) -> bool:
    """True if ``offset`` lies in one of the sorted, disjoint ``ranges``."""
    position = bisect.bisect_right(ranges, (offset, sys.maxsize)) - 1
    return position >= 0 and offset < ranges[position][1]


def _name(raw: bytes) -> str:
    return raw.decode("ascii")  # the name patterns match ASCII only


def _normalized(path: Path) -> str:
    return os.path.normcase(os.path.realpath(path))
