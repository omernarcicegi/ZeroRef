"""Expected findings written into the fixture sources, and their comparison with real ones.

A ``zr-expect:`` comment on the line of a declared name lists the findings
expected for that line, separated by ``;``. Each is a rule, optionally the
name it is about in parentheses, then ``uncertain`` and/or ``manual`` when
the finding is expected to be so:

    float resistance;  /* zr-expect: write-only-member */
    int a, b;          /* zr-expect: unused-global(a); write-only-global(b) manual */

A declaration without one is expected to have no finding, so a false
positive fails the comparison as surely as a missed finding. Only the rules
that ZeroRef implements can be labeled: a rule added later needs labels for
what it rightly finds in the fixtures, or those findings count as false
positives.
"""

import os
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from zeroref.model import Confidence, Finding, Fixability, RuleId

_LABEL = re.compile(r"zr-expect:([^*\n]*)")
_ITEM = re.compile(r"\s*([a-z-]+)(?:\((\w+)\))?((?:\s+[a-z]+)*)\s*")
_UNCERTAIN = "uncertain"
_MANUAL = "manual"
_MODIFIERS = frozenset({_UNCERTAIN, _MANUAL})
_RULES = {rule.value: rule for rule in RuleId}
_SOURCE_SUFFIXES = frozenset({".c", ".h", ".cla"})
_ANY_NAME = "(any name)"


class LabelError(ValueError):
    """A label that names no rule or an unknown modifier, which would silently test nothing."""


@dataclass(frozen=True, slots=True)
class Expected:
    file: str  # relative POSIX path in the fixture, spelled as the analysis spells paths
    line: int
    rule: RuleId
    name: str | None
    confidence: Confidence
    fixability: Fixability

    def __str__(self) -> str:
        name = self.name or _ANY_NAME
        return f"{self.file}:{self.line}: {self.rule} {name} {self.confidence} {self.fixability}"


@dataclass(frozen=True, slots=True)
class Actual:
    file: str
    line: int
    rule: RuleId
    name: str
    confidence: Confidence
    fixability: Fixability

    def __str__(self) -> str:
        return (
            f"{self.file}:{self.line}: {self.rule} {self.name} {self.confidence} {self.fixability}"
        )


@dataclass(slots=True)
class Comparison:
    matched: list[tuple[Expected, Actual]] = field(default_factory=list)
    missed: list[Expected] = field(default_factory=list)  # false negatives
    unexpected: list[Actual] = field(default_factory=list)  # false positives

    def wrongly_marked(self) -> list[str]:
        """Findings of the right rule whose confidence or fixability differ from the label."""
        return [
            f"{actual} (expected {expected.confidence} {expected.fixability})"
            for expected, actual in self.matched
            if (expected.confidence, expected.fixability) != (actual.confidence, actual.fixability)
        ]


@dataclass(slots=True)
class RuleCounts:
    true_positives: int = 0
    false_positives: int = 0
    false_negatives: int = 0

    @property
    def precision(self) -> float:
        reported = self.true_positives + self.false_positives
        return self.true_positives / reported if reported else 1.0

    @property
    def recall(self) -> float:
        expected = self.true_positives + self.false_negatives
        return self.true_positives / expected if expected else 1.0


# The comparison of each fixture project, filled by the tests and summarized after them.
RESULTS: dict[str, Comparison] = {}


def parse_labels(text: str, file: str) -> list[Expected]:
    expected: list[Expected] = []
    for number, line in enumerate(text.splitlines(), start=1):
        for label in _LABEL.finditer(line):
            expected.extend(_items(label.group(1), file, number))
    return expected


def labels_in(root: Path) -> list[Expected]:
    return [
        item
        for path in sorted(root.rglob("*"))
        if path.suffix.lower() in _SOURCE_SUFFIXES
        for item in parse_labels(path.read_text(encoding="utf-8"), relative_path(str(path), root))
    ]


def actual(finding: Finding, root: Path) -> Actual:
    start = finding.symbol.span.start
    return Actual(
        file=relative_path(start.path, root),
        line=start.line,
        rule=finding.rule,
        name=finding.symbol.name,
        confidence=finding.confidence,
        fixability=finding.fixability,
    )


def relative_path(path: str, root: Path) -> str:
    """``path`` relative to ``root`` as the analysis spells it, or absolute if outside."""
    # The analysis case-folds paths where the file system ignores case.
    spelled = Path(os.path.normcase(os.path.realpath(path)))
    base = Path(os.path.normcase(os.path.realpath(root)))
    if not spelled.is_relative_to(base):
        return spelled.as_posix()
    return spelled.relative_to(base).as_posix()


def compare(expected: Iterable[Expected], found: Iterable[Actual]) -> Comparison:
    result = Comparison()
    pending = list(expected)
    for item in sorted(found, key=lambda value: (value.file, value.line, value.rule, value.name)):
        match = _best_match(pending, item)
        if match is None:
            result.unexpected.append(item)
            continue
        pending.remove(match)
        result.matched.append((match, item))
    result.missed = pending
    return result


def counts_by_rule(comparisons: Iterable[Comparison]) -> dict[RuleId, RuleCounts]:
    counts: dict[RuleId, RuleCounts] = {}
    for comparison in comparisons:
        for expected, _ in comparison.matched:
            counts.setdefault(expected.rule, RuleCounts()).true_positives += 1
        for unexpected in comparison.unexpected:
            counts.setdefault(unexpected.rule, RuleCounts()).false_positives += 1
        for missed in comparison.missed:
            counts.setdefault(missed.rule, RuleCounts()).false_negatives += 1
    return counts


def _items(text: str, file: str, line: int) -> Iterator[Expected]:
    for part in text.split(";"):
        if not part.strip():
            continue
        found = _ITEM.fullmatch(part)
        if found is None or found.group(1) not in _RULES:
            raise LabelError(f"{file}:{line}: cannot read the label '{part.strip()}'")
        modifiers = set(found.group(3).split())
        if not modifiers <= _MODIFIERS:
            raise LabelError(f"{file}:{line}: unknown modifiers {sorted(modifiers - _MODIFIERS)}")
        uncertain = _UNCERTAIN in modifiers
        yield Expected(
            file=file,
            line=line,
            rule=_RULES[found.group(1)],
            name=found.group(2),
            confidence=Confidence.UNCERTAIN if uncertain else Confidence.CERTAIN,
            # An uncertain finding always needs a manual check.
            fixability=Fixability.MANUAL if uncertain or _MANUAL in modifiers else Fixability.AUTO,
        )


def _best_match(pending: list[Expected], item: Actual) -> Expected | None:
    candidates = [
        expected
        for expected in pending
        if (expected.file, expected.line, expected.rule) == (item.file, item.line, item.rule)
        and expected.name in {None, item.name}
    ]
    # A label naming the symbol wins over one that names none.
    candidates.sort(key=lambda expected: expected.name is None)
    return candidates[0] if candidates else None
