import os
from pathlib import Path

import pytest

from tests.accuracy.labels import (
    Actual,
    ActualUnevaluated,
    Expected,
    ExpectedUnevaluated,
    LabelError,
    RuleCounts,
    compare,
    compare_unevaluated,
    counts_by_rule,
    labels_in,
    parse_labels,
    parse_unevaluated_labels,
    relative_path,
)
from zeroref.model import Confidence, RuleId, UnevaluatedReason


def expected(
    line: int,
    rule: RuleId,
    name: str | None = None,
    confidence: Confidence = Confidence.CERTAIN,
    *,
    has_risks: bool = False,
) -> Expected:
    return Expected("a.c", line, rule, name, confidence, has_risks)


def found(line: int, rule: RuleId, name: str = "x") -> Actual:
    return Actual("a.c", line, rule, name, Confidence.CERTAIN, has_risks=False)


def test_a_label_without_modifiers_expects_a_certain_finding() -> None:
    labels = parse_labels("int x; /* zr-expect: unused-global */\n", "a.c")

    assert labels == [expected(1, RuleId.UNUSED_GLOBAL)]


def test_uncertain_expects_an_uncertain_finding() -> None:
    labels = parse_labels("int x; // zr-expect: unused-global uncertain\n", "a.c")

    assert labels == [expected(1, RuleId.UNUSED_GLOBAL, confidence=Confidence.UNCERTAIN)]


def test_one_line_can_expect_findings_about_several_names() -> None:
    text = "int a, b; /* zr-expect: unused-global(a); write-only-global(b) uncertain risk */\n"

    labels = parse_labels(text, "a.c")

    assert labels == [
        expected(1, RuleId.UNUSED_GLOBAL, "a"),
        expected(1, RuleId.WRITE_ONLY_GLOBAL, "b", Confidence.UNCERTAIN, has_risks=True),
    ]


# Findings are only reported now, so no label tells how one would be removed.
@pytest.mark.parametrize("label", ["unused-globl", "unused-global sure", "unused-global manual"])
def test_a_label_that_tests_nothing_is_an_error(label: str) -> None:
    with pytest.raises(LabelError):
        parse_labels(f"int x; /* zr-expect: {label} */\n", "a.c")


def test_comparison_sorts_findings_into_matched_missed_and_unexpected() -> None:
    labels = [expected(1, RuleId.UNUSED_GLOBAL), expected(2, RuleId.UNUSED_GLOBAL)]
    findings = [found(1, RuleId.UNUSED_GLOBAL), found(3, RuleId.UNUSED_GLOBAL)]

    result = compare(labels, findings)

    assert [pair[0].line for pair in result.matched] == [1]
    assert [item.line for item in result.missed] == [2]
    assert [item.line for item in result.unexpected] == [3]


def test_a_label_naming_the_symbol_wins() -> None:
    labels = [expected(1, RuleId.UNUSED_GLOBAL), expected(1, RuleId.UNUSED_GLOBAL, "b")]
    findings = [found(1, RuleId.UNUSED_GLOBAL, "a"), found(1, RuleId.UNUSED_GLOBAL, "b")]

    result = compare(labels, findings)

    assert result.missed == []
    assert result.unexpected == []


def test_wrong_confidence_is_reported() -> None:
    labels = [expected(1, RuleId.UNUSED_GLOBAL, confidence=Confidence.UNCERTAIN)]

    result = compare(labels, [found(1, RuleId.UNUSED_GLOBAL)])

    assert result.wrongly_marked() == ["a.c:1: unused-global x certain (expected uncertain)"]


def test_a_missing_risk_is_reported() -> None:
    labels = [expected(1, RuleId.UNUSED_GLOBAL, has_risks=True)]

    result = compare(labels, [found(1, RuleId.UNUSED_GLOBAL)])

    assert result.wrongly_marked() == ["a.c:1: unused-global x certain (expected certain risk)"]


def test_expected_finding_shows_its_name_and_marks() -> None:
    assert str(expected(3, RuleId.UNUSED_GLOBAL, "a")) == "a.c:3: unused-global a certain"


def test_labels_in_files_with_an_upper_case_suffix_are_read(tmp_path: Path) -> None:
    (tmp_path / "Board.H").write_text("int x; /* zr-expect: unused-global */\n", encoding="utf-8")

    assert [item.rule for item in labels_in(tmp_path)] == [RuleId.UNUSED_GLOBAL]


def test_a_path_outside_the_root_stays_absolute(tmp_path: Path) -> None:
    root = tmp_path / "fixture"
    root.mkdir()

    spelled = relative_path(str(tmp_path / "toolchain" / "stdint.h"), root)

    assert Path(spelled).is_absolute()
    assert spelled.endswith("toolchain/stdint.h")


def test_counts_give_precision_and_recall_per_rule() -> None:
    comparison = compare(
        [expected(1, RuleId.UNUSED_GLOBAL), expected(2, RuleId.UNUSED_GLOBAL)],
        [found(1, RuleId.UNUSED_GLOBAL), found(3, RuleId.UNUSED_GLOBAL)],
    )

    counts = counts_by_rule([comparison])[RuleId.UNUSED_GLOBAL]

    assert (counts.precision, counts.recall) == (0.5, 0.5)


def test_a_rule_without_findings_or_labels_counts_as_exact() -> None:
    counts = RuleCounts()

    assert (counts.precision, counts.recall) == (1.0, 1.0)


def test_a_label_spells_its_file_as_the_analysis_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Where the file system ignores case, as on Windows, finding paths are case-folded.
    monkeypatch.setattr(os.path, "normcase", str.lower)
    (tmp_path / "Board.H").write_text("int x; /* zr-expect: unused-global */\n", encoding="utf-8")

    [label] = labels_in(tmp_path)

    assert label.file == "board.h"


def test_a_symbol_expected_not_to_be_evaluated_has_the_rule_and_the_reason() -> None:
    text = "Uint16 x; /* zr-unevaluated: unused-member(x) invalid-declaration */\n"

    labels = parse_unevaluated_labels(text, "a.c")

    assert labels == [
        ExpectedUnevaluated(
            "a.c", 1, RuleId.UNUSED_MEMBER, "x", UnevaluatedReason.INVALID_DECLARATION
        )
    ]


@pytest.mark.parametrize("label", ["unused-member", "unused-member lost", "unused-membr lost-use"])
def test_an_unevaluated_label_needs_a_known_rule_and_reason(label: str) -> None:
    with pytest.raises(LabelError):
        parse_unevaluated_labels(f"int x; /* zr-unevaluated: {label} */\n", "a.c")


def test_symbols_not_evaluated_are_compared_by_place_rule_and_reason() -> None:
    lost, invalid = UnevaluatedReason.LOST_USE, UnevaluatedReason.INVALID_DECLARATION
    labels = [
        ExpectedUnevaluated("a.c", 1, RuleId.UNUSED_MEMBER, None, invalid),
        ExpectedUnevaluated("a.c", 2, RuleId.WRITE_ONLY_GLOBAL, None, lost),
    ]
    found = [
        ActualUnevaluated("a.c", 1, RuleId.UNUSED_MEMBER, "x", invalid),
        ActualUnevaluated("a.c", 2, RuleId.WRITE_ONLY_GLOBAL, "g", invalid),
    ]

    missed, unexpected = compare_unevaluated(labels, found)

    assert (missed, unexpected) == ([labels[1]], [found[1]])
