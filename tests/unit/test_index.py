from pathlib import Path

import pytest

from tests.builders import (
    Unit,
    Workspace,
    build_index,
    decl,
    error,
    lost,
    member,
    positional,
    record_id,
    ref,
    signal,
    whole_read,
    workspace,
)
from zeroref.errors import SourceReadError
from zeroref.index import UnitProblem
from zeroref.model import (
    AccessKind,
    FileRole,
    LayoutReason,
    SymbolAttribute,
    SymbolDecl,
    SymbolKind,
    WholeObjectUse,
)
from zeroref.suppression import KeepMarker
from zeroref.text_scan import MentionKind

HEADER = """\
    typedef struct T { int alpha; int beta; } T_t;
    extern T_t regs;
    extern int counter;
"""
MAIN = """\
    #include "regs.h"
    T_t regs;
    int counter;
    void run(void) { regs.beta = counter; }
"""


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return workspace(tmp_path, {"regs.h": HEADER, "main.c": MAIN, "other.c": MAIN})


def beta(ws: Workspace) -> SymbolDecl:
    return member(ws.span("regs.h", "beta"), "T")


def test_a_header_symbol_seen_by_many_units_and_configurations_is_one_symbol(
    ws: Workspace,
) -> None:
    units = [
        Unit(symbols=(beta(ws),), main_file=main_file, configuration=configuration)
        for main_file in ("main.c", "other.c")
        for configuration in ("Debug", "Release")
    ]

    index = build_index(ws, *units)

    assert index.symbols() == (beta(ws),)
    assert index.declarations(beta(ws).symbol_id) == (beta(ws),)


def test_a_repeated_header_reference_is_counted_once(ws: Workspace) -> None:
    write = ref(beta(ws), AccessKind.WRITE, ws.span("main.c", "beta"))
    units = [Unit((beta(ws),), (write,), main_file=name) for name in ("main.c", "other.c")]

    index = build_index(ws, *units)

    assert index.references(beta(ws).symbol_id) == (write,)


def test_references_at_one_place_with_different_access_are_kept_apart(ws: Workspace) -> None:
    place = ws.span("main.c", "beta")
    write = ref(beta(ws), AccessKind.WRITE, place)
    read = ref(beta(ws), AccessKind.READ, place)

    index = build_index(ws, Unit((beta(ws),), (write,)), Unit((beta(ws),), (read,)))

    assert set(index.references(beta(ws).symbol_id)) == {write, read}


@pytest.mark.parametrize("macro_first", [True, False])
def test_a_reference_inside_a_macro_in_any_configuration_is_inside_a_macro(
    ws: Workspace, macro_first: bool
) -> None:
    place = ws.span("main.c", "beta")
    plain = ref(beta(ws), AccessKind.WRITE, place)
    in_macro = ref(beta(ws), AccessKind.WRITE, place, in_macro=True)
    first, second = (in_macro, plain) if macro_first else (plain, in_macro)

    index = build_index(ws, Unit((beta(ws),), (first,)), Unit((beta(ws),), (second,)))

    assert index.references(beta(ws).symbol_id) == (in_macro,)


def test_the_definition_represents_a_symbol_declared_more_than_once(ws: Workspace) -> None:
    declaration = decl(ws.span("regs.h", "counter"), "counter", SymbolKind.GLOBAL, definition=False)
    definition = decl(ws.span("main.c", "counter"), "counter", SymbolKind.GLOBAL)

    index = build_index(ws, Unit((declaration,)), Unit((definition,), main_file="other.c"))

    assert index.symbols() == (definition,)
    assert set(index.declarations("c:@counter")) == {declaration, definition}


def test_symbols_are_listed_in_a_fixed_order(ws: Workspace) -> None:
    counter = decl(ws.span("main.c", "counter"), "counter", SymbolKind.GLOBAL)
    regs = decl(ws.span("main.c", "regs"), "regs", SymbolKind.GLOBAL)

    forward = build_index(ws, Unit((counter, regs, beta(ws))))
    backward = build_index(ws, Unit((beta(ws), regs, counter)))

    assert forward.symbols() == backward.symbols()


def test_the_role_of_a_file_comes_from_the_configuration(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {"main.c": MAIN, "driverlib/gpio.h": "int pin;\n"})

    index = build_index(ws)

    assert index.role_of(ws.path("driverlib/gpio.h")) is FileRole.VENDOR
    assert index.role_of(ws.path("main.c")) is FileRole.PROJECT


def test_positional_initializers_of_one_place_merge(ws: Workspace) -> None:
    place = ws.span("main.c", "counter")
    elided = positional(beta(ws), place, brace_elided=True)
    from_macro = positional(beta(ws), place, from_macro=True)

    index = build_index(
        ws,
        Unit((beta(ws),), positional_inits=(elided,)),
        Unit((beta(ws),), positional_inits=(from_macro,)),
    )

    assert index.positional_inits(beta(ws).symbol_id) == (
        positional(beta(ws), place, brace_elided=True, from_macro=True),
    )


def test_layout_signals_give_the_reasons_of_a_record(ws: Workspace) -> None:
    place = ws.span("main.c", "regs")
    signals = (signal("T", LayoutReason.SIZEOF_TYPE, place),)

    index = build_index(ws, Unit((beta(ws),), layout_signals=signals))

    assert index.layout_reasons(record_id("T")) == {LayoutReason.SIZEOF_TYPE}
    assert index.layout_reasons(record_id("Other")) == frozenset()


@pytest.mark.parametrize(
    ("attribute", "reason"),
    [
        (SymbolAttribute.VOLATILE, LayoutReason.VOLATILE),
        (SymbolAttribute.BITFIELD, LayoutReason.BITFIELD),
        (SymbolAttribute.UNION_MEMBER, LayoutReason.UNION),
        (SymbolAttribute.PACKED, LayoutReason.PACKED),
    ],
)
def test_a_member_attribute_makes_its_whole_record_layout_sensitive(
    ws: Workspace, attribute: SymbolAttribute, reason: LayoutReason
) -> None:
    alpha = member(ws.span("regs.h", "alpha"), "T", attributes={attribute})

    index = build_index(ws, Unit((alpha, beta(ws))))

    assert index.layout_reasons(record_id("T")) == {reason}


def test_a_volatile_instance_makes_its_record_layout_sensitive(ws: Workspace) -> None:
    regs = decl(
        ws.span("main.c", "regs"),
        "regs",
        SymbolKind.GLOBAL,
        attributes={SymbolAttribute.VOLATILE},
        type_record_id=record_id("T"),
    )

    index = build_index(ws, Unit((regs,)))

    assert index.layout_reasons(record_id("T")) == {LayoutReason.VOLATILE}


def test_a_record_inside_a_union_is_layout_sensitive(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {"reg.h": "union U { int all; struct BITS bit; };\n"})
    bit = decl(
        ws.span("reg.h", "bit"),
        "U::bit",
        SymbolKind.MEMBER,
        record_id="c:@U@U",
        attributes={SymbolAttribute.UNION_MEMBER},
        type_record_id=record_id("BITS"),
    )

    index = build_index(ws, Unit((bit,)))

    assert index.layout_reasons(record_id("BITS")) == {LayoutReason.UNION}


def test_an_instance_named_in_assembly_makes_its_record_layout_sensitive(tmp_path: Path) -> None:
    ws = workspace(
        tmp_path, {"main.c": MAIN, "boot.asm": "    MOVL XAR4, #_regs\n    MOVL XAR5, #_counter\n"}
    )
    regs = decl(ws.span("main.c", "regs"), "regs", SymbolKind.GLOBAL, type_record_id=record_id("T"))
    counter = decl(ws.span("main.c", "counter"), "counter", SymbolKind.GLOBAL)

    index = build_index(ws, Unit((regs, counter)))

    assert index.layout_reasons(record_id("T")) == {LayoutReason.ASM_MENTION}


@pytest.mark.parametrize("pattern", ["T", "t", "T_*", "regs"])
def test_configured_names_make_a_record_layout_sensitive(tmp_path: Path, pattern: str) -> None:
    ws = workspace(tmp_path, {"regs.h": HEADER, "main.c": MAIN}, {"layout_sensitive": [pattern]})
    typedef = decl(
        ws.span("regs.h", "T_t"), "T_t", SymbolKind.TYPEDEF, type_record_id=record_id("T")
    )
    regs = decl(ws.span("main.c", "regs"), "regs", SymbolKind.GLOBAL, type_record_id=record_id("T"))

    index = build_index(ws, Unit((beta(ws), typedef, regs)))

    assert index.layout_reasons(record_id("T")) == {LayoutReason.CONFIGURED}


def test_unmatched_configured_names_leave_a_record_alone(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {"regs.h": HEADER}, {"layout_sensitive": ["Other*"]})

    index = build_index(ws, Unit((beta(ws),)))

    assert index.layout_reasons(record_id("T")) == frozenset()


def test_the_reasons_of_a_record_reach_the_records_it_contains(tmp_path: Path) -> None:
    ws = workspace(
        tmp_path,
        {"nest.h": "struct Outer { struct Mid mid; };\nstruct Mid { struct Inner inner; };\n"},
    )
    mid = decl(
        ws.span("nest.h", "mid;"),
        "Outer::mid",
        SymbolKind.MEMBER,
        record_id=record_id("Outer"),
        type_record_id=record_id("Mid"),
    )
    inner = decl(
        ws.span("nest.h", "inner;"),
        "Mid::inner",
        SymbolKind.MEMBER,
        record_id=record_id("Mid"),
        type_record_id=record_id("Inner"),
    )
    place = ws.span("nest.h", "Outer")
    signals = (
        signal("Outer", LayoutReason.SIZEOF_TYPE, place),
        signal("Inner", LayoutReason.OFFSETOF, place),
    )

    index = build_index(ws, Unit((inner, mid), layout_signals=signals))

    assert index.layout_reasons(record_id("Outer")) == {LayoutReason.SIZEOF_TYPE}
    assert index.layout_reasons(record_id("Mid")) == {LayoutReason.SIZEOF_TYPE}
    assert index.layout_reasons(record_id("Inner")) == {
        LayoutReason.SIZEOF_TYPE,
        LayoutReason.OFFSETOF,
    }


def test_a_record_read_whole_reads_the_records_it_holds_by_value(tmp_path: Path) -> None:
    ws = workspace(
        tmp_path,
        {"nest.h": "struct Outer { struct Mid mid; };\nstruct Mid { struct Inner inner; };\n"},
    )
    mid = decl(
        ws.span("nest.h", "mid;"),
        "Outer::mid",
        SymbolKind.MEMBER,
        record_id=record_id("Outer"),
        type_record_id=record_id("Mid"),
    )
    inner = decl(
        ws.span("nest.h", "inner;"),
        "Mid::inner",
        SymbolKind.MEMBER,
        record_id=record_id("Mid"),
        type_record_id=record_id("Inner"),
    )
    # Inner is also read on its own, so the records reach it twice.
    reads = (
        whole_read("Mid", ws.span("nest.h", "Mid")),
        whole_read("Inner", ws.span("nest.h", "Inner")),
    )

    index = build_index(ws, Unit((inner, mid), whole_reads=reads))

    assert [index.is_read_whole(record_id(name)) for name in ("Outer", "Mid", "Inner")] == [
        False,
        True,
        True,
    ]


@pytest.mark.parametrize(
    ("callee_id", "read_whole"),
    [(None, True), ("c:@run", False), ("c:@missing", True)],
    ids=["unseen", "a function with a body", "a function without a body"],
)
def test_a_record_handed_where_its_reads_cannot_be_seen_is_read_whole(
    ws: Workspace, callee_id: str | None, read_whole: bool
) -> None:
    run = decl(ws.span("main.c", "run"), "run", SymbolKind.FUNCTION)
    use = WholeObjectUse(record_id("T"), ws.span("main.c", "regs.beta"), callee_id)

    index = build_index(ws, Unit((beta(ws), run), whole_object_uses=(use,)))

    assert index.is_read_whole(record_id("T")) is read_whole


def test_inactive_ranges_of_all_units_are_collected_by_file(ws: Workspace) -> None:
    hidden = ws.span("main.c", "int counter;")
    other = ws.span("other.c", "int counter;")
    units = [
        Unit(inactive_ranges=(hidden,)),
        Unit(inactive_ranges=(hidden,), configuration="Release"),
        Unit(inactive_ranges=(other,), main_file="other.c"),
    ]

    index = build_index(ws, *units)

    assert [item.pos.path for item in index.mentions("counter", {MentionKind.INACTIVE})] == [
        ws.path("main.c"),
        ws.path("other.c"),
    ]


def test_units_with_parse_errors_degrade_the_analysis(ws: Workspace) -> None:
    failed = UnitProblem("app", "Debug", ws.path("other.c"), (), "cannot read other.c")

    broken = Unit(diagnostics=(error(),), configuration="Release")

    index = build_index(ws, Unit((beta(ws),)), broken, problems=[failed])

    assert index.degraded
    assert index.problems == (
        UnitProblem("app", "Debug", ws.path("other.c"), (), "cannot read other.c"),
        UnitProblem("app", "Release", ws.path("main.c"), (error(),)),
    )


def test_units_without_errors_leave_the_analysis_whole(ws: Workspace) -> None:
    index = build_index(ws, Unit((beta(ws),)))

    assert not index.degraded
    assert index.problems == ()


def test_keep_markers_are_read_from_the_file(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {"main.c": "int spare; // zeroref:keep\n"})

    index = build_index(ws)

    assert index.keep_markers(ws.path("main.c")) == {1: KeepMarker(None, own_line=False)}


def test_a_file_that_cannot_be_read_is_named_in_the_error(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {"main.c": "int spare;\n"})
    index = build_index(ws)
    (tmp_path / "main.c").unlink()

    with pytest.raises(SourceReadError, match=r"main\.c"):
        index.keep_markers(ws.path("main.c"))


def test_a_file_is_read_once_so_the_analysis_sees_one_version_of_it(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {"main.c": "int spare; // zeroref:keep\n"})
    index = build_index(ws)
    first = (index.keep_markers(ws.path("main.c")), index.role_of(ws.path("main.c")))
    (tmp_path / "main.c").write_text("int spare;\n", encoding="utf-8")

    second = (index.keep_markers(ws.path("main.c")), index.role_of(ws.path("main.c")))

    assert second == first


def test_a_declaration_has_the_attributes_it_has_in_any_configuration(ws: Workspace) -> None:
    plain = beta(ws)
    volatile = member(ws.span("regs.h", "beta"), "T", attributes={SymbolAttribute.VOLATILE})

    index = build_index(ws, Unit((plain,)), Unit((volatile,), configuration="Release"))

    assert index.declarations(plain.symbol_id) == (volatile,)
    assert index.layout_reasons(record_id("T")) == {LayoutReason.VOLATILE}


def test_a_declaration_keeps_its_record_type_from_any_configuration(ws: Workspace) -> None:
    place = ws.span("main.c", "regs")
    untyped = decl(place, "regs", SymbolKind.GLOBAL)
    typed = decl(place, "regs", SymbolKind.GLOBAL, type_record_id=record_id("T"))

    index = build_index(ws, Unit((untyped,)), Unit((typed,), configuration="Release"))

    assert index.declarations("c:@regs") == (typed,)


@pytest.mark.parametrize("kind", [SymbolKind.LOCAL, SymbolKind.PARAMETER])
def test_configured_names_do_not_match_locals_or_parameters(
    tmp_path: Path, kind: SymbolKind
) -> None:
    ws = workspace(tmp_path, {"main.c": MAIN}, {"layout_sensitive": ["*Regs"]})
    local = decl(ws.span("main.c", "regs"), "run::tmpRegs", kind, type_record_id=record_id("Point"))

    index = build_index(ws, Unit((local,)))

    assert index.layout_reasons(record_id("Point")) == frozenset()


def test_a_name_lost_by_many_units_is_one_lost_use_per_place(ws: Workspace) -> None:
    first = ws.span("main.c", "counter", 2)
    second = ws.span("other.c", "counter", 2)
    units = [
        Unit(lost_mentions=(lost(span),), main_file=main_file)
        for main_file in ("other.c", "main.c")
        for span in (second, first)
    ]

    index = build_index(ws, *units)

    assert index.lost_uses("counter", member=False) == (first, second)
    assert index.lost_uses("counter", member=True) == ()
