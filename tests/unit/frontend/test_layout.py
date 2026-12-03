from typing import cast

from clang.cindex import Cursor, CursorKind

from zeroref.frontend.layout import cast_signals


class ChildlessCast:
    """A cast that error recovery left without an operand."""

    kind = CursorKind.CSTYLE_CAST_EXPR

    def get_children(self) -> list[Cursor]:
        return []


def test_cast_without_an_operand_signals_nothing() -> None:
    assert cast_signals(cast(Cursor, ChildlessCast())) == []
