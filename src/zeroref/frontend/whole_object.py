"""Where a whole struct or union goes out of sight, so its members may be read unseen.

Members are tracked by name across every analyzed function, so a record handed
to a function whose body is analyzed hides nothing. Its members can be read
unseen only where that tracking ends: in a function without an analyzed body,
through a function pointer or a variadic argument, in inline assembly, or
behind a pointer that no longer has the record's type.
"""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

from clang.cindex import Cursor, CursorKind, Type, TypeKind

from zeroref.frontend.access import Frame, is_array, kind_of
from zeroref.frontend.layout import record_of, same_cursor

_PASS_THROUGH = frozenset({CursorKind.UNEXPOSED_EXPR, CursorKind.PAREN_EXPR})
_OBJECT_EXPRESSIONS = frozenset({CursorKind.DECL_REF_EXPR, CursorKind.MEMBER_REF_EXPR})
_RECORDS = frozenset({CursorKind.STRUCT_DECL, CursorKind.UNION_DECL})
# Library calls that never read what their first argument points to.
_FIRST_ARGUMENT_NOT_READ = frozenset({"memset", "memcpy", "memmove", "free"})
_FIRST_ARGUMENT = 1  # child 0 of a call is the function it calls


@dataclass(frozen=True, slots=True)
class HandedOut:
    record: Cursor
    callee: Cursor | None  # the function it goes to, if its body could show the reads


# Tells a function of the C library, whose body is never analyzed, from a project one.
IsLibrary = Callable[[Cursor], bool]


def reached_record(value_type: Type) -> Cursor | None:
    """The struct or union that a value of ``value_type`` is, or holds or points to."""
    value_type = value_type.get_canonical()
    while value_type.kind == TypeKind.POINTER or is_array(value_type):
        inner = value_type.get_pointee() if value_type.kind == TypeKind.POINTER else None
        value_type = (inner or value_type.element_type).get_canonical()
    return record_of(value_type)


def records_reached_from(record: Cursor) -> list[Cursor]:
    """``record`` and every record its members hold, hold arrays of or point to."""
    found: dict[str, Cursor] = {}
    pending = [record]
    while pending:
        current = pending.pop()
        key = str(current.get_usr())
        if key in found:
            continue
        found[key] = current
        pending.extend(_member_records(current.get_definition() or current))
    return list(found.values())


def call_arguments(call: Cursor, path: Sequence[Frame], is_library: IsLibrary) -> list[HandedOut]:
    """Records that the call at the end of ``path`` hands to its callee."""
    if _in_sizeof(path):
        return []
    children = list(call.get_children())
    referenced = call.referenced
    is_direct = referenced is not None and kind_of(referenced) == CursorKind.FUNCTION_DECL
    callee = referenced if is_direct else None
    fixed = len(list(callee.get_arguments())) if callee is not None else 0
    variadic = callee is not None and _is_variadic(callee)
    handed: list[HandedOut] = []
    for number, argument in enumerate(children[_FIRST_ARGUMENT:]):
        record = reached_record(_before_conversions(argument).type)
        if record is None:
            continue
        if number == 0 and callee is not None and _never_reads_first(callee, is_library):
            continue
        unseen = callee is None or (variadic and number >= fixed)
        handed.append(HandedOut(record, None if unseen else callee))
    return handed


def lost_type(conversion: Cursor, path: Sequence[Frame], is_library: IsLibrary) -> Cursor | None:
    """The record whose pointer the conversion at the end of ``path`` turns into another type."""
    target = conversion.type.get_canonical()
    is_explicit = kind_of(conversion) == CursorKind.CSTYLE_CAST_EXPR
    # Implicitly a pointer converts only to another pointer or a truth value.
    if target.kind == TypeKind.VOID or (not is_explicit and target.kind != TypeKind.POINTER):
        return None
    children = list(conversion.get_children())
    if not children:  # error recovery can leave an expression without operands
        return None
    source = children[-1].type.get_canonical()
    if source.kind != TypeKind.POINTER and not is_array(source):
        return None
    record = reached_record(source)
    if record is None or same_cursor(reached_record(target), record):
        return None
    if _in_sizeof(path) or _is_unread_first_argument(path, is_library):
        return None
    return record


def asm_operands(statement: Cursor) -> list[Cursor]:
    """Records that inline assembly reads or writes as operands."""
    records = (
        reached_record(cursor.type)
        for cursor in statement.walk_preorder()
        if kind_of(cursor) in _OBJECT_EXPRESSIONS
    )
    return [record for record in records if record is not None]


def _member_records(record: Cursor) -> Iterator[Cursor]:
    for child in record.get_children():
        kind = kind_of(child)
        if kind in _RECORDS:  # a record defined inside, such as an anonymous member
            yield child
        elif kind == CursorKind.FIELD_DECL and (inner := reached_record(child.type)) is not None:
            yield inner


def _never_reads_first(callee: Cursor, is_library: IsLibrary) -> bool:
    return callee.spelling in _FIRST_ARGUMENT_NOT_READ and is_library(callee)


def _is_variadic(function: Cursor) -> bool:
    # A function declared without a prototype takes any arguments; its
    # definition, when this unit has it, tells whether it is variadic.
    function_type = (function.get_definition() or function).type.get_canonical()
    if function_type.kind != TypeKind.FUNCTIONPROTO:
        return False
    return bool(function_type.is_function_variadic())


def _before_conversions(expression: Cursor) -> Cursor:
    current = expression
    while kind_of(current) in _PASS_THROUGH:
        children = list(current.get_children())
        if not children:
            break
        current = children[-1]
    return current


def _in_sizeof(path: Sequence[Frame]) -> bool:
    # Nothing inside the operand of sizeof is evaluated, however deep.
    return any(frame.kind == CursorKind.CXX_UNARY_EXPR for frame in path[:-1])


def _is_unread_first_argument(path: Sequence[Frame], is_library: IsLibrary) -> bool:
    """True if the end of ``path`` is the first argument of a call that never reads it."""
    position = len(path) - 1
    while position > 0 and path[position - 1].kind in _PASS_THROUGH:
        position -= 1
    if position == 0 or path[position].index != _FIRST_ARGUMENT:
        return False
    call = path[position - 1]
    if call.kind != CursorKind.CALL_EXPR:
        return False
    callee = call.cursor.referenced
    if callee is None or kind_of(callee) != CursorKind.FUNCTION_DECL:
        return False
    return _never_reads_first(callee, is_library)
