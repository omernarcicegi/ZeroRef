from pathlib import Path

import pytest

from tests.builders import (
    Unit,
    Workspace,
    decl,
    error,
    lost,
    member,
    positional,
    record_id,
    ref,
    run_analysis,
    signal,
    whole_read,
    workspace,
)
from zeroref.analysis.analyzer import AnalysisResult
from zeroref.analysis.rules import report_scope
from zeroref.index import UnitProblem
from zeroref.model import (
    AccessKind,
    Confidence,
    Finding,
    Fixability,
    LayoutReason,
    RiskKind,
    RiskTag,
    RuleId,
    SourceSpan,
    SymbolAttribute,
    SymbolDecl,
    SymbolKind,
    Uncertainty,
    Unevaluated,
    UnevaluatedReason,
    UnionBranch,
)

HEADER = """\
    typedef struct T { int alpha; int beta; } T_t;
    extern T_t regs;
    extern int counter;
"""
MAIN = """\
    #include "regs.h"
    T_t regs = { .alpha = 1, .beta = 2 };
    int counter;
    static int hidden;
    void run(void) { counter = regs.alpha + hidden; }
"""
FILES = {"regs.h": HEADER, "main.c": MAIN}


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return workspace(tmp_path, FILES)


def beta(ws: Workspace) -> SymbolDecl:
    return member(ws.span("regs.h", "beta"), "T")


def counter(ws: Workspace, *, attributes: tuple[SymbolAttribute, ...] = ()) -> SymbolDecl:
    return decl(ws.span("main.c", "counter;"), "counter", SymbolKind.GLOBAL, attributes=attributes)


def beta_init(ws: Workspace) -> SourceSpan:
    return ws.span("main.c", ".beta")


def only(result: AnalysisResult) -> Finding:
    (finding,) = result.findings
    return finding


def rules(result: AnalysisResult) -> list[RuleId]:
    return [item.rule for item in result.findings]


def test_a_member_nothing_refers_to_is_unused(ws: Workspace) -> None:
    result = run_analysis(ws, Unit((beta(ws),)))

    assert result.findings == (
        Finding(
            rule=RuleId.UNUSED_MEMBER,
            symbol=beta(ws),
            confidence=Confidence.CERTAIN,
            uncertainty=(),
            risks=(),
            fixability=Fixability.AUTO,
            manual_reasons=(),
            related=(),
        ),
    )


def test_a_member_that_is_only_initialized_is_write_only(ws: Workspace) -> None:
    init = ref(beta(ws), AccessKind.INIT, beta_init(ws))

    finding = only(run_analysis(ws, Unit((beta(ws),), (init,))))

    assert (finding.rule, finding.related) == (RuleId.WRITE_ONLY_MEMBER, (beta_init(ws),))


@pytest.mark.parametrize(
    ("kind", "name", "unused", "write_only"),
    [
        (SymbolKind.GLOBAL, "counter", RuleId.UNUSED_GLOBAL, RuleId.WRITE_ONLY_GLOBAL),
        (SymbolKind.STATIC, "hidden", RuleId.UNUSED_STATIC, RuleId.WRITE_ONLY_STATIC),
    ],
)
def test_variables_are_unused_or_write_only(
    ws: Workspace, kind: SymbolKind, name: str, unused: RuleId, write_only: RuleId
) -> None:
    variable = decl(ws.span("main.c", f"{name};"), name, kind)
    write = ref(variable, AccessKind.WRITE, ws.span("main.c", name, occurrence=2))

    assert rules(run_analysis(ws, Unit((variable,)))) == [unused]
    assert rules(run_analysis(ws, Unit((variable,), (write,)))) == [write_only]


def test_write_only_findings_list_each_write_once(ws: Workspace) -> None:
    variable = counter(ws)
    write = ws.span("main.c", "counter =")
    writes = (
        ref(variable, AccessKind.WRITE, write),
        ref(variable, AccessKind.INIT, write),
        ref(variable, AccessKind.INIT, ws.span("main.c", "counter;")),
    )

    finding = only(run_analysis(ws, Unit((variable,), writes)))

    assert finding.related == (ws.span("main.c", "counter;"), write)


@pytest.mark.parametrize(
    "access",
    [
        AccessKind.READ,
        AccessKind.READ_WRITE,
        AccessKind.ADDRESS,
        AccessKind.SIZEOF,
        AccessKind.CALL,
        AccessKind.TYPE_USE,
        AccessKind.MACRO_USE,
    ],
)
def test_every_access_but_a_plain_write_is_a_use(ws: Workspace, access: AccessKind) -> None:
    use = ref(beta(ws), access, ws.span("main.c", "regs.alpha"))

    assert run_analysis(ws, Unit((beta(ws),), (use,))).findings == ()


def test_a_write_inside_a_macro_expansion_is_a_use(ws: Workspace) -> None:
    write = ref(beta(ws), AccessKind.WRITE, ws.span("main.c", "regs.alpha"), in_macro=True)

    assert run_analysis(ws, Unit((beta(ws),), (write,))).findings == ()


def test_a_read_in_any_configuration_is_a_use(ws: Workspace) -> None:
    place = ws.span("main.c", "regs.alpha")
    debug = Unit((beta(ws),), (ref(beta(ws), AccessKind.WRITE, place),))
    release = Unit((beta(ws),), (ref(beta(ws), AccessKind.READ, place),), configuration="Release")

    assert run_analysis(ws, debug, release).findings == ()


def test_a_read_in_vendor_code_is_a_use(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {**FILES, "driverlib/use.c": "int get(void) { return regs.beta; }\n"})
    read = ref(beta(ws), AccessKind.READ, ws.span("driverlib/use.c", "beta"))

    assert run_analysis(ws, Unit((beta(ws),), (read,))).findings == ()


@pytest.mark.parametrize(
    ("name", "settings"),
    [
        ("driverlib/regs.h", {}),
        ("Debug/syscfg/regs.h", {}),
        ("lib/regs.h", {"vendor": ["lib/**"]}),
        ("skip/regs.h", {"exclude": ["skip/**"]}),
    ],
)
def test_symbols_declared_outside_the_project_code_are_not_reported(
    tmp_path: Path, name: str, settings: dict[str, object]
) -> None:
    ws = workspace(tmp_path, {name: HEADER}, settings)
    hidden = member(ws.span(name, "beta"), "T")

    assert run_analysis(ws, Unit((hidden,))).findings == ()


def test_a_symbol_also_declared_in_vendor_code_is_not_reported(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {**FILES, "driverlib/extern.h": "extern int counter;\n"})
    vendor = decl(
        ws.span("driverlib/extern.h", "counter"), "counter", SymbolKind.GLOBAL, definition=False
    )

    assert run_analysis(ws, Unit((counter(ws), vendor))).findings == ()


def test_a_variable_defined_outside_the_analyzed_code_is_not_reported(ws: Workspace) -> None:
    declaration = decl(ws.span("regs.h", "counter"), "counter", SymbolKind.GLOBAL, definition=False)
    write = ref(declaration, AccessKind.WRITE, ws.span("main.c", "counter ="))

    assert run_analysis(ws, Unit((declaration,), (write,))).findings == ()


@pytest.mark.parametrize(
    "kind",
    [
        SymbolKind.LOCAL,
        SymbolKind.PARAMETER,
        SymbolKind.FUNCTION,
        SymbolKind.MACRO,
        SymbolKind.TYPEDEF,
        SymbolKind.TAG,
        SymbolKind.ENUM_CONSTANT,
    ],
)
def test_symbols_of_later_rules_are_not_reported_yet(ws: Workspace, kind: SymbolKind) -> None:
    symbol = decl(ws.span("main.c", "hidden"), "hidden", kind)

    assert run_analysis(ws, Unit((symbol,))).findings == ()


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("boot.asm", "    MOVL XAR4, #_counter\n"),
        ("boot.asm", "    .ref counter\n"),
        ("link.cmd", "SECTIONS { counter : > RAMM0 }\n"),
        ("main.c", "#pragma RETAIN(counter)\nint counter;\n"),
    ],
)
def test_a_name_used_by_assembly_the_linker_or_retain_is_a_use(
    tmp_path: Path, name: str, text: str
) -> None:
    ws = workspace(tmp_path, {**FILES, name: text})

    assert run_analysis(ws, Unit((counter(ws),))).findings == ()


@pytest.mark.parametrize(
    "placement",
    [
        '#pragma DATA_SECTION(counter, "shared")\n',
        "#pragma LOCATION(counter, 0x3F800)\n",
    ],
)
def test_a_variable_placed_by_a_pragma_is_layout_sensitive(tmp_path: Path, placement: str) -> None:
    ws = workspace(tmp_path, {**FILES, "main.c": placement + "int counter;\n"})

    finding = only(run_analysis(ws, Unit((counter(ws),))))

    assert finding.risks == (RiskTag(RiskKind.LAYOUT_SENSITIVE, LayoutReason.SECTION),)
    assert finding.fixability is Fixability.MANUAL


def test_a_variable_placed_by_a_section_attribute_is_layout_sensitive(ws: Workspace) -> None:
    placed = counter(ws, attributes=(SymbolAttribute.SECTION,))

    finding = only(run_analysis(ws, Unit((placed,))))

    assert finding.risks == (RiskTag(RiskKind.LAYOUT_SENSITIVE, LayoutReason.SECTION),)


def test_a_member_named_in_inactive_code_is_uncertain(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {**FILES, "debug.c": "#ifdef DEBUG\nint b = regs.beta;\n#endif\n"})
    hidden = ws.span("debug.c", "int b = regs.beta;")

    finding = only(run_analysis(ws, Unit((beta(ws),), inactive_ranges=(hidden,))))

    assert finding.uncertainty == (Uncertainty.INACTIVE_MENTION,)
    assert finding.confidence is Confidence.UNCERTAIN
    assert (finding.fixability, finding.manual_reasons) == (
        Fixability.MANUAL,
        ("inactive-mention",),
    )


def test_a_member_name_in_inactive_code_without_member_access_is_no_mention(
    tmp_path: Path,
) -> None:
    ws = workspace(tmp_path, {**FILES, "debug.c": "#ifdef DEBUG\nint beta;\n#endif\n"})
    hidden = ws.span("debug.c", "int beta;")

    finding = only(run_analysis(ws, Unit((beta(ws),), inactive_ranges=(hidden,))))

    assert finding.confidence is Confidence.CERTAIN


def test_a_variable_named_in_inactive_code_is_uncertain(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {**FILES, "debug.c": "#ifdef DEBUG\nint b = counter;\n#endif\n"})
    hidden = ws.span("debug.c", "int b = counter;")

    finding = only(run_analysis(ws, Unit((counter(ws),), inactive_ranges=(hidden,))))

    assert finding.uncertainty == (Uncertainty.INACTIVE_MENTION,)


@pytest.mark.parametrize(
    ("header", "kept"),
    [
        ("typedef struct T { int alpha; int beta; } T_t; // zeroref:keep\n", True),
        ("typedef struct T { int alpha;\n// zeroref:keep\nint beta; } T_t;\n", True),
        ("typedef struct T { int alpha; int beta; } T_t; // zeroref:keep(unused-member)\n", True),
        ("typedef struct T { int alpha; int beta; } T_t; // zeroref:keep(unused-global)\n", False),
    ],
)
def test_keep_markers_keep_a_symbol_from_their_rules(
    tmp_path: Path, header: str, kept: bool
) -> None:
    ws = workspace(tmp_path, {"regs.h": header})

    result = run_analysis(ws, Unit((beta(ws),)))

    assert rules(result) == ([] if kept else [RuleId.UNUSED_MEMBER])


def test_a_keep_marker_on_any_declaration_keeps_the_symbol(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {**FILES, "regs.h": "extern int counter; // zeroref:keep\n"})
    declaration = decl(ws.span("regs.h", "counter"), "counter", SymbolKind.GLOBAL, definition=False)

    assert run_analysis(ws, Unit((declaration, counter(ws)))).findings == ()


@pytest.mark.parametrize(
    ("text", "settings", "kept"),
    [
        ("struct T { int rsvd1; };\n", {}, True),
        ("struct T { int Reserved2; };\n", {}, True),
        ("struct T { int debugOnly; };\n", {"keep": {"names": ["debug*"]}}, True),
        ("struct T { int rsvd1; };\n", {"keep": {"names": ["debug*"]}}, False),
    ],
)
def test_keep_names_keep_matching_symbols(
    tmp_path: Path, text: str, settings: dict[str, object], kept: bool
) -> None:
    ws = workspace(tmp_path, {"regs.h": text}, settings)
    name = text.removeprefix("struct T { int ").removesuffix("; };\n")
    spare = member(ws.span("regs.h", name), "T")

    assert bool(run_analysis(ws, Unit((spare,))).findings) is not kept


def test_disabled_rules_are_not_reported(tmp_path: Path) -> None:
    ws = workspace(tmp_path, FILES, {"rules": {"unused-member": False}})
    init = ref(beta(ws), AccessKind.INIT, beta_init(ws))

    assert run_analysis(ws, Unit((beta(ws),))).findings == ()
    assert rules(run_analysis(ws, Unit((beta(ws),), (init,)))) == [RuleId.WRITE_ONLY_MEMBER]


def test_symbols_of_public_headers_are_reported_for_manual_removal(tmp_path: Path) -> None:
    ws = workspace(tmp_path, FILES, {"public_api": ["regs.h"]})

    finding = only(run_analysis(ws, Unit((beta(ws),))))

    assert finding.risks == (RiskTag(RiskKind.PUBLIC_API),)
    assert (finding.fixability, finding.manual_reasons) == (Fixability.MANUAL, ("public-api",))


def test_volatile_symbols_are_reported_for_manual_removal(ws: Workspace) -> None:
    ready = counter(ws, attributes=(SymbolAttribute.VOLATILE,))
    write = ref(ready, AccessKind.WRITE, ws.span("main.c", "counter ="))

    finding = only(run_analysis(ws, Unit((ready,), (write,))))

    assert (finding.rule, finding.risks) == (
        RuleId.WRITE_ONLY_GLOBAL,
        (RiskTag(RiskKind.VOLATILE),),
    )


def test_members_of_layout_sensitive_records_carry_every_reason_in_order(ws: Workspace) -> None:
    place = ws.span("main.c", "regs =")
    signals = (
        signal("T", LayoutReason.OFFSETOF, place),
        signal("T", LayoutReason.POINTER_CAST, place),
    )
    alpha = member(ws.span("regs.h", "alpha"), "T", attributes={SymbolAttribute.UNION_MEMBER})
    alpha_read = ref(alpha, AccessKind.READ, ws.span("main.c", "alpha +"))

    finding = only(run_analysis(ws, Unit((alpha, beta(ws)), (alpha_read,), signals)))

    assert finding.risks == (
        RiskTag(RiskKind.LAYOUT_SENSITIVE, LayoutReason.POINTER_CAST),
        RiskTag(RiskKind.LAYOUT_SENSITIVE, LayoutReason.OFFSETOF),
        RiskTag(RiskKind.LAYOUT_SENSITIVE, LayoutReason.UNION),
    )
    assert finding.manual_reasons == (
        "layout-sensitive(pointer-cast)",
        "layout-sensitive(offsetof)",
        "layout-sensitive(union)",
    )


@pytest.mark.parametrize(
    ("brace_elided", "from_macro", "risks"),
    [
        (True, False, (RiskTag(RiskKind.BRACE_ELISION),)),
        (False, True, (RiskTag(RiskKind.IN_MACRO),)),
        (False, False, ()),
    ],
)
def test_positional_initializers_that_cannot_be_edited_need_manual_removal(
    ws: Workspace, brace_elided: bool, from_macro: bool, risks: tuple[RiskTag, ...]
) -> None:
    element = ws.span("main.c", "2")
    init = ref(beta(ws), AccessKind.INIT, element)
    inits = (positional(beta(ws), element, brace_elided=brace_elided, from_macro=from_macro),)

    finding = only(run_analysis(ws, Unit((beta(ws),), (init,), positional_inits=inits)))

    assert finding.risks == risks


@pytest.mark.parametrize("written", [False, True], ids=["unused", "written"])
def test_members_of_a_record_read_whole_are_not_reported(ws: Workspace, written: bool) -> None:
    writes = (ref(beta(ws), AccessKind.INIT, beta_init(ws)),) if written else ()
    read = whole_read("T", ws.span("main.c", "regs.alpha"))

    result = run_analysis(ws, Unit((beta(ws),), writes, whole_reads=(read,)))

    assert result.findings == ()


def alternative(ws: Workspace, name: str) -> SymbolDecl:
    """A member of ``T`` taken as a union, each member its own alternative."""
    span = ws.span("regs.h", name)
    branch = UnionBranch(record_id("T"), member(span, "T").symbol_id)
    return member(span, "T", union_branches=(branch,))


@pytest.mark.parametrize("written", [False, True], ids=["unused", "written"])
def test_a_member_whose_storage_another_alternative_reads_is_not_reported(
    ws: Workspace, written: bool
) -> None:
    alpha, beta_alternative = alternative(ws, "alpha"), alternative(ws, "beta")
    alpha_read = ref(alpha, AccessKind.READ, ws.span("main.c", "alpha +"))
    writes = (ref(beta_alternative, AccessKind.INIT, beta_init(ws)),) if written else ()

    result = run_analysis(ws, Unit((alpha, beta_alternative), (alpha_read, *writes)))

    assert result.findings == ()


def test_a_member_whose_other_alternatives_are_only_written_is_reported(ws: Workspace) -> None:
    alpha, beta_alternative = alternative(ws, "alpha"), alternative(ws, "beta")
    alpha_write = ref(alpha, AccessKind.WRITE, ws.span("main.c", "alpha +"))

    result = run_analysis(ws, Unit((alpha, beta_alternative), (alpha_write,)))

    assert [(item.symbol.name, item.rule, item.confidence) for item in result.findings] == [
        ("alpha", RuleId.WRITE_ONLY_MEMBER, Confidence.CERTAIN),
        ("beta", RuleId.UNUSED_MEMBER, Confidence.CERTAIN),
    ]


def test_symbols_defined_outside_the_report_scope_are_not_reported(ws: Workspace) -> None:
    invalid = decl(
        ws.span("regs.h", "regs"),
        "regs",
        SymbolKind.GLOBAL,
        definition=True,
        attributes=(SymbolAttribute.INVALID,),
    )
    scope = report_scope([], ["regs.h"], ws.root)

    result = run_analysis(ws, Unit((beta(ws), invalid, counter(ws))), scope=scope)

    assert ([item.symbol.name for item in result.findings], result.unevaluated) == (["counter"], ())


def test_a_degraded_analysis_makes_every_finding_uncertain(ws: Workspace) -> None:
    broken = Unit(diagnostics=(error(),), main_file="other.c")
    failed = UnitProblem("app", "Release", ws.path("main.c"), (), "cannot read main.c")

    result = run_analysis(ws, Unit((beta(ws), counter(ws))), broken, problems=[failed])

    assert result.degraded
    assert result.problems == (
        UnitProblem("app", "Debug", ws.path("other.c"), (error(),)),
        failed,
    )
    assert {(item.uncertainty, item.fixability) for item in result.findings} == {
        ((Uncertainty.DEGRADED,), Fixability.MANUAL)
    }


def test_a_would_be_finding_whose_declaration_is_invalid_is_not_evaluated(
    ws: Workspace,
) -> None:
    invalid = member(ws.span("regs.h", "beta"), "T", attributes=(SymbolAttribute.INVALID,))

    result = run_analysis(ws, Unit((invalid,), diagnostics=(error(),)))

    assert result.findings == ()
    assert result.unevaluated == (
        Unevaluated(RuleId.UNUSED_MEMBER, invalid, UnevaluatedReason.INVALID_DECLARATION, None),
    )


def test_a_member_whose_access_was_lost_with_its_statement_is_not_evaluated(
    ws: Workspace,
) -> None:
    access = ws.span("main.c", "beta")
    broken = Unit(diagnostics=(error(),), lost_mentions=(lost(access, member_access=True),))

    result = run_analysis(ws, Unit((beta(ws),)), broken)

    assert result.findings == ()
    assert result.unevaluated == (
        Unevaluated(RuleId.UNUSED_MEMBER, beta(ws), UnevaluatedReason.LOST_USE, access),
    )


def test_a_variable_named_in_lost_code_is_not_evaluated(ws: Workspace) -> None:
    write = ref(counter(ws), AccessKind.WRITE, ws.span("main.c", "counter", 2))
    mention = ws.span("main.c", "counter", 2)
    broken = Unit(diagnostics=(error(),), lost_mentions=(lost(mention),))

    result = run_analysis(ws, Unit((counter(ws),), (write,)), broken)

    assert [(item.rule, item.reason) for item in result.unevaluated] == [
        (RuleId.WRITE_ONLY_GLOBAL, UnevaluatedReason.LOST_USE)
    ]


@pytest.mark.parametrize("member_access", [False, True])
def test_a_lost_name_sets_aside_only_symbols_of_its_kind(
    ws: Workspace, member_access: bool
) -> None:
    """A lost "x.beta" may read a member beta, and a lost "beta" a variable, not the other."""
    mention = lost(ws.span("main.c", "beta"), member_access=member_access)
    variable = decl(ws.span("regs.h", "beta"), "beta", SymbolKind.GLOBAL)
    broken = Unit(diagnostics=(error(),), lost_mentions=(mention,), main_file="other.c")

    result = run_analysis(ws, Unit((beta(ws),)), Unit((variable,), main_file="lib.c"), broken)

    assert [item.symbol.kind for item in result.unevaluated] == [
        SymbolKind.MEMBER if member_access else SymbolKind.GLOBAL
    ]
    assert [item.symbol.kind for item in result.findings] == [
        SymbolKind.GLOBAL if member_access else SymbolKind.MEMBER
    ]


def test_a_used_symbol_is_not_set_aside_for_its_invalid_declaration(ws: Workspace) -> None:
    invalid = member(ws.span("regs.h", "beta"), "T", attributes=(SymbolAttribute.INVALID,))
    read = ref(invalid, AccessKind.READ, ws.span("main.c", "beta"))

    result = run_analysis(ws, Unit((invalid,), (read,), diagnostics=(error(),)))

    assert (result.findings, result.unevaluated) == ((), ())


def test_a_kept_symbol_is_not_set_aside(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {**FILES, "regs.h": "struct T { int beta; }; // zeroref:keep\n"})
    invalid = member(ws.span("regs.h", "beta"), "T", attributes=(SymbolAttribute.INVALID,))

    result = run_analysis(ws, Unit((invalid,), diagnostics=(error(),)))

    assert result.unevaluated == ()


def test_a_symbol_of_a_rule_turned_off_is_not_set_aside(tmp_path: Path) -> None:
    ws = workspace(tmp_path, FILES, {"rules": {"unused-member": False}})
    invalid = member(ws.span("regs.h", "beta"), "T", attributes=(SymbolAttribute.INVALID,))

    result = run_analysis(ws, Unit((invalid,), diagnostics=(error(),)))

    assert result.unevaluated == ()


def test_an_analysis_without_problems_is_not_degraded(ws: Workspace) -> None:
    result = run_analysis(ws, Unit((beta(ws),)))

    assert (result.degraded, result.problems) == (False, ())


def test_findings_are_ordered_by_place_and_rule_whatever_the_order_of_the_facts(
    tmp_path: Path,
) -> None:
    ws = workspace(tmp_path, {**FILES, "a.h": "struct A { int first; int second; };\n"})
    symbols = (
        counter(ws),
        member(ws.span("a.h", "second"), "A"),
        beta(ws),
        member(ws.span("a.h", "first"), "A"),
    )

    forward = run_analysis(ws, Unit(symbols))
    backward = run_analysis(ws, Unit(tuple(reversed(symbols))))

    assert forward == backward
    assert [item.symbol.qualified_name for item in forward.findings] == [
        "A::first",
        "A::second",
        "counter",
        "T::beta",
    ]


def test_a_finding_names_the_definition_of_its_symbol(ws: Workspace) -> None:
    declaration = decl(ws.span("regs.h", "counter"), "counter", SymbolKind.GLOBAL, definition=False)

    finding = only(run_analysis(ws, Unit((declaration,)), Unit((counter(ws),), main_file="b.c")))

    assert finding.symbol == counter(ws)


def test_records_are_identified_by_record_id(ws: Workspace) -> None:
    other = decl(
        ws.span("regs.h", "alpha"),
        "Other::alpha",
        SymbolKind.MEMBER,
        record_id=record_id("Other"),
    )
    signals = (signal("T", LayoutReason.SIZEOF_TYPE, ws.span("main.c", "regs =")),)

    finding = only(run_analysis(ws, Unit((other,), layout_signals=signals)))

    assert finding.risks == ()


@pytest.mark.parametrize("name", ["driverlib/driver.c", "Debug/syscfg/board.c"])
def test_a_write_in_code_that_is_never_edited_is_a_use(tmp_path: Path, name: str) -> None:
    ws = workspace(tmp_path, {**FILES, name: "void setup(void) { regs.beta = 1; }\n"})
    write = ref(beta(ws), AccessKind.WRITE, ws.span(name, "beta"))

    assert run_analysis(ws, Unit((beta(ws),), (write,))).findings == ()


def test_a_symbol_declared_by_a_macro_is_uncertain(ws: Workspace) -> None:
    generated = counter(ws, attributes=(SymbolAttribute.MACRO_GENERATED,))

    finding = only(run_analysis(ws, Unit((generated,))))

    assert (finding.confidence, finding.uncertainty, finding.manual_reasons) == (
        Confidence.UNCERTAIN,
        (Uncertainty.MACRO_GENERATED,),
        ("macro-generated",),
    )


def test_an_instance_of_a_record_with_volatile_members_is_volatile(ws: Workspace) -> None:
    alpha = member(ws.span("regs.h", "alpha"), "T", attributes={SymbolAttribute.VOLATILE})
    alpha_read = ref(alpha, AccessKind.READ, ws.span("main.c", "alpha +"))
    regs = decl(ws.span("main.c", "regs"), "regs", SymbolKind.GLOBAL, type_record_id=record_id("T"))
    write = ref(regs, AccessKind.WRITE, ws.span("main.c", "regs.alpha"))
    beta_read = ref(beta(ws), AccessKind.READ, beta_init(ws))

    finding = only(run_analysis(ws, Unit((alpha, beta(ws), regs), (alpha_read, write, beta_read))))

    assert (finding.symbol.name, finding.risks) == ("regs", (RiskTag(RiskKind.VOLATILE),))
