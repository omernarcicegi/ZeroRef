"""A union member whose storage is read through another alternative is not reported.

Writing ``flags.bit.a`` and reading ``flags.all`` reads the bit just written,
and reading ``flags.all`` reads ``flags.bit.b`` too, though no code names it.
Members in the same alternative of the union do not share storage.
"""

from pathlib import Path

import pytest

from tests.integration.test_pipeline import workspace
from zeroref.model import Confidence, Fixability, RuleId
from zeroref.pipeline import run_analysis

HEADER = """\
#include <stdint.h>
typedef union { float asFloat; uint32_t asBits; } FloatBits;
typedef union {
    uint16_t all;
    struct { uint16_t a : 1; uint16_t b : 1; uint16_t rest : 14; } bit;
} Flags;
typedef struct { uint16_t lo; uint16_t hi; } Parts;
typedef union { uint32_t word; Parts parts; } Split;
typedef union { uint16_t raw[2]; Parts parts; } Words;
typedef struct { Parts parts; } Wrapped;
typedef union { uint32_t word; Wrapped wrapped; } Deep;
typedef struct { uint16_t id; Flags flags; } Device;
typedef struct { uint16_t tag; union { uint16_t i; uint16_t f; }; } Tagged;
typedef union { uint32_t all; struct { uint16_t lo; uint16_t hi; }; } Halves;
typedef union { struct { uint16_t x0; uint16_t x1; }; struct { uint32_t y; }; } Views;
typedef struct { union { uint16_t a0; uint16_t a1; }; union { uint16_t b0; uint16_t b1; }; } Pair;
typedef union {
    struct { union { uint16_t n0; uint16_t n1; }; uint16_t n2; };
    uint32_t n3;
} Nested;
"""

FindingOutcome = tuple[RuleId, Confidence, Fixability]


def outcome(tmp_path: Path, body: str) -> dict[str, FindingOutcome]:
    """Rule, confidence and fixability of each finding, by qualified name."""
    files = {"types.h": HEADER, "main.c": f'#include "types.h"\n{body}'}
    run = run_analysis(workspace(tmp_path, files), workers=1)
    return {
        finding.symbol.qualified_name: (finding.rule, finding.confidence, finding.fixability)
        for finding in run.result.findings
    }


READ_THROUGH_ANOTHER_MEMBER = {
    "another member of the union is read": (
        "FloatBits::asFloat",
        "FloatBits g;\nint main(void) { g.asFloat = 1.5f; return (int)g.asBits; }\n",
    ),
    "a bit written and the whole register read": (
        "Flags::bit::a",
        "Flags f;\nint main(void) { f.bit.a = 1; return f.all; }\n",
    ),
    "the register read through a pointer": (
        "Flags::bit::a",
        "Flags f;\nstatic uint16_t peek(const Flags *p) { return p->all; }\n"
        "int main(void) { f.bit.a = 1; return peek(&f); }\n",
    ),
    "a union held in a struct": (
        "Flags::bit::a",
        "Device d;\nint main(void) { d.flags.bit.a = 1; return d.flags.all; }\n",
    ),
    "a named struct in the union": (
        "Parts::hi",
        "Split s;\nint main(void) { s.parts.hi = 1; return (int)s.word; }\n",
    ),
    "an array in the union": (
        "Parts::hi",
        "Words w;\nint main(void) { w.parts.hi = 1; return w.raw[1]; }\n",
    ),
    "a struct nested two levels in the union": (
        "Parts::hi",
        "Deep d;\nint main(void) { d.wrapped.parts.hi = 1; return (int)d.word; }\n",
    ),
    "another member read only in a build that is not configured": (
        "Flags::bit::a",
        "Flags f;\nint main(void)\n{\n    f.bit.a = 1;\n#ifdef USE_RAW\n    return f.all;\n"
        "#endif\n    return 0;\n}\n",
    ),
    "a read nested in the other member": (
        "Split::word",
        "Split s;\nint main(void) { s.word = 1; return s.parts.lo; }\n",
    ),
    "an anonymous union in a struct": (
        "Tagged::f",
        "Tagged t;\nint main(void) { t.f = 1; return t.i; }\n",
    ),
    "another member named by inline assembly text": (
        "Flags::bit::a",
        'Flags f;\nint main(void) { f.bit.a = 1; __asm(" MOV AL,@all"); return 0; }\n',
    ),
    "an anonymous struct in the union": (
        "Halves::lo",
        "Halves h;\nint main(void) { h.lo = 1; return (int)h.all; }\n",
    ),
    "a union of anonymous structs only": (
        "Views::x0",
        "Views v;\nint main(void) { v.x0 = 1; return (int)v.y; }\n",
    ),
    "the outer union around nested anonymous records": (
        "Nested::n0",
        "Nested n;\nint main(void) { n.n0 = 1; return (int)n.n3; }\n",
    ),
    "the inner union of nested anonymous records": (
        "Nested::n0",
        "Nested n;\nint main(void) { n.n0 = 1; return n.n1; }\n",
    ),
}


@pytest.mark.parametrize(
    ("member", "body"),
    READ_THROUGH_ANOTHER_MEMBER.values(),
    ids=READ_THROUGH_ANOTHER_MEMBER.keys(),
)
def test_member_read_through_another_member_is_not_reported(
    tmp_path: Path, member: str, body: str
) -> None:
    assert member not in outcome(tmp_path, body)


NOT_READ_THROUGH_ANOTHER_MEMBER = {
    "another member of the same struct is read": (
        "Flags::bit::a",
        "Flags f;\nint main(void) { f.bit.a = 1; return f.bit.b; }\n",
    ),
    "every member of the union only written": (
        "Flags::bit::a",
        "Flags f;\nint main(void) { f.bit.a = 1; f.all = 0; return 0; }\n",
    ),
    "a variable named like another member in a build not configured": (
        "Flags::bit::a",
        "Flags f;\nint main(void)\n{\n    f.bit.a = 1;\n#ifdef USE_RAW\n    int all = 0;\n"
        "    return all;\n#endif\n    return 0;\n}\n",
    ),
    "a member beside the union in a struct": (
        "Device::id",
        "Device d;\nint main(void) { d.id = 1; return d.flags.all; }\n",
    ),
    "a member beside an anonymous union": (
        "Tagged::tag",
        "Tagged t;\nint main(void) { t.tag = 1; return t.i; }\n",
    ),
    "another member of the same anonymous struct in the union": (
        "Halves::lo",
        "Halves h;\nint main(void) { h.lo = 1; return h.hi; }\n",
    ),
    "a member of another anonymous union in the struct": (
        "Pair::a0",
        "Pair p;\nint main(void) { p.a0 = 1; return p.b0; }\n",
    ),
    "a member beside the inner union in nested anonymous records": (
        "Nested::n0",
        "Nested n;\nint main(void) { n.n0 = 1; return n.n2; }\n",
    ),
}


@pytest.mark.parametrize(
    ("member", "body"),
    NOT_READ_THROUGH_ANOTHER_MEMBER.values(),
    ids=NOT_READ_THROUGH_ANOTHER_MEMBER.keys(),
)
def test_member_not_read_through_another_member_stays_certain(
    tmp_path: Path, member: str, body: str
) -> None:
    rule, confidence, _ = outcome(tmp_path, body)[member]

    assert (rule, confidence) == (RuleId.WRITE_ONLY_MEMBER, Confidence.CERTAIN)


def test_unused_member_is_not_reported_when_another_alternative_is_read(tmp_path: Path) -> None:
    body = "Flags f;\nint main(void) { f.bit.a = 1; return f.all; }\n"

    assert "Flags::bit::b" not in outcome(tmp_path, body)


def test_unused_member_is_reported_when_only_its_own_alternative_is_read(tmp_path: Path) -> None:
    body = "Flags f;\nint main(void) { f.all = 1; f.bit.a = 1; return f.bit.a; }\n"

    assert outcome(tmp_path, body)["Flags::bit::b"][0] is RuleId.UNUSED_MEMBER
