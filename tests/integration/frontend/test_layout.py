from pathlib import Path

import pytest

from tests.integration.frontend.extraction import MAIN_FILE, accesses, extract_source
from zeroref.model import AccessKind, LayoutReason, SymbolKind, TranslationUnitFacts

RECORDS = """
    #include <stddef.h>
    #include <stdint.h>
    #include <string.h>
    #include <time.h>
    typedef struct { int a; int b; } T;
    struct S { int a; T t; };
    struct S s;
    T arr[3];
    int scalar;
    void *memory;
    uint16_t *buffer;
    struct tm start;
    void consume(size_t size);
    void (*consumer)(size_t size);
"""

Signal = tuple[str, LayoutReason]


def record_names(facts: TranslationUnitFacts) -> dict[str, str]:
    names = {item.symbol_id: item.name for item in facts.symbols if item.kind is SymbolKind.TAG}
    for item in facts.symbols:
        if item.record_id is not None:
            names.setdefault(item.record_id, item.qualified_name.rsplit("::", 1)[0])
    return names


def signals(facts: TranslationUnitFacts) -> set[Signal]:
    names = record_names(facts)
    return {(names[item.record_id], item.reason) for item in facts.layout_signals}


def signals_in(directory: Path, body: str, declarations: str = "") -> set[Signal]:
    source = f"{RECORDS}\n{declarations}\nvoid run(void)\n{{\n{body}\n}}\n"
    return signals(extract_source(directory, source))


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("uint16_t *words = (uint16_t *)&s;", {("S", LayoutReason.POINTER_CAST)}),
        ("struct S *view = (struct S *)buffer;", {("S", LayoutReason.POINTER_CAST)}),
        ("T *registers = (T *)0x5000;", {("T", LayoutReason.POINTER_CAST)}),
        ("uint32_t address = (uint32_t)&s;", {("S", LayoutReason.ADDRESS_TO_INT)}),
        ("uint32_t address = (uint32_t)arr;", {("T", LayoutReason.ADDRESS_TO_INT)}),
        ("void *any = (void *)&s;", set()),
        ("const struct S *same = (const struct S *)&s;", set()),
        ("struct S *allocated = (struct S *)memory;", set()),
        ("struct tm *view = (struct tm *)buffer;", set()),
        ("int value = (int)scalar;", set()),
    ],
)
def test_casts_reinterpreting_records_are_signals(
    tmp_path: Path, body: str, expected: set[Signal]
) -> None:
    assert signals_in(tmp_path, body) == expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("size_t n = sizeof(struct S);", {("S", LayoutReason.SIZEOF_TYPE)}),
        ("size_t n = sizeof s;", {("S", LayoutReason.SIZEOF_TYPE)}),
        ("size_t n = sizeof(arr) / sizeof(arr[0]);", {("T", LayoutReason.SIZEOF_TYPE)}),
        ("size_t n = sizeof(T[2]);", {("T", LayoutReason.SIZEOF_TYPE)}),
        ("size_t n = sizeof(struct S *);", set()),
        ("size_t n = sizeof(int);", set()),
        ("memset(&s, 0, sizeof(s));", set()),
        ("memcpy(&s, (struct S *)memory, sizeof(struct S));", set()),
        ("memcmp(arr, arr + 1, sizeof(T));", set()),
        ("memset(&s, 0, sizeof(T));", {("T", LayoutReason.SIZEOF_TYPE)}),
        ("memset(buffer, 0, sizeof(struct S));", {("S", LayoutReason.SIZEOF_TYPE)}),
        ("memset(&s, 0, (sizeof s));", set()),
        ("consume(sizeof(struct S));", {("S", LayoutReason.SIZEOF_TYPE)}),
        ("(*consumer)(sizeof(struct S));", {("S", LayoutReason.SIZEOF_TYPE)}),
    ],
)
def test_sizes_of_records_are_signals_outside_same_type_memory_calls(
    tmp_path: Path, body: str, expected: set[Signal]
) -> None:
    assert signals_in(tmp_path, body) == expected


def test_offsetof_is_a_signal_and_takes_the_member_address(tmp_path: Path) -> None:
    facts = extract_source(
        tmp_path,
        f"{RECORDS}\nsize_t first = offsetof(T, b);\nsize_t second = offsetof(struct S, t.b);\n",
    )

    assert signals(facts) == {("T", LayoutReason.OFFSETOF), ("S", LayoutReason.OFFSETOF)}
    assert accesses(facts, "T::b") == [AccessKind.ADDRESS, AccessKind.ADDRESS]
    assert accesses(facts, "S::t") == [AccessKind.ADDRESS]


def test_other_expressions_naming_a_type_are_not_offsetof(tmp_path: Path) -> None:
    facts = extract_source(
        tmp_path,
        f"{RECORDS}\n#include <stdarg.h>\nT next(va_list args) {{ return va_arg(args, T); }}\n",
    )

    assert facts.layout_signals == ()


@pytest.mark.parametrize(
    ("declarations", "expected"),
    [
        ('struct S placed __attribute__((section("ramgs1")));', {("S", LayoutReason.SECTION)}),
        ("struct S aligned __attribute__((aligned(4)));", set()),
        ('#pragma DATA_SECTION(s, "ramgs0")', {("S", LayoutReason.SECTION)}),
        ("#pragma LOCATION(arr, 0x8000)", {("T", LayoutReason.SECTION)}),
        ('#if 0\n#pragma DATA_SECTION(s, "ramgs0")\n#endif', set()),
        ('/*\n#pragma DATA_SECTION(s, "ramgs0")\n*/', set()),
        ('#pragma DATA_SECTION(scalar, "ramgs0")', set()),
        ('#pragma DATA_SECTION(elsewhere, "ramgs0")', set()),
        ('#pragma DATA_SECTION(start, "ramgs0")', set()),
    ],
)
def test_placed_records_are_signals(
    tmp_path: Path, declarations: str, expected: set[Signal]
) -> None:
    assert signals_in(tmp_path, "", declarations) == expected


def test_pragma_in_a_header_is_a_signal(tmp_path: Path) -> None:
    facts = extract_source(
        tmp_path,
        f'{RECORDS}\n#include "placement.h"\n',
        {"placement.h": '#pragma DATA_SECTION(s, "ramgs0")\n'},
    )

    (signal,) = facts.layout_signals
    assert (signal.span.start.line, signal.span.start.column) == (1, 1)
    assert signal.span.start.path.endswith("placement.h")


def test_signal_spans_the_cast(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, f"{RECORDS}\nuint32_t address = (uint32_t)&s;\n")

    (signal,) = facts.layout_signals
    source = (tmp_path / MAIN_FILE).read_bytes()
    assert source[signal.span.start.offset : signal.span.end_offset] == b"(uint32_t)&s"
