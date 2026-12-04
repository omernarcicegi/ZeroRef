"""Expected findings written into the fixture sources, and their comparison with real ones.

A ``zr-expect:`` comment on the line of a declared name lists the findings
expected for that line, separated by ``;``. Each is a rule, optionally the
name it is about in parentheses, then ``uncertain`` and/or ``manual`` when
the finding is expected to be so:

    float resistance;  /* zr-expect: write-only-member */
    int a, b;          /* zr-expect: unused-global(a); write-only-global(b) manual */

A declaration without one is expected to have no finding, so a false
positive fails the comparison as surely as a missed finding.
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


class LabelError(ValueError):
    """A label that names no rule or an unknown modifier, which would silently test nothing."""


@dataclass(frozen=True, slots=True)
class Expected:
    file: str  # relative POSIX path in the fixture
    line: int
    rule: RuleId
    name: str | None
    confidence: Confidence
    fixability: Fixability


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
        if path.suffix in _SOURCE_SUFFIXES
        for item in parse_labels(
            path.read_text(encoding="utf-8"), path.relative_to(root).as_posix()
        )
    ]


def actual(finding: Finding, root: Path) -> Actual:
    start = finding.symbol.span.start
    return Actual(
        file=Path(start.path).relative_to(_normalized(root)).as_posix(),
        line=start.line,
        rule=finding.rule,
        name=finding.symbol.name,
        confidence=finding.confidence,
        fixability=finding.fixability,
    )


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


def _normalized(root: Path) -> Path:
    return Path(os.path.normcase(os.path.realpath(root)))
