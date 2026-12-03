from dataclasses import dataclass

from clang.cindex import CursorKind, TypeKind

from zeroref.frontend.access import Frame, classify, kind_of
from zeroref.model import AccessKind


@dataclass(frozen=True)
class FakeType:
    kind: TypeKind

    def get_canonical(self) -> "FakeType":
        return self


@dataclass(frozen=True)
class FakeCursor:
    type: FakeType


class NewerCursor:
    """A cursor of a kind that the Python bindings do not know yet."""

    @property
    def kind(self) -> CursorKind:
        raise ValueError("Unknown cursor kind 999")


INT = FakeCursor(FakeType(TypeKind.INT))


def test_kind_unknown_to_the_bindings_is_none() -> None:
    assert kind_of(NewerCursor()) is None


def test_unknown_kinds_pass_the_access_through() -> None:
    path = [
        Frame(INT, CursorKind.CALL_EXPR, 0),
        Frame(INT, None, 0),
        Frame(INT, CursorKind.DECL_REF_EXPR, 0),
    ]

    assert classify(path, names_function=True) is AccessKind.CALL


def test_reference_without_a_deciding_parent_is_read() -> None:
    path = [Frame(INT, CursorKind.PAREN_EXPR, 0), Frame(INT, CursorKind.DECL_REF_EXPR, 0)]

    assert classify(path, names_function=False) is AccessKind.READ
