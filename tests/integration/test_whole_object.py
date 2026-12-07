"""Members of a record read whole, where ZeroRef sees it or not, are not reported.

A copy of a record reads every member it holds, and a record whose address
goes where ZeroRef cannot see may have any member read there.
"""

from pathlib import Path

import pytest

from tests.integration.test_pipeline import workspace
from zeroref.model import Confidence, Fixability, RuleId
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


SEEN = (Confidence.CERTAIN, Fixability.AUTO)

READ_WHOLE = {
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
    "value to a function with a body": (
        "P g;\nstatic void take(P p) { (void)p; }\nint main(void) { g.x = 1; take(g); return 0; }\n"
    ),
    "copy into another object": "P a, b;\nint main(void) { a.x = 1; b = a; return b.y; }\n",
    "returned": (
        "P g;\nstatic P last(void) { return g; }\nint main(void) { g.x = 1; last(); return 0; }\n"
    ),
    "initializer of another object": (
        "P g;\nint main(void) { g.x = 1; P copy = g; return copy.y; }\n"
    ),
    "member held by value and copied": (
        "Outer o;\nint main(void) { o.inner.x = 1; P copy = o.inner; return copy.y; }\n"
    ),
    "record copied through a pointer": (
        "P g; P *current = &g;\nint main(void) { g.x = 1; P copy = *current; return copy.y; }\n"
    ),
    "record held in a copied record": (
        "Outer a, b;\nint main(void) { a.inner.x = 1; b = a; return b.z; }\n"
    ),
    "record held in a record named by inline assembly text": (
        'Outer o;\nint main(void) { o.inner.x = 1; __asm(" MOVL XAR4,#_o"); return o.z; }\n'
    ),
    "record copied from a queue": (
        "P queue[4]; P *head = queue;\n"
        "int main(void) { queue[0].x = 1; P next = *head++; return next.y; }\n"
    ),
}


@pytest.mark.parametrize("body", READ_WHOLE.values(), ids=READ_WHOLE.keys())
def test_member_of_a_record_read_whole_is_not_reported(tmp_path: Path, body: str) -> None:
    assert "P::x" not in outcome(tmp_path, body)


SEEN_USES = {
    "address to a function with a body": (
        "P g;\nstatic void fill(P *p) { p->x = 1; }\nint main(void) { fill(&g); return 0; }\n"
    ),
    "function with a body declared without a prototype": (
        "P g;\nvoid fill();\nvoid fill(P *p) { p->y = 0; }\n"
        "int main(void) { g.x = 1; fill(&g); return g.y; }\n"
    ),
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
    "record a copied record points to": (
        "P g; Context a, b;\n"
        "int main(void) { g.x = 1; a.current = &g; b = a; return b.current != 0; }\n"
    ),
    "another member read": "P g;\nint main(void) { g.x = 1; return g.y; }\n",
}


@pytest.mark.parametrize("body", SEEN_USES.values(), ids=SEEN_USES.keys())
def test_member_of_a_record_used_in_sight_stays_certain(tmp_path: Path, body: str) -> None:
    assert outcome(tmp_path, body)["P::x"] == (RuleId.WRITE_ONLY_MEMBER, *SEEN)


@pytest.mark.parametrize(
    "body",
    [
        "P g;\nint main(void) { g.x = 1; hal_send(&g); return 0; }\n",
        "P a, b;\nint main(void) { a.x = 1; b = a; return b.x; }\n",
    ],
    ids=["handed out of sight", "copied"],
)
def test_member_never_named_in_a_record_read_whole_is_not_reported(
    tmp_path: Path, body: str
) -> None:
    assert "P::y" not in outcome(tmp_path, body)


def test_record_only_named_in_sizeof_stays_certain(tmp_path: Path) -> None:
    body = "P g;\nint main(void) { g.x = 1; return (int)sizeof(hal_send(&g), g); }\n"

    assert outcome(tmp_path, body)["P::x"][1] is Confidence.CERTAIN


def test_member_of_a_freed_record_stays_certain(tmp_path: Path) -> None:
    body = (
        "static P *slot;\n"
        "int main(void) { slot = malloc(sizeof *slot); slot->x = 1; free(slot); return 0; }\n"
    )

    assert outcome(tmp_path, body)["P::x"][1] is Confidence.CERTAIN
