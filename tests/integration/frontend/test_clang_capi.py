from pathlib import Path

import pytest
from clang.cindex import Cursor

from zeroref.frontend.clang_capi import capi
from zeroref.frontend.clang_session import create_index, parse_translation_unit


def declaration_named(directory: Path, source: str, name: str) -> Cursor:
    path = directory / "value.c"
    path.write_text(source, encoding="utf-8")
    tu = parse_translation_unit(create_index(), path, ["-x", "c"])
    (found,) = [item for item in tu.cursor.get_children() if item.spelling == name]
    return found


@pytest.mark.parametrize(
    ("source", "value"),
    [
        ("enum { LAST = 3 };\nint v = LAST * 2 + 1;", 7),
        ("double v = 1.5;", None),
        ("int w;\nint *v = &w;", None),
    ],
)
def test_integer_value_of_constant_expressions(
    tmp_path: Path, source: str, value: int | None
) -> None:
    *_, initializer = declaration_named(tmp_path, source, "v").get_children()

    assert capi().integer_value(initializer) == value


def test_integer_value_of_a_function_is_none(tmp_path: Path) -> None:
    function = declaration_named(tmp_path, "void v(void);", "v")

    assert capi().integer_value(function) is None


@pytest.mark.parametrize(("name", "invalid"), [("unknown", True), ("known", False)])
def test_a_field_of_an_unknown_type_is_an_invalid_declaration(
    tmp_path: Path, name: str, invalid: bool
) -> None:
    record = declaration_named(tmp_path, "struct S { Unknown unknown; int known; };", "S")
    (field,) = [item for item in record.get_children() if item.spelling == name]

    assert capi().is_invalid_declaration(field) is invalid
