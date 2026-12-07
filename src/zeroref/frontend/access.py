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
_RETURN = CursorKind.RETURN_STMT
# Expressions whose first operand is the object, or the pointer, they select a part of.
_PART_SELECTORS = frozenset({CursorKind.MEMBER_REF_EXPR, CursorKind.ARRAY_SUBSCRIPT_EXPR})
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
    # Nothing inside the operand of sizeof is evaluated, however deep.
    if any(frame.kind == CursorKind.CXX_UNARY_EXPR for frame in path[:-1]):
        return AccessKind.SIZEOF
    access = _access(path)
    if names_function:
        return access if access is AccessKind.CALL else AccessKind.ADDRESS
    # Calling through a function pointer reads the pointer.
    return AccessKind.READ if access is AccessKind.CALL else access


def _access(path: Sequence[Frame]) -> AccessKind:
    subject = path[-1]
    # An array is the object its elements belong to; a pointer only leads to one.
    # The array stays the subject when clang converts it to a pointer.
    subject_is_array = is_array(subject.cursor.type)
    for position in range(len(path) - 2, -1, -1):
        parent = path[position]
        if parent.kind is None or parent.kind in _TRANSPARENT:
            subject = parent
            continue
        is_first = subject.index == 0
        if is_first and _selects_element(parent, subject, subject_is_array=subject_is_array):
            subject, subject_is_array = parent, is_array(parent.cursor.type)
            continue
        if parent.kind == CursorKind.MEMBER_REF_EXPR and is_first:
            return AccessKind.READ  # through a pointer
        access = _operator_access(parent, is_first=is_first)
        # Anything else that uses an array as a pointer gives its address away.
        return AccessKind.ADDRESS if subject_is_array and access is AccessKind.READ else access
    return AccessKind.ADDRESS if subject_is_array else AccessKind.READ


def value_read(path: Sequence[Frame]) -> Cursor | None:
    """The value that the expression at ``path[-1]`` is part of, if that value is read.

    The value is the expression itself or what is selected around it: a
    member, an element, or the object that a pointer made from it points to,
    such as ``*p++``, ``*(T *)buffer`` or ``*get()``. None if that value is
    written, has its address taken or is discarded, or if error recovery
    dropped what the code does with it.
    """
    selected = subject = path[-1]
    access = AccessKind.READ
    for position in range(len(path) - 2, -1, -1):
        parent = path[position]
        if parent.kind is None or parent.kind in _TRANSPARENT:
            # In C only error recovery gives an expression a dependent type.
            if parent.cursor.type.kind == TypeKind.DEPENDENT:
                return None
            subject = parent
            continue
        is_first = subject.index == 0
        if (is_first and _selects_part(parent)) or _is_pointer(parent.cursor.type):
            selected = subject = parent
            continue
        if _discards(parent):
            return None
        access = _operator_access(parent, is_first=is_first)
        break
    return selected.cursor if access is AccessKind.READ else None


def _is_pointer(value_type: Type) -> bool:
    return bool(value_type.get_canonical().kind == TypeKind.POINTER)


def _discards(parent: Frame) -> bool:
    """True if ``parent`` drops the value of its operand unread."""
    # A record is never a condition, so a statement other than return only
    # evaluates it for nothing, as does a cast to void.
    if parent.kind == CursorKind.CSTYLE_CAST_EXPR:
        return bool(parent.cursor.type.get_canonical().kind == TypeKind.VOID)
    return parent.kind is not None and parent.kind != _RETURN and bool(parent.kind.is_statement())


def _selects_part(parent: Frame) -> bool:
    """True if ``parent`` picks a part of its first operand, or what it points to."""
    if parent.kind in _PART_SELECTORS:
        return True
    is_unary = parent.kind == CursorKind.UNARY_OPERATOR
    return is_unary and capi().unary_operator(parent.cursor) == UnaryOperator.DEREFERENCE


def _selects_element(parent: Frame, subject: Frame, *, subject_is_array: bool) -> bool:
    """True if ``parent`` picks a part of the object ``subject`` is, passing its access on."""
    if parent.kind == CursorKind.MEMBER_REF_EXPR:
        is_pointer = subject.cursor.type.get_canonical().kind == TypeKind.POINTER
        return subject_is_array or not is_pointer
    if not subject_is_array:
        return False
    if parent.kind == CursorKind.ARRAY_SUBSCRIPT_EXPR:
        return True
    is_unary = parent.kind == CursorKind.UNARY_OPERATOR
    return is_unary and capi().unary_operator(parent.cursor) == UnaryOperator.DEREFERENCE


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
    return AccessKind.READ
