import pytest

from tests.accuracy.labels import Actual, Expected, LabelError, compare, parse_labels
from zeroref.model import Confidence, Fixability, RuleId

CERTAIN_AUTO = (Confidence.CERTAIN, Fixability.AUTO)


def expected(
    line: int,
    rule: RuleId,
    name: str | None = None,
    marks: tuple[Confidence, Fixability] = CERTAIN_AUTO,
) -> Expected:
    return Expected("a.c", line, rule, name, *marks)


def found(line: int, rule: RuleId, name: str = "x") -> Actual:
    return Actual("a.c", line, rule, name, Confidence.CERTAIN, Fixability.AUTO)


def test_a_label_without_modifiers_expects_a_certain_automatic_finding() -> None:
    labels = parse_labels("int x; /* zr-expect: unused-global */\n", "a.c")

    assert labels == [expected(1, RuleId.UNUSED_GLOBAL)]


def test_uncertain_implies_manual() -> None:
    labels = parse_labels("int x; // zr-expect: unused-global uncertain\n", "a.c")

    assert (labels[0].confidence, labels[0].fixability) == (
        Confidence.UNCERTAIN,
        Fixability.MANUAL,
    )


def test_one_line_can_expect_findings_about_several_names() -> None:
    text = "int a, b; /* zr-expect: unused-global(a); write-only-global(b) manual */\n"

    labels = parse_labels(text, "a.c")

    assert labels == [
        expected(1, RuleId.UNUSED_GLOBAL, "a"),
        expected(1, RuleId.WRITE_ONLY_GLOBAL, "b", (Confidence.CERTAIN, Fixability.MANUAL)),
    ]


@pytest.mark.parametrize("label", ["unused-globl", "unused-global sure"])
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


def test_wrong_confidence_or_fixability_is_reported() -> None:
    labels = [expected(1, RuleId.UNUSED_GLOBAL, marks=(Confidence.CERTAIN, Fixability.MANUAL))]

    result = compare(labels, [found(1, RuleId.UNUSED_GLOBAL)])

    assert result.wrongly_marked() == [
        "a.c:1: unused-global x certain auto (expected certain manual)"
    ]
