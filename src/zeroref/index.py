"""One view of the facts of every translation unit, project and configuration.

A header seen by many translation units yields the same symbols and
references in each of them; the index keeps one of each. Facts are added one
unit at a time, so they need not all be held in memory at once.
"""

import dataclasses
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from zeroref.config.schema import WorkspaceConfig
from zeroref.discovery import SourceSet
from zeroref.files import read_source
from zeroref.globs import Glob, compile_glob
from zeroref.model import (
    AccessKind,
    FileRole,
    LayoutReason,
    LostMention,
    ParseDiagnostic,
    PositionalInit,
    Reference,
    SourceSpan,
    SymbolAttribute,
    SymbolDecl,
    SymbolKind,
    TranslationUnitFacts,
)
from zeroref.suppression import KeepMarker, find_keep_markers
from zeroref.text_scan import Mention, MentionIndex, MentionKind

_SCOPE_SEPARATOR = "::"
# Member attributes that make the layout of the whole record matter.
_ATTRIBUTE_REASONS = {
    SymbolAttribute.VOLATILE: LayoutReason.VOLATILE,
    SymbolAttribute.BITFIELD: LayoutReason.BITFIELD,
    SymbolAttribute.UNION_MEMBER: LayoutReason.UNION,
    SymbolAttribute.PACKED: LayoutReason.PACKED,
}
# Objects that assembly code can name: the ones with a linker symbol.
_LINKED_OBJECTS = frozenset({SymbolKind.GLOBAL, SymbolKind.STATIC})
_ASM = frozenset({MentionKind.ASM})
# Names that identify a record for the configured layout-sensitive patterns:
# its typedefs and its linker-visible instances, but not locals or parameters.
_NAMED_FOR_LAYOUT = _LINKED_OBJECTS | {SymbolKind.TYPEDEF}

_ReferenceKey = tuple[str, int, AccessKind]
_PlaceKey = tuple[str, int, int]


@dataclass(frozen=True, slots=True)
class UnitProblem:
    """A translation unit that was not fully seen, so uses in it may be missing."""

    project: str
    configuration: str
    main_file: str
    diagnostics: tuple[ParseDiagnostic, ...]
    failure: str | None = None  # why the unit could not be parsed at all


@dataclass(frozen=True, slots=True)
class _MergedFacts:
    declarations: Mapping[str, tuple[SymbolDecl, ...]]
    references: Mapping[str, tuple[Reference, ...]]
    positional_inits: Mapping[str, tuple[PositionalInit, ...]]
    layout_reasons: Mapping[str, frozenset[LayoutReason]]
    read_whole: frozenset[str]
    storage_sharers: Mapping[str, frozenset[str]]
    mentions: MentionIndex
    problems: tuple[UnitProblem, ...]
    lost_mentions: Mapping[str, tuple[LostMention, ...]] = dataclasses.field(default_factory=dict)


class SymbolIndex:
    """The merged symbols, references and layout facts of a workspace."""

    def __init__(self, facts: _MergedFacts, sources: SourceSet) -> None:
        self._declarations = facts.declarations
        self._symbols = tuple(
            _representative(facts.declarations[symbol_id])
            for symbol_id in sorted(facts.declarations)
        )
        self._references = facts.references
        self._positional_inits = facts.positional_inits
        self._layout_reasons = facts.layout_reasons
        self._read_whole = facts.read_whole
        self._storage_sharers = facts.storage_sharers
        self._mentions = facts.mentions
        self._problems = facts.problems
        self._lost_mentions = facts.lost_mentions
        self._sources = sources
        self._roles: dict[str, FileRole] = {}
        self._keep_markers: dict[str, dict[int, KeepMarker]] = {}

    def symbols(self) -> tuple[SymbolDecl, ...]:
        """One declaration of every symbol, its definition if there is one, by symbol id."""
        return self._symbols

    def declarations(self, symbol_id: str) -> tuple[SymbolDecl, ...]:
        """Every declaration of a symbol, by file and offset."""
        return self._declarations.get(symbol_id, ())

    def references(self, symbol_id: str) -> tuple[Reference, ...]:
        return self._references.get(symbol_id, ())

    def positional_inits(self, member_id: str) -> tuple[PositionalInit, ...]:
        return self._positional_inits.get(member_id, ())

    def layout_reasons(self, record_id: str) -> frozenset[LayoutReason]:
        """Why removing a member of the record could break code that relies on its layout."""
        return self._layout_reasons.get(record_id, frozenset())

    def is_read_whole(self, record_id: str) -> bool:
        """True if code reads every member of the record without naming them.

        It does where the record, or one holding it by value, is read as a
        value, and where the record goes whole out of sight of the analysis.
        """
        return record_id in self._read_whole

    def storage_shared_with(self, member_id: str) -> frozenset[str]:
        """Members of the other alternatives of every union that holds the member."""
        return self._storage_sharers.get(member_id, frozenset())

    def mentions(
        self, name: str, kinds: Collection[MentionKind] = frozenset(MentionKind)
    ) -> tuple[Mention, ...]:
        return self._mentions.mentions(name, kinds)

    def lost_uses(self, name: str, *, member: bool) -> tuple[SourceSpan, ...]:
        """Where ``name`` was written in code that clang dropped, by file and offset.

        A member is named after "." or "->", a variable is not.
        """
        return tuple(
            item.span for item in self._lost_mentions.get(name, ()) if item.member_access is member
        )

    def role_of(self, path: str) -> FileRole:
        role = self._roles.get(path)
        if role is None:
            role = self._roles[path] = self._sources.role_of(Path(path))
        return role

    def keep_markers(self, path: str) -> Mapping[int, KeepMarker]:
        markers = self._keep_markers.get(path)
        if markers is None:
            markers = self._keep_markers[path] = find_keep_markers(read_source(path))
        return markers

    @property
    def problems(self) -> tuple[UnitProblem, ...]:
        return self._problems

    @property
    def degraded(self) -> bool:
        """True if some unit was not fully seen, so any finding may be wrong."""
        return bool(self._problems)


class IndexBuilder:
    """Collects the facts of one unit after another into a ``SymbolIndex``."""

    def __init__(self, sources: SourceSet, config: WorkspaceConfig) -> None:
        self._sources = sources
        self._layout_sensitive = tuple(compile_glob(item) for item in config.layout_sensitive)
        self._declarations: dict[str, dict[tuple[str, int], SymbolDecl]] = {}
        self._references: dict[str, dict[_ReferenceKey, Reference]] = {}
        self._positional_inits: dict[str, dict[_PlaceKey, PositionalInit]] = {}
        self._signals: dict[str, set[LayoutReason]] = {}
        # The functions each record is handed to; None for no analyzed body.
        self._handed_to: dict[str, set[str | None]] = {}
        self._read_by_value: set[str] = set()
        self._inactive: dict[str, set[SourceSpan]] = {}
        self._files_read: set[str] = set()
        self._problems: list[UnitProblem] = []
        self._lost: dict[str, dict[tuple[str, int, bool], LostMention]] = {}

    def add(self, facts: TranslationUnitFacts) -> None:
        for symbol in facts.symbols:
            self._add_declaration(symbol)
        for reference in facts.references:
            self._add_reference(reference)
        for init in facts.positional_inits:
            self._add_positional_init(init)
        for signal in facts.layout_signals:
            self._signals.setdefault(signal.record_id, set()).add(signal.reason)
        for use in facts.whole_object_uses:
            self._handed_to.setdefault(use.record_id, set()).add(use.callee_id)
        self._read_by_value.update(read.record_id for read in facts.whole_reads)
        for span in facts.inactive_ranges:
            self._inactive.setdefault(span.start.path, set()).add(span)
        self._files_read.update(facts.files_read)
        for mention in facts.lost_mentions:
            place = (mention.span.start.path, mention.span.start.offset, mention.member_access)
            self._lost.setdefault(mention.name, {}).setdefault(place, mention)
        if facts.diagnostics:
            self.add_problem(
                UnitProblem(facts.project, facts.configuration, facts.main_file, facts.diagnostics)
            )

    def add_problem(self, problem: UnitProblem) -> None:
        self._problems.append(problem)

    def files_read(self) -> frozenset[str]:
        """The files that some unit read: its main file and the files it includes."""
        return frozenset(self._files_read)

    def inactive_ranges(self) -> dict[str, list[SourceSpan]]:
        """The preprocessor ranges that some unit skipped, by file."""
        return {
            path: sorted(spans, key=lambda span: (span.start.offset, span.end_offset))
            for path, spans in self._inactive.items()
        }

    def build(self, mentions: MentionIndex) -> SymbolIndex:
        declarations = {
            symbol_id: tuple(found[place] for place in sorted(found))
            for symbol_id, found in self._declarations.items()
        }
        layout_reasons = _LayoutReasons(declarations, self._signals, mentions).collect(
            self._layout_sensitive
        )
        facts = _MergedFacts(
            declarations=declarations,
            references={
                symbol_id: tuple(found[key] for key in sorted(found))
                for symbol_id, found in self._references.items()
            },
            positional_inits={
                member_id: tuple(found[key] for key in sorted(found))
                for member_id, found in self._positional_inits.items()
            },
            layout_reasons=layout_reasons,
            read_whole=_with_held_records(declarations, self._read_by_value)
            | self._read_out_of_sight(declarations, layout_reasons),
            storage_sharers=_storage_sharers(declarations),
            mentions=mentions,
            lost_mentions={
                name: tuple(found[place] for place in sorted(found))
                for name, found in self._lost.items()
            },
            problems=tuple(
                sorted(
                    self._problems,
                    key=lambda item: (item.project, item.configuration, item.main_file),
                )
            ),
        )
        return SymbolIndex(facts, self._sources)

    def _read_out_of_sight(
        self,
        declarations: Mapping[str, tuple[SymbolDecl, ...]],
        layout_reasons: Mapping[str, frozenset[LayoutReason]],
    ) -> frozenset[str]:
        def is_analyzed(callee_id: str | None) -> bool:
            found = declarations.get(callee_id, ()) if callee_id is not None else ()
            return any(item.is_definition for item in found)

        handed_out = {
            record_id
            for record_id, callees in self._handed_to.items()
            if not all(is_analyzed(callee_id) for callee_id in callees)
        }
        # Assembly that names an instance can read its members at their offsets.
        in_assembly = {
            record_id
            for record_id, reasons in layout_reasons.items()
            if LayoutReason.ASM_MENTION in reasons
        }
        return frozenset(handed_out | in_assembly)

    def _add_declaration(self, symbol: SymbolDecl) -> None:
        found = self._declarations.setdefault(symbol.symbol_id, {})
        place = (symbol.span.start.path, symbol.span.start.offset)
        known = found.setdefault(place, symbol)
        # A macro such as a volatile qualifier can differ between configurations;
        # what makes a declaration risky in any of them holds for all.
        merged = dataclasses.replace(
            known,
            attributes=known.attributes | symbol.attributes,
            type_record_id=known.type_record_id or symbol.type_record_id,
        )
        if merged != known:
            found[place] = merged

    def _add_reference(self, reference: Reference) -> None:
        start = reference.span.start
        found = self._references.setdefault(reference.symbol_id, {})
        key = (start.path, start.offset, reference.access)
        known = found.setdefault(key, reference)
        # A macro can differ between configurations; a use inside one in any of
        # them cannot be edited safely.
        if reference.in_macro_expansion and not known.in_macro_expansion:
            found[key] = dataclasses.replace(known, in_macro_expansion=True)

    def _add_positional_init(self, init: PositionalInit) -> None:
        span = init.element_span
        found = self._positional_inits.setdefault(init.member_id, {})
        key = (span.start.path, span.start.offset, span.end_offset)
        known = found.setdefault(key, init)
        if known != init:
            found[key] = dataclasses.replace(
                known,
                brace_elided=known.brace_elided or init.brace_elided,
                from_macro=known.from_macro or init.from_macro,
            )


class _LayoutReasons:
    """Derives the layout reasons of every record from signals, declarations and mentions."""

    def __init__(
        self,
        declarations: Mapping[str, tuple[SymbolDecl, ...]],
        signals: Mapping[str, set[LayoutReason]],
        mentions: MentionIndex,
    ) -> None:
        self._declarations = declarations
        self._reasons = {record_id: set(reasons) for record_id, reasons in signals.items()}
        self._mentions = mentions
        self._contained: dict[str, set[str]] = {}  # records held by value in a record
        self._names: dict[str, set[str]] = {}  # names that the user may give a record by

    def collect(self, configured: Iterable[Glob]) -> dict[str, frozenset[LayoutReason]]:
        for found in self._declarations.values():
            for symbol in found:
                self._add_declaration(symbol)
        patterns = tuple(configured)
        for record_id, names in self._names.items():
            if any(pattern.matches(name) for pattern in patterns for name in names):
                self._add(record_id, LayoutReason.CONFIGURED)
        self._spread_to_contained_records()
        return {record_id: frozenset(reasons) for record_id, reasons in self._reasons.items()}

    def _add_declaration(self, symbol: SymbolDecl) -> None:
        record_id, type_record_id = symbol.record_id, symbol.type_record_id
        if symbol.kind is SymbolKind.MEMBER and record_id is not None:
            self._names.setdefault(record_id, set()).add(_scope_of(symbol.qualified_name))
            for attribute, reason in _ATTRIBUTE_REASONS.items():
                if attribute in symbol.attributes:
                    self._add(record_id, reason)
            if type_record_id is not None:
                self._contained.setdefault(record_id, set()).add(type_record_id)
        if type_record_id is None:
            return
        if symbol.kind in _NAMED_FOR_LAYOUT:
            self._names.setdefault(type_record_id, set()).add(symbol.name)
        if SymbolAttribute.VOLATILE in symbol.attributes:
            self._add(type_record_id, LayoutReason.VOLATILE)
        if SymbolAttribute.UNION_MEMBER in symbol.attributes:
            self._add(type_record_id, LayoutReason.UNION)
        if symbol.kind in _LINKED_OBJECTS and self._mentions.mentions(symbol.name, _ASM):
            self._add(type_record_id, LayoutReason.ASM_MENTION)

    def _add(self, record_id: str, reason: LayoutReason) -> None:
        self._reasons.setdefault(record_id, set()).add(reason)

    def _spread_to_contained_records(self) -> None:
        # The layout of a record includes the layout of the records it holds,
        # so their members are as sensitive as its own.
        changed = True
        while changed:
            changed = False
            for outer, inner_records in self._contained.items():
                outer_reasons = self._reasons.get(outer)
                if not outer_reasons:
                    continue
                for inner in inner_records:
                    reasons = self._reasons.setdefault(inner, set())
                    if not outer_reasons <= reasons:
                        reasons |= outer_reasons
                        changed = True


def _with_held_records(
    declarations: Mapping[str, tuple[SymbolDecl, ...]], record_ids: Iterable[str]
) -> frozenset[str]:
    """The records and every record they hold by value, in members or arrays."""
    held: dict[str, set[str]] = {}
    for found in declarations.values():
        symbol = _representative(found)
        if symbol.kind is SymbolKind.MEMBER and symbol.record_id and symbol.type_record_id:
            held.setdefault(symbol.record_id, set()).add(symbol.type_record_id)
    reached: set[str] = set()
    pending = list(record_ids)
    while pending:
        record_id = pending.pop()
        if record_id not in reached:
            reached.add(record_id)
            pending.extend(held.get(record_id, ()))
    return frozenset(reached)


def _storage_sharers(
    declarations: Mapping[str, tuple[SymbolDecl, ...]],
) -> dict[str, frozenset[str]]:
    """For each member that shares storage through a union, the members of the other alternatives.

    The alternatives of a union are its members, except that the members of an
    anonymous record in it make up one alternative together. A member inside
    nested anonymous records shares storage through every union around it.

    Members are tracked per record type, like their reads, so a struct held in
    a union by value shares its storage wherever that struct is used.
    """
    members: dict[str, list[SymbolDecl]] = {}
    for found in declarations.values():
        symbol = _representative(found)
        if symbol.kind is SymbolKind.MEMBER and symbol.record_id is not None:
            members.setdefault(symbol.record_id, []).append(symbol)

    def under(member: SymbolDecl) -> set[str]:
        """The member and every member of the records it holds by value."""
        found = {member.symbol_id}
        seen: set[str] = set()
        pending = [member.type_record_id]
        while pending:
            record_id = pending.pop()
            if record_id is None or record_id in seen:
                continue
            seen.add(record_id)
            for inner in members.get(record_id, ()):
                found.add(inner.symbol_id)
                pending.append(inner.type_record_id)
        return found

    branches: dict[str, dict[str, set[str]]] = {}
    for record_members in members.values():
        for item in record_members:
            for branch in item.union_branches:
                held = branches.setdefault(branch.union_id, {})
                held.setdefault(branch.branch_id, set()).update(under(item))
    sharers: dict[str, set[str]] = {}
    for union_branches in branches.values():
        for branch_id, member_ids in union_branches.items():
            others = set().union(
                *(ids for other_id, ids in union_branches.items() if other_id != branch_id)
            )
            for member_id in member_ids:
                sharers.setdefault(member_id, set()).update(others)
    return {member_id: frozenset(found) for member_id, found in sharers.items()}


def _representative(declarations: tuple[SymbolDecl, ...]) -> SymbolDecl:
    """The first definition, or the first declaration if none defines the symbol."""
    return next((item for item in declarations if item.is_definition), declarations[0])


def _scope_of(qualified_name: str) -> str:
    return qualified_name.rpartition(_SCOPE_SEPARATOR)[0]
