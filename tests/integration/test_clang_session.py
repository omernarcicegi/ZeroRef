from pathlib import Path

import pytest
from clang.cindex import CursorKind, Diagnostic, TranslationUnit

from zeroref.frontend.clang_session import create_index, parse_translation_unit

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "c" / "smoke" / "smoke.c"
C_ARGS = ("-x", "c", "-std=gnu11")


def field_names(tu: TranslationUnit) -> list[str]:
    # An anonymous struct inside a typedef is visited twice by libclang, once on its
    # own and once under the typedef, so fields are deduplicated by source offset.
    fields_by_offset = {
        cursor.location.offset: cursor.spelling
        for cursor in tu.cursor.walk_preorder()
        if cursor.kind == CursorKind.FIELD_DECL
    }
    return [fields_by_offset[offset] for offset in sorted(fields_by_offset)]


def error_messages(tu: TranslationUnit) -> list[str]:
    return [diag.spelling for diag in tu.diagnostics if diag.severity >= Diagnostic.Error]


@pytest.fixture(scope="module")
def smoke_tu() -> TranslationUnit:
    return parse_translation_unit(create_index(), FIXTURE, C_ARGS)


def test_fixture_parses_without_errors(smoke_tu: TranslationUnit) -> None:
    assert error_messages(smoke_tu) == []


def test_struct_fields_are_visible_in_ast(smoke_tu: TranslationUnit) -> None:
    assert field_names(smoke_tu) == ["a", "b"]


def test_unsaved_bytes_replace_file_contents_on_disk() -> None:
    edited = FIXTURE.read_bytes().replace(b"int b;", b"int renamed;")

    tu = parse_translation_unit(create_index(), FIXTURE, C_ARGS, unsaved={FIXTURE: edited})

    assert field_names(tu) == ["a", "renamed"]


def test_missing_file_raises_file_not_found(tmp_path: Path) -> None:
    missing = tmp_path / "missing.c"

    with pytest.raises(FileNotFoundError):
        parse_translation_unit(create_index(), missing, C_ARGS)
