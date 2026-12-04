"""Members of a record that leaves the analyzed code whole are reported as uncertain.

A record whose address or value goes where ZeroRef cannot see may have its
members read there, so their findings need a manual check.
"""

from pathlib import Path

import pytest

from tests.integration.test_pipeline import workspace
from zeroref.model import Confidence, Fixability, RuleId, Uncertainty
from zeroref.pipeline import run_analysis

HEADER = """\
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef struct { int x; int y; } P;
typedef struct { P inner; int z; } Outer;
typedef struct { P *current; } Context;
typedef struct { struct { P *slot; }; int count; } Holder;
typedef struct Node { struct Node *next; P *item; } Node;
extern void hal_init(Context *context);
extern void hal_send(const P *p);
extern void hal_send_outer(const Outer *o);
extern void hal_send_value(P p);
extern int hal_read(void);
"""


def outcome(tmp_path: Path, body: str) -> dict[str, tuple[RuleId, Confidence, Fixability]]:
    """Rule, confidence and fixability of each finding about a member of ``P``."""
    files = {"types.h": HEADER, "main.c": f'#include "types.h"\n{body}'}
    run = run_analysis(workspace(tmp_path, files), workers=1)
    return {
        finding.symbol.qualified_name: (finding.rule, finding.confidence, finding.fixability)
        for finding in run.result.findings
        if finding.symbol.qualified_name.startswith("P::")
    }


def uncertainties(tmp_path: Path, body: str) -> set[Uncertainty]:
    files = {"types.h": HEADER, "main.c": f'#include "types.h"\n{body}'}
    run = run_analysis(workspace(tmp_path, files), workers=1)
    return {
        reason
        for finding in run.result.findings
        if finding.symbol.qualified_name == "P::x"
        for reason in finding.uncertainty
    }


HIDDEN = (Confidence.UNCERTAIN, Fixability.MANUAL)
SEEN = (Confidence.CERTAIN, Fixability.AUTO)

HIDDEN_READS = {
    "address to a function without a body": (
        "P g;\nint main(void) { g.x = 1; hal_send(&g); return 0; }\n"
    ),
    "value to a function without a body": (
        "P g;\nint main(void) { g.x = 1; hal_send_value(g); return 0; }\n"
    ),
    "pointer handed on by a function with a body": (
        "P g;\nstatic void wrap(P *p) { hal_send(p); }\n"
        "int main(void) { g.x = 1; wrap(&g); return 0; }\n"
    ),
    "call through a function pointer": (
        "P g;\nvoid (*callback)(P *p);\nint main(void) { g.x = 1; callback(&g); return 0; }\n"
    ),
    "extra argument of a variadic function": (
        "P g;\nstatic void trace(int level, ...) { (void)level; }\n"
        "int main(void) { g.x = 1; trace(1, &g); return 0; }\n"
    ),
    "implicit conversion to void pointer": (
        "P g;\nstatic void push(const void *item) { (void)item; }\n"
        "int main(void) { g.x = 1; push(&g); return 0; }\n"
    ),
    "void pointer as a later argument": (
        "P g;\nstatic void put(int slot, const void *item) { (void)slot; (void)item; }\n"
        "int main(void) { g.x = 1; put(1, &g); return 0; }\n"
    ),
    "explicit cast to another pointer": (
        "P g;\nint main(void) { g.x = 1; const uint16_t *raw = (const uint16_t *)&g;"
        " return raw[0]; }\n"
    ),
    "source of a memory copy": (
        "P g; uint16_t out[4];\n"
        "int main(void) { g.x = 1; memcpy(out, &g, sizeof g); return out[0]; }\n"
    ),
    "record held in a record that leaves": (
        "Outer o;\nint main(void) { o.inner.x = 1; hal_send_outer(&o); return o.z; }\n"
    ),
    "array of records": "P list[2];\nint main(void) { list[0].x = 1; hal_send(list); return 0; }\n",
    "operand of inline assembly": (
        'P g;\nint main(void) { g.x = 1; __asm__ volatile("" : : "r"(&g)); return 0; }\n'
    ),
    "function declared without a prototype": (
        "P g;\nextern void sink();\nint main(void) { g.x = 1; sink(&g); return 0; }\n"
    ),
    "record a record that leaves points to": (
        "P g; Context context;\n"
        "int main(void) { g.x = 1; context.current = &g; hal_init(&context); return 0; }\n"
    ),
    "named by inline assembly text": (
        'P g;\nint main(void) { g.x = 1; __asm(" MOVL XAR4,#_g"); return 0; }\n'
    ),
    "variadic definition behind a declaration without a prototype": (
        "P g;\nvoid trace();\nvoid trace(int level, ...) { (void)level; }\n"
        "int main(void) { g.x = 1; trace(1, &g); return 0; }\n"
    ),
    "destination of a project function named like a library one": (
        "P g; uint16_t in[4];\n"
        "void *memcpy(void *d, const void *s, size_t n) { (void)s; (void)n; return d; }\n"
        "int main(void) { memcpy(&g, in, sizeof g); g.x = 1; return 0; }\n"
    ),
    "record an anonymous member of a leaving record points to": (
        "P g; Holder holder;\nextern void hal_hold(Holder *h);\n"
        "int main(void) { g.x = 1; holder.slot = &g; hal_hold(&holder); return holder.count; }\n"
    ),
    "record a list that leaves points to": (
        "P g; Node head;\nextern void hal_walk(Node *n);\n"
        "int main(void) { g.x = 1; head.next = &head; head.item = &g; hal_walk(&head);"
        " return 0; }\n"
    ),
    "void pointer to a function pointer": (
        "P g;\nvoid (*sink)(const void *item);\nint main(void) { g.x = 1; sink(&g); return 0; }\n"
    ),
    "pointer returned by a call": (
        "P g;\nstatic P *current(void) { return &g; }\n"
        "int main(void) { g.x = 1; hal_send(current()); return 0; }\n"
    ),
}


@pytest.mark.parametrize("body", HIDDEN_READS.values(), ids=HIDDEN_READS.keys())
def test_member_of_a_record_read_out_of_sight_is_uncertain(tmp_path: Path, body: str) -> None:
    assert outcome(tmp_path, body)["P::x"] == (RuleId.WRITE_ONLY_MEMBER, *HIDDEN)


SEEN_USES = {
    "address to a function with a body": (
        "P g;\nstatic void fill(P *p) { p->x = 1; }\nint main(void) { fill(&g); return 0; }\n"
    ),
    "value to a function with a body": (
        "P g;\nstatic void take(P p) { (void)p; }\nint main(void) { g.x = 1; take(g); return 0; }\n"
    ),
    "function with a body declared without a prototype": (
        "P g;\nvoid fill();\nvoid fill(P *p) { p->y = 0; }\n"
        "int main(void) { g.x = 1; fill(&g); return g.y; }\n"
    ),
    "copy into another object": ("P a, b;\nint main(void) { a.x = 1; b = a; return b.y; }\n"),
    "destination of a memory set": (
        "P g;\nint main(void) { memset(&g, 0, sizeof g); g.x = 1; return 0; }\n"
    ),
    "cast destination of a memory set": (
        "P g;\nint main(void) { memset(((void *)&g), 0, sizeof g); g.x = 1; return 0; }\n"
    ),
    "destination of a memory copy": (
        "P g; uint16_t in[4];\nint main(void) { memcpy(&g, in, sizeof g); g.x = 1; return 0; }\n"
    ),
    "pointer compared with a void pointer": (
        "P g;\nstatic const void *last;\nint main(void) { g.x = 1; return &g == last; }\n"
    ),
    "pointer tested against null": (
        "P g;\nstatic int valid(const P *p) { return p != 0; }\n"
        "int main(void) { g.x = 1; return valid(&g); }\n"
    ),
}


@pytest.mark.parametrize("body", SEEN_USES.values(), ids=SEEN_USES.keys())
def test_member_of_a_record_used_in_sight_stays_certain(tmp_path: Path, body: str) -> None:
    assert outcome(tmp_path, body)["P::x"] == (RuleId.WRITE_ONLY_MEMBER, *SEEN)


def test_unused_member_of_a_record_that_leaves_is_uncertain(tmp_path: Path) -> None:
    body = "P g;\nint main(void) { g.x = 1; hal_send(&g); return 0; }\n"

    assert outcome(tmp_path, body)["P::y"] == (RuleId.UNUSED_MEMBER, *HIDDEN)


def test_the_reason_is_named(tmp_path: Path) -> None:
    body = "P g;\nint main(void) { g.x = 1; hal_send(&g); return 0; }\n"

    assert uncertainties(tmp_path, body) == {Uncertainty.WHOLE_OBJECT_USE}


def test_record_only_named_in_sizeof_stays_certain(tmp_path: Path) -> None:
    body = "P g;\nint main(void) { g.x = 1; return (int)sizeof(hal_send(&g), g); }\n"

    assert outcome(tmp_path, body)["P::x"][1] is Confidence.CERTAIN


def test_member_of_a_freed_record_stays_certain(tmp_path: Path) -> None:
    body = (
        "static P *slot;\n"
        "int main(void) { slot = malloc(sizeof *slot); slot->x = 1; free(slot); return 0; }\n"
    )

    assert outcome(tmp_path, body)["P::x"][1] is Confidence.CERTAIN
