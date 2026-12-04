from typing import cast

from clang.cindex import Cursor, CursorKind, Type, TypeKind

from zeroref.frontend.whole_object import call_arguments, lost_type


class IntType:
    kind = TypeKind.INT

    def get_canonical(self) -> "IntType":
        return self


class PointerType(IntType):
    kind = TypeKind.POINTER


class Childless:
    """An expression that error recovery left without an operand."""

    def __init__(self, kind: CursorKind, value_type: IntType) -> None:
        self.kind = kind
        self.type = cast(Type, value_type)

    def get_children(self) -> list[Cursor]:
        return []


class CallThroughUnknown:
    """A call whose callee libclang cannot name, with one childless argument."""

    kind = CursorKind.CALL_EXPR
    referenced = None

    def get_children(self) -> list[Cursor]:
        callee = Childless(CursorKind.UNEXPOSED_EXPR, IntType())
        argument = Childless(CursorKind.UNEXPOSED_EXPR, IntType())
        return [cast(Cursor, callee), cast(Cursor, argument)]


def never(function: Cursor) -> bool:
    return False


def test_conversion_without_an_operand_loses_no_record() -> None:
    conversion = Childless(CursorKind.CSTYLE_CAST_EXPR, PointerType())

    assert lost_type(cast(Cursor, conversion), [], is_library=never) is None


def test_argument_without_an_operand_hands_out_no_record() -> None:
    assert call_arguments(cast(Cursor, CallThroughUnknown()), [], is_library=never) == []
