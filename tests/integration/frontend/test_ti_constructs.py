from pathlib import Path
from typing import Any

import pytest
from clang.cindex import Cursor, CursorKind, Diagnostic, Index, TranslationUnit

from zeroref.config.schema import BuildConfiguration
from zeroref.frontend import ti_compat
from zeroref.frontend.clang_session import create_index, parse_translation_unit
from zeroref.frontend.ti_compat import (
    ISR_ANNOTATION,
    OverlayCache,
    compat_args,
    parse_with_overlay,
)
from zeroref.model import Core

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "c" / "ti_constructs"
ARCHITECTURE_OPTIONS = (
    "--silicon_version=28",
    "--large_memory_model",
    "--unified_memory",
    "--float_support=fpu64",
    "--cla_support=cla2",
    "--tmu_support=tmu0",
    "--vcu_support=vcrc",
    "--abi=eabi",
)
ISR_FORMS = {
    "isrKeyword",
    "isrUnderscore",
    "taskAttribute",
    "taskBackground",
    "taskDeclaredInHeader",
}


def parse(core: Core, name: str) -> TranslationUnit:
    configuration = BuildConfiguration(
        name="CPU1_RAM", core=core, compiler_options=ARCHITECTURE_OPTIONS
    )
    args = compat_args(core, configuration)
    return parse_with_overlay(create_index(), FIXTURES / name, args, OverlayCache())


def errors(tu: TranslationUnit) -> list[str]:
    return [
        f"{diagnostic.location.file}:{diagnostic.location.line}: {diagnostic.spelling}"
        for diagnostic in tu.diagnostics
        if diagnostic.severity >= Diagnostic.Error
    ]


def is_isr(cursor: Cursor) -> bool:
    return any(
        child.kind == CursorKind.ANNOTATE_ATTR and child.spelling == ISR_ANNOTATION
        for child in cursor.get_children()
    )


def isr_names(tu: TranslationUnit) -> set[str]:
    return {
        cursor.spelling
        for cursor in tu.cursor.walk_preorder()
        if cursor.kind == CursorKind.FUNCTION_DECL and is_isr(cursor)
    }


@pytest.mark.parametrize("name", ["common.c", "std_headers.c"])
@pytest.mark.parametrize("core", list(Core))
def test_shared_constructs_parse_without_errors_on_every_core(core: Core, name: str) -> None:
    assert errors(parse(core, name)) == []


@pytest.mark.parametrize(
    ("core", "name"), [(Core.C28X, "c28x.c"), (Core.CLA, "cla.cla"), (Core.CM, "cm.c")]
)
def test_core_specific_constructs_parse_without_errors(core: Core, name: str) -> None:
    assert errors(parse(core, name)) == []


@pytest.mark.parametrize("core", list(Core))
def test_every_isr_form_carries_the_interrupt_annotation(core: Core) -> None:
    assert isr_names(parse(core, "common.c")) == ISR_FORMS


def test_attribute_form_task_in_a_cla_file_is_an_isr() -> None:
    assert isr_names(parse(Core.CLA, "cla.cla")) == {"Cla1Task1"}


def test_overlay_keeps_source_offsets() -> None:
    raw = (FIXTURES / "common.c").read_bytes()

    tu = parse(Core.C28X, "common.c")

    function = next(
        cursor for cursor in tu.cursor.get_children() if cursor.spelling == "afterIsrForms"
    )
    assert function.location.offset == raw.index(b"afterIsrForms")


@pytest.mark.parametrize(("name", "parse_count"), [("c28x.c", 1), ("common.c", 2)])
def test_only_sources_with_attribute_form_isr_are_parsed_again(
    monkeypatch: pytest.MonkeyPatch, name: str, parse_count: int
) -> None:
    calls: list[Path] = []

    def counting_parse(index: Index, main_file: Path, *args: Any) -> TranslationUnit:
        calls.append(main_file)
        return parse_translation_unit(index, main_file, *args)

    monkeypatch.setattr(ti_compat, "parse_translation_unit", counting_parse)

    parse(Core.C28X, name)

    assert len(calls) == parse_count


def test_files_on_disk_are_not_changed() -> None:
    before = {path: path.read_bytes() for path in FIXTURES.iterdir()}

    parse(Core.CLA, "common.c")

    assert {path: path.read_bytes() for path in FIXTURES.iterdir()} == before


def test_overlay_cache_reads_each_file_once(tmp_path: Path) -> None:
    source = tmp_path / "task.cla"
    source.write_bytes(b"__attribute__((interrupt)) void task(void);\n")
    cache = OverlayCache()

    first = cache.overlay_for(source)
    source.write_bytes(b"void task(void);\n")

    assert first == b"__attribute__((zrisrattr)) void task(void);\n"
    assert cache.overlay_for(source) == first


def test_overlay_cache_remembers_files_without_attribute_form_isr(tmp_path: Path) -> None:
    source = tmp_path / "plain.c"
    source.write_bytes(b"void task(void);\n")
    cache = OverlayCache()

    first = cache.overlay_for(source)
    source.write_bytes(b"__attribute__((interrupt)) void task(void);\n")

    assert (first, cache.overlay_for(source)) == (None, None)
