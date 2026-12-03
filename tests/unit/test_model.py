import dataclasses
import pickle

import pytest

from zeroref.model import (
    AccessKind,
    Confidence,
    DiagnosticSeverity,
    Finding,
    Fixability,
    LayoutReason,
    LayoutSignal,
    ParseDiagnostic,
    PositionalInit,
    Reference,
    RiskKind,
    RiskTag,
    RuleId,
    SourcePos,
    SourceSpan,
    SymbolAttribute,
    SymbolDecl,
    SymbolKind,
    TranslationUnitFacts,
    Uncertainty,
)

POSITION = SourcePos(path="/work/src/main.c", offset=42, line=3, column=9)
SPAN = SourceSpan(start=POSITION, end_offset=47)
MEMBER = SymbolDecl(
    symbol_id="c:@SA@myType_t@FI@b",
    name="b",
    qualified_name="myType_t::b",
    kind=SymbolKind.MEMBER,
    span=SPAN,
    extent=SourceSpan(
        start=SourcePos(path="/work/src/main.c", offset=36, line=3, column=3), end_offset=60
    ),
    is_definition=True,
    record_id="c:@SA@myType_t",
    attributes=frozenset({SymbolAttribute.VOLATILE, SymbolAttribute.BITFIELD}),
)
REFERENCE = Reference(
    symbol_id=MEMBER.symbol_id,
    access=AccessKind.WRITE,
    span=SPAN,
    in_macro_expansion=True,
    enclosing_function_id="c:@F@main",
)
LAYOUT_SIGNAL = LayoutSignal(record_id="c:@SA@myType_t", reason=LayoutReason.OFFSETOF, span=SPAN)
POSITIONAL_INIT = PositionalInit(
    member_id=MEMBER.symbol_id, element_span=SPAN, brace_elided=True, from_macro=False
)
DIAGNOSTIC = ParseDiagnostic(
    severity=DiagnosticSeverity.FATAL,
    message="'board.h' file not found",
    pos=POSITION,
    category="Lexical or Preprocessor Issue",
)
FACTS = TranslationUnitFacts(
    project="cpu1",
    configuration="CPU1_RAM",
    main_file="/work/src/main.c",
    symbols=(MEMBER,),
    references=(REFERENCE,),
    layout_signals=(LAYOUT_SIGNAL,),
    positional_inits=(POSITIONAL_INIT,),
    inactive_ranges=(SPAN,),
    diagnostics=(DIAGNOSTIC, dataclasses.replace(DIAGNOSTIC, pos=None)),
)
FINDING = Finding(
    rule=RuleId.WRITE_ONLY_MEMBER,
    symbol=MEMBER,
    confidence=Confidence.UNCERTAIN,
    uncertainty=(Uncertainty.INACTIVE_MENTION,),
    risks=(RiskTag(RiskKind.LAYOUT_SENSITIVE, LayoutReason.VOLATILE), RiskTag(RiskKind.IN_MACRO)),
    fixability=Fixability.MANUAL,
    manual_reasons=("layout-sensitive",),
    related=(SPAN,),
)
VALUES = [
    POSITION,
    SPAN,
    MEMBER,
    REFERENCE,
    LAYOUT_SIGNAL,
    POSITIONAL_INIT,
    DIAGNOSTIC,
    FACTS,
    FINDING,
]


@pytest.mark.parametrize("value", VALUES, ids=lambda value: type(value).__name__)
def test_values_survive_a_trip_between_processes(value: object) -> None:
    assert pickle.loads(pickle.dumps(value)) == value


@pytest.mark.parametrize("value", VALUES, ids=lambda value: type(value).__name__)
def test_values_are_immutable(value: object) -> None:
    assert dataclasses.is_dataclass(value)
    assert not isinstance(value, type)
    field = dataclasses.fields(value)[0].name

    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(value, field, None)


@pytest.mark.parametrize("value", VALUES, ids=lambda value: type(value).__name__)
def test_values_have_no_instance_dictionary(value: object) -> None:
    assert not hasattr(value, "__dict__")


def test_risk_tag_names_its_layout_reason() -> None:
    assert str(RiskTag(RiskKind.LAYOUT_SENSITIVE, LayoutReason.POINTER_CAST)) == (
        "layout-sensitive(pointer-cast)"
    )
    assert str(RiskTag(RiskKind.BRACE_ELISION)) == "brace-elision"


def test_risk_tag_text_is_plain_text() -> None:
    assert repr(str(RiskTag(RiskKind.VOLATILE))) == "'volatile'"
