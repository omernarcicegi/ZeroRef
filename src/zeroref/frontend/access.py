"""How an expression that names a symbol uses it."""

from collections.abc import Sequence
from dataclasses import dataclass

from clang.cindex import Cursor, CursorKind, Type, TypeKind

from zeroref.frontend.clang_capi import BinaryOperator, UnaryOperator, capi
from zeroref.model import AccessKind

# Nodes that pass the access of their operand through unchanged.
_TRANSPARENT = frozenset({CursorKind.PAREN_EXPR, CursorKind.UNEXPOSED_EXPR})
_ARRAY_TYPES = frozenset(
    {
        TypeKind.CONSTANTARRAY,
        TypeKind.INCOMPLETEARRAY,
        TypeKind.VARIABLEARRAY,
        TypeKind.DEPENDENTSIZEDARRAY,
    }
)
_UNARY_ACCESS: dict[int, AccessKind] = {
    UnaryOperator.POST_INCREMENT: AccessKind.READ_WRITE,
    UnaryOperator.POST_DECREMENT: AccessKind.READ_WRITE,
    UnaryOperator.PRE_INCREMENT: AccessKind.READ_WRITE,
    UnaryOperator.PRE_DECREMENT: AccessKind.READ_WRITE,
    UnaryOperator.ADDRESS_OF: AccessKind.ADDRESS,
}


@dataclass(slots=True)
class Frame:
    """A cursor on the path from the translation unit to the visited cursor."""

    cursor: Cursor
    kind: CursorKind | None  # None for kinds newer than the Python bindings
    index: int  # position among the parent's children


def kind_of(cursor: Cursor) -> CursorKind | None:
    try:
        return cursor.kind
    except ValueError:  # The bindings do not know every kind the library reports.
        return None


def is_array(value_type: Type) -> bool:
    return value_type.get_canonical().kind in _ARRAY_TYPES


def classify(path: Sequence[Frame], *, names_function: bool) -> AccessKind:
    """Access of the reference at ``path[-1]`` to the symbol it names."""
    access = _access(path)
    if names_function:
        return access if access is AccessKind.CALL else AccessKind.ADDRESS
    # Calling through a function pointer reads the pointer.
    return AccessKind.READ if access is AccessKind.CALL else access


def _access(path: Sequence[Frame]) -> AccessKind:
    subject = path[-1]
    # An array is the object its elements belong to; a pointer only leads to one.
    subject_is_array = is_array(subject.cursor.type)
    for position in range(len(path) - 2, -1, -1):
        parent = path[position]
        if parent.kind is None or parent.kind in _TRANSPARENT:
            subject = parent
            continue
        is_first = subject.index == 0
        if parent.kind == CursorKind.MEMBER_REF_EXPR and is_first:
            if subject.cursor.type.get_canonical().kind == TypeKind.POINTER:
                return AccessKind.READ
            subject, subject_is_array = parent, is_array(parent.cursor.type)
            continue
        if parent.kind == CursorKind.ARRAY_SUBSCRIPT_EXPR and is_first and subject_is_array:
            subject, subject_is_array = parent, is_array(parent.cursor.type)
            continue
        return _operator_access(parent, is_first=is_first)
    return AccessKind.READ


def _operator_access(parent: Frame, *, is_first: bool) -> AccessKind:
    kind = parent.kind
    if kind == CursorKind.BINARY_OPERATOR:
        is_assignment = capi().binary_operator(parent.cursor) == BinaryOperator.ASSIGN
        return AccessKind.WRITE if is_first and is_assignment else AccessKind.READ
    if kind == CursorKind.COMPOUND_ASSIGNMENT_OPERATOR and is_first:
        return AccessKind.READ_WRITE
    if kind == CursorKind.UNARY_OPERATOR:
        return _UNARY_ACCESS.get(capi().unary_operator(parent.cursor), AccessKind.READ)
    if kind == CursorKind.CALL_EXPR and is_first:
        return AccessKind.CALL
    return AccessKind.SIZEOF if kind == CursorKind.CXX_UNARY_EXPR else AccessKind.READ
