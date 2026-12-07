"""Facts about symbols and their uses, read from one parsed translation unit."""

import bisect
import dataclasses
import os
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from clang.cindex import (
    Cursor,
    CursorKind,
    Diagnostic,
    SourceLocation,
    StorageClass,
    Token,
    TokenKind,
    TranslationUnit,
    TypeKind,
)

from zeroref.c_text import directive_ranges
from zeroref.discovery import CompileJob
from zeroref.frontend.access import Frame, classify, is_array, kind_of, value_read
from zeroref.frontend.clang_capi import capi
from zeroref.frontend.initializers import member_inits
from zeroref.frontend.layout import (
    cast_signals,
    is_section_attribute,
    offsetof_parts,
    placement_pragmas,
    record_of,
    sizeof_record,
)
from zeroref.frontend.ti_compat import INCLUDE_DIR, ISR_ANNOTATION
from zeroref.frontend.whole_object import (
    asm_operands,
    call_arguments,
    lost_type,
    records_reached_from,
)
from zeroref.model import (
    AccessKind,
    DiagnosticSeverity,
    LayoutReason,
    LayoutSignal,
    LostMention,
    ParseDiagnostic,
    PositionalInit,
    Reference,
    SourcePos,
    SourceSpan,
    SymbolAttribute,
    SymbolDecl,
    SymbolKind,
    TranslationUnitFacts,
    UnionBranch,
    WholeObjectUse,
    WholeRead,
)

_RECORDS = (CursorKind.STRUCT_DECL, CursorKind.UNION_DECL, CursorKind.ENUM_DECL)
_MEMBER_RECORD_PARENTS = frozenset({CursorKind.STRUCT_DECL, CursorKind.UNION_DECL})
_VARIABLES = frozenset({SymbolKind.GLOBAL, SymbolKind.STATIC})
_OBJECTS = frozenset(
    {
        SymbolKind.MEMBER,
        SymbolKind.GLOBAL,
        SymbolKind.STATIC,
        SymbolKind.LOCAL,
        SymbolKind.PARAMETER,
    }
)
_DECLARATORS = frozenset({CursorKind.FIELD_DECL, CursorKind.VAR_DECL})
# Accesses whose value, or a pointer made from it, may lead to a record read whole.
_VALUE_ACCESSES = frozenset(
    {AccessKind.READ, AccessKind.READ_WRITE, AccessKind.ADDRESS, AccessKind.CALL}
)
# Cursors whose spelling is the name written at their location. Inside a macro
# expansion their location is where the macro is used.
_NAMING_KINDS = frozenset(
    {
        CursorKind.DECL_REF_EXPR,
        CursorKind.MEMBER_REF_EXPR,
        CursorKind.MEMBER_REF,
        CursorKind.TYPE_REF,
        CursorKind.LABEL_REF,
        CursorKind.LABEL_STMT,
        CursorKind.VAR_DECL,
        CursorKind.FIELD_DECL,
        CursorKind.PARM_DECL,
        CursorKind.FUNCTION_DECL,
        CursorKind.TYPEDEF_DECL,
        CursorKind.STRUCT_DECL,
        CursorKind.UNION_DECL,
        CursorKind.ENUM_DECL,
        CursorKind.ENUM_CONSTANT_DECL,
        CursorKind.MACRO_INSTANTIATION,
    }
)
_MEMBER_OPERATORS = frozenset({".", "->"})
# The names in the argument list of an attribute, as in "aligned(4)", are no uses.
_ATTRIBUTE_KEYWORDS = frozenset({"__attribute__", "__attribute"})
# The second argument of offsetof names a member, though no "." comes before it.
_OFFSETOF_NAMES = frozenset({"offsetof", "__builtin_offsetof"})
_ARGUMENT_SEPARATOR = ","
_OPEN_PARENTHESIS = "("
_CLOSE_PARENTHESIS = ")"
_SCOPE_SEPARATOR = "::"
_ANONYMOUS = "(anonymous)"
# The USR of a named tag ends in its kind and name: "c:@S@Outer", "c:@E@Color".
# A typedef-named anonymous record ends in "@SA@T" instead.
_TAG_USR = re.compile(r"@[SUE]@\w+\Z")
_USR_PREFIX = "c:"
_USR_SEPARATOR = "@"
# Joins a location-based USR and the full path of its file.
_FILE_MARK = "|"
# Whitespace and comments. A block comment cannot run past its own end, and the
# possessive "*+" never backtracks, so a header without a guard fails in linear time.
_BLANK = rb"(?:\s|/\*(?:[^*]|\*(?!/))*+\*/|//[^\n]*+)*+"
_HEADER_GUARD = re.compile(
    rb"\A" + _BLANK + rb"#[ \t]*(?:ifndef[ \t]+(\w+)|if[ \t]+![ \t]*defined[ \t]*\(?[ \t]*(\w+))"
    rb"[^\n]*\n" + _BLANK + rb"#[ \t]*define[ \t]+(\w+)"
)


@dataclass(slots=True)
class _Node(Frame):
    symbol_id: str | None = None  # of a record or function
    scope: str | None = None  # qualified name of a record or function
    owner_id: str | None = None  # of the record that members of a record are accessed through
    in_union: bool = False  # a record whose members share the storage of a union
    # Tells records apart in union branches: clang gives sibling anonymous
    # records in one record the same USR, so theirs adds where they are.
    storage_id: str | None = None
    # Of an anonymous member record: the unions around it and the alternative holding it.
    union_branches: tuple[UnionBranch, ...] = ()
    packed: bool = False
    is_definition: bool = False
    children: list[Cursor] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _File:
    path: str
    packaged: bool


@dataclass(frozen=True, slots=True)
class _PendingReference:
    symbol_id: str
    access: AccessKind
    span: SourceSpan
    enclosing_function_id: str | None
    is_macro_use: bool


@dataclass(frozen=True, slots=True)
class _PendingPositionalInit:
    member_id: str
    span: SourceSpan
    brace_elided: bool


@dataclass(frozen=True, slots=True)
class _Extents:
    """Disjoint byte ranges of one file, sorted by start."""

    starts: list[int]
    ends: list[int]  # exclusive

    @classmethod
    def merged(cls, ranges: list[tuple[int, int]]) -> "_Extents":
        starts: list[int] = []
        ends: list[int] = []
        for start, extent_end in sorted(ranges):
            # A macro without arguments may have an empty extent at its name.
            end = max(extent_end, start + 1)
            if ends and start <= ends[-1]:
                ends[-1] = max(ends[-1], end)
            else:
                starts.append(start)
                ends.append(end)
        return cls(starts, ends)

    def cover(self, offset: int) -> bool:
        return self.start_covering(offset) is not None

    def start_covering(self, offset: int) -> int | None:
        """The start of the range that holds ``offset``, if one does."""
        position = bisect.bisect_right(self.starts, offset) - 1
        if position >= 0 and offset < self.ends[position]:
            return self.starts[position]
        return None


def extract_facts(tu: TranslationUnit, job: CompileJob) -> TranslationUnitFacts:
    """Collect the symbols, references, inactive ranges and errors of ``tu``."""
    return _Extractor(tu, job).run()


class _Extractor:
    def __init__(self, tu: TranslationUnit, job: CompileJob) -> None:
        self._tu = tu
        self._job = job
        self._packaged_prefix = os.path.join(_normalized(str(INCLUDE_DIR)), "")
        self._files: dict[str, _File] = {}
        self._basenames = {
            os.path.basename(name)
            for name in (str(job.main_file), *(item.include.name for item in tu.get_includes()))
        }
        self._location_based: dict[str, bool] = {}
        self._header_guards: dict[str, str | None] = {}
        self._symbols: dict[tuple[str, str, int], SymbolDecl] = {}
        self._visited_records: set[tuple[str, int]] = set()
        self._references: dict[tuple[str, AccessKind, str, int], _PendingReference] = {}
        self._positional_inits: dict[tuple[str, str, int, int], _PendingPositionalInit] = {}
        self._layout_signals: dict[tuple[str, LayoutReason, str, int], LayoutSignal] = {}
        self._whole_object_uses: dict[tuple[str, str | None, str, int], WholeObjectUse] = {}
        self._whole_reads: dict[tuple[str, str, int], WholeRead] = {}
        # Records of the file-scope variables, by name, for placement pragmas.
        self._placeable: dict[str, list[Cursor]] = {}
        self._macro_extents: dict[str, list[tuple[int, int]]] = {}
        self._merged_extents: dict[str, _Extents] | None = None  # once the walk is done
        # Clang drops code with errors from the syntax tree; in a unit with errors,
        # the names written in the code are compared with those the tree still has.
        self._has_errors = any(item.severity >= Diagnostic.Error for item in tu.diagnostics)
        self._named_at: set[tuple[str, int, str]] = set()  # path, offset, name
        self._expansions: list[tuple[SourceSpan, Cursor]] = []  # macro uses and definitions
        self._body_names: dict[tuple[str, int], list[tuple[str, bool]]] = {}
        visit_record = self._record
        self._visitors: dict[CursorKind, Callable[[_Node, list[_Node]], bool]] = {
            CursorKind.INCLUSION_DIRECTIVE: _skip,
            CursorKind.MEMBER_REF: _skip,
            CursorKind.MACRO_INSTANTIATION: self._macro_instantiation,
            CursorKind.MACRO_DEFINITION: self._macro_definition,
            CursorKind.TYPE_REF: self._type_reference,
            CursorKind.DECL_REF_EXPR: self._expression_reference,
            CursorKind.MEMBER_REF_EXPR: self._expression_reference,
            CursorKind.INIT_LIST_EXPR: self._initializer_list,
            CursorKind.CSTYLE_CAST_EXPR: self._cast,
            CursorKind.CXX_UNARY_EXPR: self._size,
            CursorKind.CALL_EXPR: self._call,
            CursorKind.ASM_STMT: self._asm,
            CursorKind.UNEXPOSED_EXPR: self._unexposed_expression,
            **dict.fromkeys(_RECORDS, visit_record),
            CursorKind.FIELD_DECL: self._field,
            CursorKind.VAR_DECL: self._variable,
            CursorKind.PARM_DECL: self._parameter,
            CursorKind.FUNCTION_DECL: self._function,
            CursorKind.TYPEDEF_DECL: self._typedef,
            CursorKind.ENUM_CONSTANT_DECL: self._enum_constant,
        }

    def run(self) -> TranslationUnitFacts:
        self._walk()
        inactive_ranges = self._inactive_ranges()
        self._add_placement_signals(inactive_ranges)
        return TranslationUnitFacts(
            project=self._job.project,
            configuration=self._job.configuration.name,
            main_file=_normalized(str(self._job.main_file)),
            symbols=self._finished_symbols(),
            references=self._finished_references(),
            layout_signals=tuple(self._layout_signals.values()),
            positional_inits=self._finished_positional_inits(),
            inactive_ranges=inactive_ranges,
            diagnostics=self._diagnostics(),
            whole_object_uses=tuple(self._whole_object_uses.values()),
            whole_reads=tuple(self._whole_reads.values()),
            lost_mentions=self._lost_mentions(inactive_ranges) if self._has_errors else (),
            files_read=tuple(sorted({_normalized(name) for name in self._file_names()})),
        )

    def _walk(self) -> None:
        root = _Node(self._tu.cursor, CursorKind.TRANSLATION_UNIT, 0)
        root.children = list(self._tu.cursor.get_children())
        path = [root]
        pending = [(1, index, cursor) for index, cursor in enumerate(root.children)]
        pending.reverse()
        while pending:
            depth, index, cursor = pending.pop()
            if depth == 1 and not self._in_project(cursor):
                continue
            del path[depth:]
            node = _Node(cursor, kind_of(cursor), index)
            node.children = list(cursor.get_children())
            path.append(node)
            if self._has_errors and node.kind in _NAMING_KINDS:
                self._note_name(cursor, node.kind)
            visitor = self._visitors.get(node.kind) if node.kind is not None else None
            if visitor is None or visitor(node, path):
                pending.extend(
                    (depth + 1, child_index, child)
                    for child_index, child in reversed(list(enumerate(node.children)))
                )

    # Visitors record what a node declares or references and return True to
    # visit its children.

    def _record(self, node: _Node, path: list[_Node]) -> bool:
        cursor = node.cursor
        node.symbol_id = self._symbol_id(cursor)
        # libclang visits a record again below its typedef and its declarator.
        visit = (node.symbol_id, int(cursor.location.offset))
        if visit in self._visited_records:
            return False
        self._visited_records.add(visit)
        node.storage_id = node.symbol_id
        if cursor.is_anonymous():
            start = self._span(cursor).start
            node.storage_id = f"{node.symbol_id}{_FILE_MARK}{start.path}:{start.offset}"
        self._place_record(node, path[-2])
        node.packed = any(kind_of(child) == CursorKind.PACKED_ATTR for child in node.children)
        if _TAG_USR.search(node.symbol_id) and not cursor.is_anonymous():
            self._add_symbol(cursor, SymbolKind.TAG, node.scope)
        return True

    def _place_record(self, node: _Node, parent: _Node) -> None:
        """Set the scope of a record and the record that its members are accessed through."""
        cursor = node.cursor
        node.owner_id = node.symbol_id
        if not cursor.is_anonymous():
            node.scope = str(cursor.spelling)
            return
        declarator = _declarator_of(cursor, parent.children, node.index)
        if declarator is not None:
            node.scope = _qualified(parent.scope, declarator)
            return
        node.scope = parent.scope or _ANONYMOUS
        if parent.kind in _MEMBER_RECORD_PARENTS:
            # C reads the members of an anonymous member record as members of
            # the enclosing record, which also holds their storage.
            node.owner_id = parent.owner_id
            node.in_union = parent.kind == CursorKind.UNION_DECL or parent.in_union
            node.union_branches = _in_branch(parent, node.storage_id)

    def _field(self, node: _Node, path: list[_Node]) -> bool:
        record = path[-2]
        attributes = set()
        if node.cursor.is_bitfield():
            attributes.add(SymbolAttribute.BITFIELD)
        if record.kind == CursorKind.UNION_DECL or record.in_union:
            attributes.add(SymbolAttribute.UNION_MEMBER)
        if record.packed:
            attributes.add(SymbolAttribute.PACKED)
        self._add_object(node.cursor, SymbolKind.MEMBER, record.scope, attributes, record)
        return True

    def _variable(self, node: _Node, path: list[_Node]) -> bool:
        cursor = node.cursor
        storage = cursor.storage_class
        is_static = storage == StorageClass.STATIC
        attributes: set[SymbolAttribute] = set()
        scope = None
        if storage == StorageClass.EXTERN:
            kind = SymbolKind.GLOBAL
            if not cursor.is_definition():
                attributes.add(SymbolAttribute.EXTERN_DECL)
        elif path[-2].kind == CursorKind.TRANSLATION_UNIT:
            kind = SymbolKind.STATIC if is_static else SymbolKind.GLOBAL
        else:
            kind = SymbolKind.STATIC if is_static else SymbolKind.LOCAL
            scope = _enclosing_function(path).scope
        sections = [
            child
            for child in node.children
            if kind_of(child) == CursorKind.UNEXPOSED_ATTR and is_section_attribute(child)
        ]
        if sections:
            attributes.add(SymbolAttribute.SECTION)
        self._add_object(cursor, kind, scope, attributes)
        record = record_of(cursor.type)
        if record is not None:
            if scope is None:
                self._placeable.setdefault(str(cursor.spelling), []).append(record)
            for child in sections:
                self._add_signal(record, LayoutReason.SECTION, self._span(child))
        return True

    def _parameter(self, node: _Node, path: list[_Node]) -> bool:
        # Parameters of prototypes have no body that could use them.
        function = path[-2]
        if function.kind == CursorKind.FUNCTION_DECL and function.is_definition:
            self._add_object(node.cursor, SymbolKind.PARAMETER, function.scope, set())
        return True

    def _function(self, node: _Node, path: list[_Node]) -> bool:
        cursor = node.cursor
        node.symbol_id = self._symbol_id(cursor)
        node.scope = str(cursor.spelling)
        node.is_definition = bool(cursor.is_definition())
        is_interrupt = any(
            kind_of(child) == CursorKind.ANNOTATE_ATTR and child.spelling == ISR_ANNOTATION
            for child in node.children
        )
        attributes = {SymbolAttribute.INTERRUPT} if is_interrupt else set()
        self._add_symbol(cursor, SymbolKind.FUNCTION, None, frozenset(attributes))
        return True

    def _typedef(self, node: _Node, path: list[_Node]) -> bool:
        self._add_symbol(node.cursor, SymbolKind.TYPEDEF, None)
        return True

    def _enum_constant(self, node: _Node, path: list[_Node]) -> bool:
        self._add_symbol(node.cursor, SymbolKind.ENUM_CONSTANT, None)
        return True

    def _macro_definition(self, node: _Node, path: list[_Node]) -> bool:
        cursor = node.cursor
        is_guard = self._header_guard(self._span(cursor).start.path) == cursor.spelling
        attributes = {SymbolAttribute.HEADER_GUARD} if is_guard else set()
        self._add_symbol(cursor, SymbolKind.MACRO, None, frozenset(attributes))
        return False

    def _macro_instantiation(self, node: _Node, path: list[_Node]) -> bool:
        cursor = node.cursor
        span = self._span(cursor)
        self._macro_extents.setdefault(span.start.path, []).append(
            (span.start.offset, span.end_offset)
        )
        definition = cursor.referenced
        if definition is not None and self._in_project(definition):
            symbol_id = self._symbol_id(definition)
            self._add_reference(symbol_id, AccessKind.MACRO_USE, span, None, is_macro_use=True)
            if self._has_errors:
                self._expansions.append((span, definition))
        return False

    def _type_reference(self, node: _Node, path: list[_Node]) -> bool:
        self._reference(node.cursor, path, AccessKind.TYPE_USE)
        return False

    def _expression_reference(self, node: _Node, path: list[_Node]) -> bool:
        if self._reference(node.cursor, path) in _VALUE_ACCESSES:
            self._add_whole_read(path)
        return True

    def _initializer_list(self, node: _Node, path: list[_Node]) -> bool:
        if _is_nested_list(path):
            return True  # mapped together with the outermost list
        function = _function_id(path)
        # In C only error recovery gives an expression a dependent type.
        is_valid = path[-2].cursor.type.kind is not TypeKind.DEPENDENT
        for init in member_inits(node.cursor, is_valid=is_valid):
            if not self._in_project(init.member) or init.site.location.file is None:
                continue
            member_id = self._symbol_id(init.member)
            span = self._span(init.site)
            self._add_reference(member_id, AccessKind.INIT, span, function)
            if init.positional:
                key = (member_id, span.start.path, span.start.offset, span.end_offset)
                self._positional_inits.setdefault(
                    key, _PendingPositionalInit(member_id, span, init.brace_elided)
                )
        return True

    def _cast(self, node: _Node, path: list[_Node]) -> bool:
        span = self._span(node.cursor)
        for reason, record in cast_signals(node.cursor):
            self._add_signal(record, reason, span)
        self._conversion(node, path)
        return True

    def _conversion(self, node: _Node, path: list[_Node]) -> None:
        record = lost_type(node.cursor, path, self._is_library)
        if record is not None:
            self._add_whole_object_use(record, None, self._span(node.cursor))

    def _call(self, node: _Node, path: list[_Node]) -> bool:
        span = self._span(node.cursor)
        for handed in call_arguments(node.cursor, path, self._is_library):
            self._add_whole_object_use(handed.record, handed.callee, span)
        return True

    def _asm(self, node: _Node, path: list[_Node]) -> bool:
        span = self._span(node.cursor)
        for record in asm_operands(node.cursor):
            self._add_whole_object_use(record, None, span)
        return True

    def _size(self, node: _Node, path: list[_Node]) -> bool:
        record = sizeof_record(node.cursor, path)
        if record is not None:
            self._add_signal(record, LayoutReason.SIZEOF_TYPE, self._span(node.cursor))
        return True

    def _unexposed_expression(self, node: _Node, path: list[_Node]) -> bool:
        offsetof = offsetof_parts(node.cursor)
        if offsetof is None:
            self._conversion(node, path)
            return True
        for member in offsetof.members:
            self._reference(member, path, AccessKind.ADDRESS)
        span = self._span(node.cursor)
        for record in offsetof.records:
            self._add_signal(record, LayoutReason.OFFSETOF, span)
        return True

    def _add_signal(self, record: Cursor, reason: LayoutReason, span: SourceSpan) -> None:
        if not self._in_project(record):
            return
        record_id = self._symbol_id(record)
        key = (record_id, reason, span.start.path, span.start.offset)
        self._layout_signals.setdefault(key, LayoutSignal(record_id, reason, span))

    def _add_whole_object_use(
        self, record: Cursor, callee: Cursor | None, span: SourceSpan
    ) -> None:
        # A function from a packaged header has no body that ZeroRef analyzes.
        seen = callee is not None and self._in_project(callee)
        callee_id = self._symbol_id(callee) if seen else None
        # Whoever gets a record can read every record it holds or points to.
        for reached in records_reached_from(record):
            if not self._in_project(reached):
                continue
            record_id = self._symbol_id(reached)
            key = (record_id, callee_id, span.start.path, span.start.offset)
            self._whole_object_uses.setdefault(key, WholeObjectUse(record_id, span, callee_id))

    def _is_library(self, function: Cursor) -> bool:
        """True for a C library function, declared in a packaged header and defined nowhere here."""
        return not self._in_project(function) and function.get_definition() is None

    def _add_placement_signals(self, inactive_ranges: tuple[SourceSpan, ...]) -> None:
        """Signal the records of variables that TI pragmas place in memory."""
        if not self._placeable:
            return
        for name in self._file_names():
            file = self._file(name)
            if file.packaged:
                continue
            source = Path(file.path).read_bytes()
            inactive = [item for item in inactive_ranges if item.start.path == file.path]
            for placement in placement_pragmas(source):
                if any(item.start.offset <= placement.start < item.end_offset for item in inactive):
                    continue
                span = _span_at(file.path, source, placement.start, placement.end)
                for record in self._placeable.get(placement.name, ()):
                    self._add_signal(record, LayoutReason.SECTION, span)

    def _add_object(
        self,
        cursor: Cursor,
        kind: SymbolKind,
        scope: str | None,
        attributes: set[SymbolAttribute],
        record: _Node | None = None,
    ) -> None:
        if _is_volatile(cursor):
            attributes.add(SymbolAttribute.VOLATILE)
        if self._has_errors and capi().is_invalid_declaration(cursor):
            attributes.add(SymbolAttribute.INVALID)
        self._add_symbol(cursor, kind, scope, frozenset(attributes), record)

    def _add_symbol(
        self,
        cursor: Cursor,
        kind: SymbolKind,
        scope: str | None,
        attributes: frozenset[SymbolAttribute] = frozenset(),
        record: _Node | None = None,
    ) -> None:
        """Add a symbol; ``record`` is the record node of a member."""
        span = self._span(cursor)
        symbol_id = self._symbol_id(cursor)
        name = str(cursor.spelling)
        is_definition = bool(cursor.is_definition()) or _defines_without_saying(cursor, kind)
        self._symbols.setdefault(
            (symbol_id, span.start.path, span.start.offset),
            SymbolDecl(
                symbol_id=symbol_id,
                name=name,
                qualified_name=name if kind is SymbolKind.TAG else _qualified(scope, name),
                kind=kind,
                span=span,
                extent=self._extent(cursor, span),
                is_definition=is_definition,
                record_id=record.owner_id if record is not None else None,
                attributes=attributes,
                type_record_id=self._type_record_id(cursor, kind),
                union_branches=_in_branch(record, symbol_id) if record is not None else (),
            ),
        )

    def _type_record_id(self, cursor: Cursor, kind: SymbolKind) -> str | None:
        """The struct or union that an object or typedef is, or is an array of."""
        if kind is SymbolKind.TYPEDEF:
            record = record_of(cursor.underlying_typedef_type)
        elif kind in _OBJECTS:
            record = record_of(cursor.type)
        else:
            return None
        return None if record is None else self._symbol_id(record)

    def _reference(
        self, cursor: Cursor, path: list[_Node], access: AccessKind | None = None
    ) -> AccessKind | None:
        """Add a reference and return its access, classified from ``path`` unless given."""
        referenced = cursor.referenced
        if referenced is None or not self._in_project(referenced):
            return None
        if access is None:
            names_function = kind_of(referenced) == CursorKind.FUNCTION_DECL
            access = classify(path, names_function=names_function)
        self._add_reference(
            self._symbol_id(referenced), access, self._span(cursor), _function_id(path)
        )
        return access

    def _add_whole_read(self, path: list[_Node]) -> None:
        """Add a whole read if the value read at the end of ``path`` is a struct or union."""
        expression = value_read(path)
        if expression is None:
            return
        value_type = expression.type.get_canonical()
        # An array read as a value is only its address.
        record = record_of(value_type) if value_type.kind == TypeKind.RECORD else None
        if record is None or not self._in_project(record):
            return
        record_id = self._symbol_id(record)
        span = self._span(expression)
        key = (record_id, span.start.path, span.start.offset)
        self._whole_reads.setdefault(key, WholeRead(record_id, span))

    def _add_reference(
        self,
        symbol_id: str,
        access: AccessKind,
        span: SourceSpan,
        enclosing_function_id: str | None,
        *,
        is_macro_use: bool = False,
    ) -> None:
        key = (symbol_id, access, span.start.path, span.start.offset)
        self._references.setdefault(
            key, _PendingReference(symbol_id, access, span, enclosing_function_id, is_macro_use)
        )

    def _finished_references(self) -> tuple[Reference, ...]:
        return tuple(
            Reference(
                symbol_id=item.symbol_id,
                access=item.access,
                span=item.span,
                in_macro_expansion=not item.is_macro_use and self._in_macro(item.span),
                enclosing_function_id=item.enclosing_function_id,
            )
            for item in self._references.values()
        )

    def _finished_symbols(self) -> tuple[SymbolDecl, ...]:
        # A declaration that a macro writes can only be changed by changing the macro use.
        return tuple(
            dataclasses.replace(
                item, attributes=item.attributes | {SymbolAttribute.MACRO_GENERATED}
            )
            if item.kind is not SymbolKind.MACRO and self._in_macro(item.span)
            else item
            for item in self._symbols.values()
        )

    def _finished_positional_inits(self) -> tuple[PositionalInit, ...]:
        return tuple(
            PositionalInit(
                member_id=item.member_id,
                element_span=item.span,
                brace_elided=item.brace_elided,
                from_macro=self._in_macro(item.span),
            )
            for item in self._positional_inits.values()
        )

    def _in_macro(self, span: SourceSpan) -> bool:
        extents = self._expansion_extents().get(span.start.path)
        return extents is not None and extents.cover(span.start.offset)

    def _expansion_extents(self) -> dict[str, _Extents]:
        """The ranges of the macro uses of each file; available once the walk is done."""
        if self._merged_extents is None:
            self._merged_extents = {
                path: _Extents.merged(ranges) for path, ranges in self._macro_extents.items()
            }
        return self._merged_extents

    def _note_name(self, cursor: Cursor, kind: CursorKind) -> None:
        location = cursor.location
        if location.file is None:
            return
        name = str(cursor.spelling)
        if kind == CursorKind.TYPE_REF:
            # Clang spells a reference to a tag with its keyword, as "struct Tag".
            name = name.rpartition(" ")[2]
        self._named_at.add((self._file(location.file.name).path, location.offset, name))

    def _lost_mentions(self, inactive_ranges: tuple[SourceSpan, ...]) -> tuple[LostMention, ...]:
        found: dict[tuple[str, str, int], LostMention] = {}
        mentions = [
            *(
                mention
                for name in self._file_names()
                if not self._file(name).packaged
                for mention in self._unparsed_names(name, inactive_ranges)
            ),
            *(
                mention
                for span, definition in self._expansions
                for mention in self._dropped_expansion_names(span, definition)
            ),
        ]
        for mention in mentions:
            key = (mention.name, mention.span.start.path, mention.span.start.offset)
            found.setdefault(key, mention)
        return tuple(found.values())

    def _unparsed_names(
        self, name: str, inactive_ranges: tuple[SourceSpan, ...]
    ) -> list[LostMention]:
        """Names written in the code of file ``name`` that the syntax tree does not have."""
        path = self._file(name).path
        source = Path(path).read_bytes()
        skipped = _Extents.merged(
            [
                *directive_ranges(source),
                *(
                    (item.start.offset, item.end_offset)
                    for item in inactive_ranges
                    if item.start.path == path
                ),
            ]
        )
        expansions = self._expansion_extents().get(path)
        lost: list[LostMention] = []
        tokens = self._tu.get_tokens(extent=self._tu.get_extent(name, (0, len(source))))
        for token, member_access in _names(tokens):
            spelling = str(token.spelling)
            offset = int(token.location.offset)
            # The names of a macro use show up where the macro is used.
            anchor = expansions.start_covering(offset) if expansions else None
            seen = (path, offset if anchor is None else anchor, spelling) in self._named_at
            if not seen and not skipped.cover(offset):
                lost.append(LostMention(spelling, _token_span(path, token), member_access))
        return lost

    def _dropped_expansion_names(self, span: SourceSpan, definition: Cursor) -> list[LostMention]:
        """Names in the definition of a macro used at ``span`` that its expansion lost."""
        extents = self._expansion_extents()[span.start.path]
        anchor = extents.start_covering(span.start.offset)
        return [
            LostMention(name, span, member_access)
            for name, member_access in self._definition_names(definition)
            if (span.start.path, anchor, name) not in self._named_at
        ]

    def _definition_names(self, definition: Cursor) -> list[tuple[str, bool]]:
        """The names in the body of a macro definition, other than its parameters."""
        location = definition.location
        key = (str(location.file.name), int(location.offset))
        known = self._body_names.get(key)
        if known is not None:
            return known
        parameters, body = _macro_parts(list(_outside_attributes(definition.get_tokens())))
        names = [
            (str(token.spelling), member_access)
            for token, member_access in _names(body)
            if token.spelling not in parameters
        ]
        self._body_names[key] = names
        return names

    def _file_names(self) -> set[str]:
        """The names of the main file and of every file it includes, as clang spells them."""
        return {str(self._job.main_file), *(item.include.name for item in self._tu.get_includes())}

    def _inactive_ranges(self) -> tuple[SourceSpan, ...]:
        spans = []
        for skipped in capi().skipped_ranges(self._tu):
            file = self._file(skipped.file_name)
            if not file.packaged:
                start = SourcePos(file.path, skipped.offset, skipped.line, skipped.column)
                spans.append(SourceSpan(start, skipped.end_offset))
        return tuple(spans)

    def _diagnostics(self) -> tuple[ParseDiagnostic, ...]:
        # KeepGoing parsing reports fatal errors, such as a missing header, as errors.
        return tuple(
            ParseDiagnostic(
                severity=DiagnosticSeverity.FATAL
                if diagnostic.severity == Diagnostic.Fatal
                else DiagnosticSeverity.ERROR,
                message=str(diagnostic.spelling),
                pos=self._diagnostic_position(diagnostic.location),
                category=str(diagnostic.category_name),
            )
            for diagnostic in self._tu.diagnostics
            if diagnostic.severity >= Diagnostic.Error
        )

    def _symbol_id(self, cursor: Cursor) -> str:
        usr = str(cursor.get_usr())
        if not self._is_location_based(usr):
            return usr
        # Location-based USRs name only the file, so equal file names in different
        # folders would share them; clang takes the file of the first declaration.
        file = cursor.canonical.location.file
        return usr if file is None else f"{usr}{_FILE_MARK}{self._file(file.name).path}"

    def _is_location_based(self, usr: str) -> bool:
        known = self._location_based.get(usr)
        if known is None:
            segments = usr.removeprefix(_USR_PREFIX).split(_USR_SEPARATOR)
            known = not self._basenames.isdisjoint(segments)
            self._location_based[usr] = known
        return known

    def _in_project(self, cursor: Cursor) -> bool:
        """True unless ``cursor`` is built in or comes from a packaged header."""
        file = cursor.location.file
        return file is not None and not self._file(file.name).packaged

    def _span(self, cursor: Cursor) -> SourceSpan:
        """Span of a cursor inside a project declaration; such cursors always have a file.

        Inside a macro expansion it starts where the macro is used.
        """
        location = cursor.location
        path = self._file(location.file.name).path
        start = SourcePos(path, location.offset, location.line, location.column)
        return SourceSpan(start, max(start.offset, cursor.extent.end.offset))

    def _extent(self, cursor: Cursor, span: SourceSpan) -> SourceSpan:
        """The whole declaration of ``cursor``, whose name is at ``span``.

        Inside a macro expansion it starts where the macro is used, like the name.
        """
        start = cursor.extent.start
        return SourceSpan(
            SourcePos(span.start.path, start.offset, start.line, start.column), span.end_offset
        )

    def _diagnostic_position(self, location: SourceLocation) -> SourcePos | None:
        file = location.file
        if file is None:  # for example a bad macro name given on the command line
            return None
        return SourcePos(
            self._file(file.name).path, location.offset, location.line, location.column
        )

    def _file(self, name: str) -> _File:
        known = self._files.get(name)
        if known is None:
            path = _normalized(name)
            known = _File(path, path.startswith(self._packaged_prefix))
            self._files[name] = known
        return known

    def _header_guard(self, path: str) -> str | None:
        if path not in self._header_guards:
            match = _HEADER_GUARD.match(Path(path).read_bytes())
            guard = None
            if match is not None and (match.group(1) or match.group(2)) == match.group(3):
                guard = match.group(3).decode("ascii")
            self._header_guards[path] = guard
        return self._header_guards[path]


def _span_at(path: str, source: bytes, start: int, end: int) -> SourceSpan:
    line_start = source.rfind(b"\n", 0, start) + 1
    line = source.count(b"\n", 0, start) + 1
    return SourceSpan(SourcePos(path, start, line, start - line_start + 1), end)


def _in_branch(record: _Node, member_id: str | None) -> tuple[UnionBranch, ...]:
    """The union branches of a member of ``record``: those of the record, and its own if a union."""
    if record.kind != CursorKind.UNION_DECL or record.storage_id is None or member_id is None:
        return record.union_branches
    return (*record.union_branches, UnionBranch(record.storage_id, member_id))


def _skip(node: _Node, path: list[_Node]) -> bool:
    return False


def _token_span(path: str, token: Token) -> SourceSpan:
    extent = token.extent
    start = SourcePos(path, extent.start.offset, extent.start.line, extent.start.column)
    return SourceSpan(start, extent.end.offset)


def _names(tokens: Iterable[Token]) -> Iterator[tuple[Token, bool]]:
    """The identifiers among ``tokens``, each with whether it names a member."""
    previous = ""
    in_offsetof: list[bool] = []  # for each open parenthesis, whether offsetof opened it
    for token in _outside_attributes(tokens):
        spelling = str(token.spelling)
        if token.kind == TokenKind.IDENTIFIER:
            offsetof_member = (
                previous == _ARGUMENT_SEPARATOR and bool(in_offsetof) and in_offsetof[-1]
            )
            yield token, previous in _MEMBER_OPERATORS or offsetof_member
        elif spelling == _OPEN_PARENTHESIS:
            in_offsetof.append(previous in _OFFSETOF_NAMES)
        elif spelling == _CLOSE_PARENTHESIS and in_offsetof:
            in_offsetof.pop()
        previous = spelling


def _outside_attributes(tokens: Iterable[Token]) -> Iterator[Token]:
    """The tokens other than comments and attributes with their argument lists."""
    depth = 0  # parentheses open in the attribute being skipped
    in_attribute = False
    for token in tokens:
        spelling = token.spelling
        if token.kind == TokenKind.COMMENT:
            continue
        if spelling in _ATTRIBUTE_KEYWORDS:
            in_attribute, depth = True, 0
        elif not in_attribute:
            yield token
        elif spelling == _OPEN_PARENTHESIS:
            depth += 1
        elif depth == 0:
            # Code with errors may name an attribute without its list.
            in_attribute = False
            yield token
        elif spelling == _CLOSE_PARENTHESIS:
            depth -= 1
            in_attribute = depth > 0


def _macro_parts(tokens: list[Token]) -> tuple[set[str], list[Token]]:
    """The parameters and the body of a macro definition, given by its tokens."""
    if not tokens:
        return set(), []
    name, rest = tokens[0], tokens[1:]
    # A macro takes parameters only if "(" follows its name without a space.
    if (
        not rest
        or rest[0].spelling != _OPEN_PARENTHESIS
        or rest[0].extent.start.offset != name.extent.end.offset
    ):
        return set(), rest
    parameters: set[str] = set()
    for position, token in enumerate(rest[1:], start=1):
        if token.spelling == _CLOSE_PARENTHESIS:
            return parameters, rest[position + 1 :]
        if token.kind == TokenKind.IDENTIFIER:
            parameters.add(str(token.spelling))
    return parameters, []


def _defines_without_saying(cursor: Cursor, kind: SymbolKind) -> bool:
    """True for definitions that clang does not count as such.

    A macro definition defines the macro. A variable without ``extern`` and
    without an initializer, such as ``int counter;``, is a tentative
    definition, which C turns into a zero-initialized definition.
    """
    if kind is SymbolKind.MACRO:
        return True
    return kind in _VARIABLES and cursor.storage_class != StorageClass.EXTERN


def _normalized(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _qualified(scope: str | None, name: str) -> str:
    return name if scope is None else f"{scope}{_SCOPE_SEPARATOR}{name}"


def _function_id(path: list[_Node]) -> str | None:
    function = _enclosing_function(path)
    return function.symbol_id if function.kind == CursorKind.FUNCTION_DECL else None


def _is_nested_list(path: list[_Node]) -> bool:
    """True for a list that is an element, or a designated value, of another list."""
    parent = path[-2]
    if parent.kind is CursorKind.INIT_LIST_EXPR:
        return True
    return parent.kind is CursorKind.UNEXPOSED_EXPR and path[-3].kind is CursorKind.INIT_LIST_EXPR


def _enclosing_function(path: list[_Node]) -> _Node:
    # C has no nested functions, so a function is always a top-level node.
    return path[1]


def _declarator_of(record: Cursor, siblings: list[Cursor], index: int) -> str | None:
    """Name of the field, variable or typedef declared right after ``record`` with it as its type.

    ``None`` when there is none, as for an anonymous member record.
    """
    if index + 1 >= len(siblings):
        return None
    sibling = siblings[index + 1]
    kind = kind_of(sibling)
    if kind == CursorKind.TYPEDEF_DECL:
        # A typedef names an anonymous struct, but clang leaves an invalid one unnamed.
        value_type = sibling.underlying_typedef_type.get_canonical()
    elif kind in _DECLARATORS:
        value_type = sibling.type.get_canonical()
    else:
        return None
    while is_array(value_type):
        value_type = value_type.element_type.get_canonical()
    if value_type.get_declaration() != record:
        return None
    return str(sibling.spelling)


def _is_volatile(cursor: Cursor) -> bool:
    value_type = cursor.type.get_canonical()
    while is_array(value_type):
        if value_type.is_volatile_qualified():
            return True
        value_type = value_type.element_type.get_canonical()
    return bool(value_type.is_volatile_qualified())
