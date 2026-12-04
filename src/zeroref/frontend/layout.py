"""Uses of a record that depend on its memory layout.

Removing a member from such a record changes sizes and offsets that other
code, hardware or the linker relies on.
"""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from clang.cindex import Cursor, CursorKind, Type, TypeKind

from zeroref.c_text import blank
from zeroref.frontend.access import Frame, is_array, kind_of
from zeroref.model import LayoutReason

_RECORDS = frozenset({CursorKind.STRUCT_DECL, CursorKind.UNION_DECL})
_INTEGERS = frozenset(
    {
        TypeKind.BOOL,
        TypeKind.CHAR_U,
        TypeKind.UCHAR,
        TypeKind.USHORT,
        TypeKind.UINT,
        TypeKind.ULONG,
        TypeKind.ULONGLONG,
        TypeKind.CHAR_S,
        TypeKind.SCHAR,
        TypeKind.SHORT,
        TypeKind.INT,
        TypeKind.LONG,
        TypeKind.LONGLONG,
        TypeKind.ENUM,
    }
)
# Conversions that clang inserts and parentheses keep the value of their operand.
_PASS_THROUGH = frozenset({CursorKind.UNEXPOSED_EXPR, CursorKind.PAREN_EXPR})
_CONVERSIONS = _PASS_THROUGH | {CursorKind.CSTYLE_CAST_EXPR}
# Library calls that copy, clear or compare a whole object given its address and size.
_WHOLE_OBJECT_CALLS = frozenset({"memset", "memcpy", "memmove", "memcmp"})
_POINTER_TOKEN = "*"
_SECTION_ATTRIBUTES = frozenset({"section", "__section__"})
# TI pragmas that place a variable in a named section or at an address.
_PLACEMENT_PRAGMA = re.compile(
    rb"^[ \t]*#[ \t]*pragma[ \t]+(?:DATA_SECTION|LOCATION)[ \t]*\([ \t]*(\w+)[ \t]*,[^\n]*",
    re.MULTILINE,
)


@dataclass(frozen=True, slots=True)
class OffsetOf:
    """An ``offsetof`` expression: the records whose layout it reads, and its designators."""

    records: list[Cursor]
    members: list[Cursor]  # MEMBER_REF cursors


@dataclass(frozen=True, slots=True)
class Placement:
    """A pragma that places the variable ``name``, at bytes ``start:end`` of its file."""

    name: str
    start: int
    end: int


def record_of(value_type: Type) -> Cursor | None:
    """The struct or union that ``value_type``, or its array elements, are."""
    value_type = value_type.get_canonical()
    while is_array(value_type):
        value_type = value_type.element_type.get_canonical()
    if value_type.kind != TypeKind.RECORD:
        return None
    declaration = value_type.get_declaration()
    return declaration if kind_of(declaration) in _RECORDS else None


def cast_signals(cast: Cursor) -> list[tuple[LayoutReason, Cursor]]:
    """Records that an explicit cast reads as other bytes, or turns into a number."""
    operand = _operand(cast)
    if operand is None:  # error recovery can leave an expression without operands
        return []
    target, source = cast.type.get_canonical(), operand.type.get_canonical()
    target_record, source_record = _pointee_record(target), _pointee_record(source)
    if source_record is not None and target.kind in _INTEGERS:
        return [(LayoutReason.ADDRESS_TO_INT, source_record)]
    if (
        same_cursor(target_record, source_record)
        or _is_void_pointer(target)
        or _is_void_pointer(source)
    ):
        return []
    records = (record for record in (target_record, source_record) if record is not None)
    return [(LayoutReason.POINTER_CAST, record) for record in records]


def sizeof_record(size: Cursor, path: Sequence[Frame]) -> Cursor | None:
    """The record whose size ``size``, at the end of ``path``, takes.

    None when the size is a whole-object argument of a call such as
    ``memset(&x, 0, sizeof x)``, where it follows the object it goes with.
    """
    children = list(size.get_children())
    if not children:  # a built-in type, as in sizeof(int)
        return None
    operand = children[0]
    # A type operand shows only the type it names, so "struct S *" is told apart
    # by its tokens. Inside a macro they are the macro's, which keeps the
    # conservative answer.
    if kind_of(operand) == CursorKind.TYPE_REF and any(
        token.spelling == _POINTER_TOKEN for token in size.get_tokens()
    ):
        return None
    record = record_of(operand.type)
    if record is None or _sizes_object_of(record, path):
        return None
    return record


def offsetof_parts(expression: Cursor) -> OffsetOf | None:
    """The parts of ``expression`` if it is an ``offsetof``.

    libclang does not expose the expression kind; an offsetof is the only
    expression that names a type and then members.
    """
    children = list(expression.get_children())
    if not children or kind_of(children[0]) != CursorKind.TYPE_REF:
        return None
    members = [
        child
        for child in children[1:]
        if kind_of(child) == CursorKind.MEMBER_REF and child.referenced is not None
    ]
    if not members:  # such as va_arg(list, T)
        return None
    # Each designator reads the offset of a member in the record that holds it.
    candidates = [
        record_of(children[0].type),
        *(item.referenced.semantic_parent for item in members),
    ]
    return OffsetOf([record for record in candidates if record is not None], members)


def is_section_attribute(attribute: Cursor) -> bool:
    tokens = attribute.get_tokens()
    first = next(tokens, None)
    return first is not None and first.spelling in _SECTION_ATTRIBUTES


def placement_pragmas(source: bytes) -> Iterator[Placement]:
    for match in _PLACEMENT_PRAGMA.finditer(blank(source)):
        yield Placement(match.group(1).decode("ascii"), match.start(), match.end())


def same_cursor(first: Cursor | None, second: Cursor | None) -> bool:
    # Cursor equality asks libclang, which cannot compare with None.
    if first is None or second is None:
        return first is second
    return bool(first == second)


def _pointee_record(pointer: Type) -> Cursor | None:
    if pointer.kind != TypeKind.POINTER:
        return None
    return record_of(pointer.get_pointee())


def _is_void_pointer(value_type: Type) -> bool:
    return (
        value_type.kind is TypeKind.POINTER
        and value_type.get_pointee().get_canonical().kind is TypeKind.VOID
    )


def _sizes_object_of(record: Cursor, path: Sequence[Frame]) -> bool:
    """True if the size is an argument of a whole-object call on a ``record``."""
    position = len(path) - 1
    while position > 0 and path[position - 1].kind in _PASS_THROUGH:
        position -= 1
    call = path[position - 1] if position > 0 else None
    if call is None or call.kind != CursorKind.CALL_EXPR or path[position].index == 0:
        return False
    callee = call.cursor.referenced
    if callee is None or callee.spelling not in _WHOLE_OBJECT_CALLS:
        return False
    arguments = list(call.cursor.get_children())[1:]
    return any(
        _points_to(argument, record)
        for number, argument in enumerate(arguments, start=1)
        if number != path[position].index
    )


def _points_to(argument: Cursor, record: Cursor) -> bool:
    """True if ``argument``, before conversions to ``void *``, addresses a ``record``."""
    current: Cursor | None = argument
    while current is not None:
        value_type = current.type.get_canonical()
        if same_cursor(_pointee_record(value_type), record) or same_cursor(
            record_of(value_type), record
        ):
            return True
        current = _operand(current) if kind_of(current) in _CONVERSIONS else None
    return False


def _operand(expression: Cursor) -> Cursor | None:
    """The last child of a cast or conversion, which is the value it converts."""
    children = list(expression.get_children())
    return children[-1] if children else None
