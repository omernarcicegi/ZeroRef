"""Findings of unused and write-only symbols in a ``SymbolIndex``.

The analysis is conservative: anything that may read a symbol keeps it, and
anything that makes removing it risky marks the finding for manual review. A
symbol whose uses a parse error may hide is set aside rather than reported.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from zeroref.analysis.rules import RULES_BY_KIND, WRITES, AnalysisPolicy
from zeroref.index import SymbolIndex, UnitProblem
from zeroref.model import (
    Confidence,
    FileRole,
    Finding,
    Fixability,
    LayoutReason,
    Reference,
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
)
from zeroref.suppression import is_kept
from zeroref.text_scan import MentionKind

# Vendor, generated and excluded code is read for its uses but never reported.
_REPORTED_ROLES = frozenset({FileRole.PROJECT, FileRole.PUBLIC_API})
# Assembly and linker command files name symbols that C code never sees used.
_TEXT_USES = frozenset({MentionKind.ASM, MentionKind.LINKER_CMD})
_PRAGMAS = frozenset({MentionKind.PRAGMA})
_INACTIVE = frozenset({MentionKind.INACTIVE})
_RETAIN_PRAGMA = "RETAIN"
# TI pragmas that place a variable in a named section or at an address.
_PLACEMENT_PRAGMAS = frozenset({"DATA_SECTION", "LOCATION"})
_SECTION_RISK = RiskTag(RiskKind.LAYOUT_SENSITIVE, LayoutReason.SECTION)


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    findings: tuple[Finding, ...]  # by file, line, column and rule
    problems: tuple[UnitProblem, ...]
    # Would-be findings that a parse error may make wrong, in the order of findings.
    unevaluated: tuple[Unevaluated, ...] = ()

    @property
    def degraded(self) -> bool:
        """True if some unit was not fully seen, so every finding is uncertain."""
        return bool(self.problems)


def analyze(index: SymbolIndex, policy: AnalysisPolicy) -> AnalysisResult:
    findings: list[Finding] = []
    unevaluated: list[Unevaluated] = []
    for symbol in index.symbols():
        outcome = _outcome(index, policy, symbol)
        if isinstance(outcome, Finding):
            findings.append(outcome)
        elif outcome is not None:
            unevaluated.append(outcome)
    findings.sort(key=lambda item: _order(item.symbol, item.rule))
    unevaluated.sort(key=lambda item: _order(item.symbol, item.rule))
    return AnalysisResult(tuple(findings), index.problems, tuple(unevaluated))


def _outcome(
    index: SymbolIndex, policy: AnalysisPolicy, symbol: SymbolDecl
) -> Finding | Unevaluated | None:
    rules = RULES_BY_KIND.get(symbol.kind)
    if rules is None or not policy.report_scope.contains(symbol.span.start.path):
        return None
    declarations = index.declarations(symbol.symbol_id)
    if not _reportable(index, symbol, declarations):
        return None
    references = index.references(symbol.symbol_id)
    if any(_is_use(index, item) for item in references) or _named_in_text(index, symbol.name):
        return None
    if _read_unnamed(index, symbol):
        return None
    writes = _unique(item.span for item in references if item.access in WRITES)
    rule = rules.write_only if writes else rules.unused
    if rule not in policy.enabled_rules or _kept(index, policy, declarations, rule):
        return None
    return _unevaluated(index, symbol, declarations, rule) or _finding(
        index, symbol, declarations, rule, writes
    )


def _kept(
    index: SymbolIndex, policy: AnalysisPolicy, declarations: Iterable[SymbolDecl], rule: RuleId
) -> bool:
    return any(
        is_kept(item, rule, index.keep_markers(item.span.start.path), policy.keep_names)
        for item in declarations
    )


def _finding(
    index: SymbolIndex,
    symbol: SymbolDecl,
    declarations: tuple[SymbolDecl, ...],
    rule: RuleId,
    writes: tuple[SourceSpan, ...],
) -> Finding:
    uncertainty = _uncertainty(index, symbol, declarations)
    risks = _risks(index, symbol, declarations)
    manual_reasons = tuple(str(item) for item in (*risks, *uncertainty))
    return Finding(
        rule=rule,
        symbol=symbol,
        confidence=Confidence.UNCERTAIN if uncertainty else Confidence.CERTAIN,
        uncertainty=uncertainty,
        risks=risks,
        fixability=Fixability.MANUAL if manual_reasons else Fixability.AUTO,
        manual_reasons=manual_reasons,
        related=writes,
    )


def _unevaluated(
    index: SymbolIndex, symbol: SymbolDecl, declarations: tuple[SymbolDecl, ...], rule: RuleId
) -> Unevaluated | None:
    """Why a parse error may hide the uses of a would-be finding, if it may."""
    # Clang drops every use of a symbol whose declaration it found an error in.
    if any(SymbolAttribute.INVALID in item.attributes for item in declarations):
        return Unevaluated(rule, symbol, UnevaluatedReason.INVALID_DECLARATION, None)
    # Which record a lost member access went through is unknown, so a lost
    # "x.b" sets aside every member named b.
    lost = index.lost_uses(symbol.name, member=symbol.kind is SymbolKind.MEMBER)
    if lost:
        return Unevaluated(rule, symbol, UnevaluatedReason.LOST_USE, lost[0])
    return None


def _reportable(index: SymbolIndex, symbol: SymbolDecl, declarations: Iterable[SymbolDecl]) -> bool:
    if any(index.role_of(item.span.start.path) not in _REPORTED_ROLES for item in declarations):
        return False
    # A variable that is only declared here is defined in assembly or a
    # library, where it may well be read.
    return symbol.kind is SymbolKind.MEMBER or symbol.is_definition


def _is_use(index: SymbolIndex, reference: Reference) -> bool:
    # A write that cannot be removed with the symbol keeps it: one inside a
    # macro expansion, or one in vendor, generated or excluded code.
    if reference.in_macro_expansion or reference.access not in WRITES:
        return True
    return index.role_of(reference.span.start.path) not in _REPORTED_ROLES


def _read_unnamed(index: SymbolIndex, symbol: SymbolDecl) -> bool:
    """True if code reads the member without naming it.

    It does in a read of its whole record, or through a member of another
    union alternative that shares its storage.
    """
    if symbol.record_id is not None and index.is_read_whole(symbol.record_id):
        return True
    return any(_may_be_read(index, other) for other in index.storage_shared_with(symbol.symbol_id))


def _may_be_read(index: SymbolIndex, member_id: str) -> bool:
    if any(item.access not in WRITES for item in index.references(member_id)):
        return True
    # Assembly may read it, and so may code that the preprocessor skipped, as in
    # a build not configured.
    name = index.declarations(member_id)[0].name
    if _named_in_text(index, name):
        return True
    return any(item.member_access for item in index.mentions(name, _INACTIVE))


def _named_in_text(index: SymbolIndex, name: str) -> bool:
    if index.mentions(name, _TEXT_USES):
        return True
    return any(item.pragma == _RETAIN_PRAGMA for item in index.mentions(name, _PRAGMAS))


def _uncertainty(
    index: SymbolIndex, symbol: SymbolDecl, declarations: tuple[SymbolDecl, ...]
) -> tuple[Uncertainty, ...]:
    found: list[Uncertainty] = []
    inactive = index.mentions(symbol.name, _INACTIVE)
    if symbol.kind is SymbolKind.MEMBER:
        inactive = tuple(item for item in inactive if item.member_access)
    if inactive:
        found.append(Uncertainty.INACTIVE_MENTION)
    if any(SymbolAttribute.MACRO_GENERATED in item.attributes for item in declarations):
        found.append(Uncertainty.MACRO_GENERATED)
    if index.degraded:
        found.append(Uncertainty.DEGRADED)
    return tuple(found)


def _risks(
    index: SymbolIndex, symbol: SymbolDecl, declarations: tuple[SymbolDecl, ...]
) -> tuple[RiskTag, ...]:
    risks: list[RiskTag] = []
    if symbol.record_id is not None:
        reasons = index.layout_reasons(symbol.record_id)
        ordered = (reason for reason in LayoutReason if reason in reasons)
        risks.extend(RiskTag(RiskKind.LAYOUT_SENSITIVE, reason) for reason in ordered)
    elif _is_placed(index, symbol, declarations):
        risks.append(_SECTION_RISK)
    if _is_volatile(index, symbol, declarations):
        risks.append(RiskTag(RiskKind.VOLATILE))
    inits = index.positional_inits(symbol.symbol_id)
    if any(item.brace_elided for item in inits):
        risks.append(RiskTag(RiskKind.BRACE_ELISION))
    if any(item.from_macro for item in inits):
        risks.append(RiskTag(RiskKind.IN_MACRO))
    if any(index.role_of(item.span.start.path) is FileRole.PUBLIC_API for item in declarations):
        risks.append(RiskTag(RiskKind.PUBLIC_API))
    return tuple(risks)


def _is_volatile(
    index: SymbolIndex, symbol: SymbolDecl, declarations: tuple[SymbolDecl, ...]
) -> bool:
    """True if writing the symbol may be a volatile access, which hardware can observe."""
    if any(SymbolAttribute.VOLATILE in item.attributes for item in declarations):
        return True
    # Writing a member of an instance writes the instance, and the record of
    # the instance may hold volatile members.
    record_id = symbol.type_record_id
    return record_id is not None and LayoutReason.VOLATILE in index.layout_reasons(record_id)


def _is_placed(
    index: SymbolIndex, symbol: SymbolDecl, declarations: tuple[SymbolDecl, ...]
) -> bool:
    """True for a variable that a section attribute or a TI pragma places in memory."""
    if any(SymbolAttribute.SECTION in item.attributes for item in declarations):
        return True
    return any(item.pragma in _PLACEMENT_PRAGMAS for item in index.mentions(symbol.name, _PRAGMAS))


def _unique(spans: Iterable[SourceSpan]) -> tuple[SourceSpan, ...]:
    return tuple(dict.fromkeys(spans))


def _order(symbol: SymbolDecl, rule: RuleId) -> tuple[str, int, int, str]:
    start = symbol.span.start
    return (start.path, start.line, start.column, rule)
