"""Structs and unions read as a value, which reads every member they hold."""

from pathlib import Path

import pytest

from tests.integration.frontend.extraction import extract_source, symbol

HEADER = """\
struct inner { int x; };
struct outer { int a; struct inner in; struct inner list[2]; };
struct outer s, t, arr[2];
struct outer *p;
extern void take(struct outer value);
extern void take_pointer(const struct outer *value);
extern void take_all(struct outer *items);
extern struct outer *current(void);
unsigned short buffer[8];
"""
NAMED_RECORD_PREFIX = "c:@S@"


def whole_reads(tmp_path: Path, body: str) -> set[tuple[str, str]]:
    """The record and source text of each whole read in ``body``.

    Like a reference, a member expression starts at the member's name.
    """
    source = HEADER + body
    facts = extract_source(tmp_path, source)
    return {
        (
            read.record_id.removeprefix(NAMED_RECORD_PREFIX),
            source[read.span.start.offset : read.span.end_offset],
        )
        for read in facts.whole_reads
    }


READ_AS_A_VALUE = {
    "assigned to another variable": (
        "void f(void) { t = s; }\n",
        {("outer", "s")},
    ),
    "returned": ("struct outer f(void) { return s; }\n", {("outer", "s")}),
    "passed by value": ("void f(void) { take(s); }\n", {("outer", "s")}),
    "an initializer": ("void f(void) { struct outer copy = s; }\n", {("outer", "s")}),
    "a struct member": (
        "void f(void) { struct inner copy = s.in; }\n",
        {("inner", "in")},
    ),
    "a struct member of an array element": (
        "void f(void) { struct inner copy = s.list[1]; }\n",
        {("inner", "s.list[1]")},
    ),
    "the object a pointer points to": ("void f(void) { t = *p; }\n", {("outer", "*p")}),
    "a member through a pointer": (
        "void f(void) { struct inner copy = p->in; }\n",
        {("inner", "in")},
    ),
    "an array element": ("void f(void) { t = arr[1]; }\n", {("outer", "arr[1]")}),
    "an element through a pointer": ("void f(void) { t = p[1]; }\n", {("outer", "p[1]")}),
    "a branch of a conditional": (
        "void f(int c) { t = c ? s : arr[0]; }\n",
        {("outer", "s"), ("outer", "arr[0]")},
    ),
    "an element of an initializer list": (
        "void f(void) { struct outer pair[2] = { s, { 0 } }; }\n",
        {("outer", "s")},
    ),
    "a pointer that moves on": ("void f(void) { t = *p++; }\n", {("outer", "*p++")}),
    "a pointer plus an offset": ("void f(void) { t = *(p + 1); }\n", {("outer", "*(p + 1)")}),
    "an array plus an offset": (
        "void f(void) { t = *(arr + 1); }\n",
        {("outer", "*(arr + 1)")},
    ),
    "other bytes cast to the record": (
        "void f(void) { t = *(struct outer *)buffer; }\n",
        {("outer", "*(struct outer *)buffer")},
    ),
    "the record a call returns a pointer to": (
        "void f(void) { t = *current(); }\n",
        {("outer", "*current()")},
    ),
}


@pytest.mark.parametrize(("body", "expected"), READ_AS_A_VALUE.values(), ids=READ_AS_A_VALUE.keys())
def test_record_read_as_a_value_is_read_whole(
    tmp_path: Path, body: str, expected: set[tuple[str, str]]
) -> None:
    assert whole_reads(tmp_path, body) == expected


NOT_READ_AS_A_VALUE = {
    "a member read": "int f(void) { return s.a; }\n",
    "a member of a member written": "void f(void) { s.in.x = 1; }\n",
    "its size": "unsigned long f(void) { return sizeof(s) + sizeof s.in; }\n",
    "its address taken": "void f(void) { p = &s; }\n",
    "its address passed": "void f(void) { take_pointer(&s); }\n",
    "an array passed as a pointer": "void f(void) { take_all(arr); }\n",
    "a pointer moved on": "void f(void) { p++; }\n",
    "cast to void": "void f(void) { (void)s; }\n",
    "a statement of its own": "void f(void) { s; }\n",
    "a statement of an if": "void f(int c) { if (c) s; }\n",
}


@pytest.mark.parametrize("body", NOT_READ_AS_A_VALUE.values(), ids=NOT_READ_AS_A_VALUE.keys())
def test_record_not_read_as_a_value_is_not_read_whole(tmp_path: Path, body: str) -> None:
    assert whole_reads(tmp_path, body) == set()


@pytest.mark.parametrize(
    "body",
    ["void f(void) { s = t; }\n", "void f(void) { *p = t; }\n"],
    ids=["a variable", "the object a pointer points to"],
)
def test_record_assigned_to_is_not_read_whole(tmp_path: Path, body: str) -> None:
    assert whole_reads(tmp_path, body) == {("outer", "t")}


def test_typedef_of_an_anonymous_struct_is_read_as_the_record_of_its_members(
    tmp_path: Path,
) -> None:
    source = "typedef struct { int id; } Message;\nMessage m, n;\nvoid f(void) { n = m; }\n"

    facts = extract_source(tmp_path, source)

    assert {read.record_id for read in facts.whole_reads} == {
        symbol(facts, "Message::id").record_id
    }


def test_records_of_packaged_headers_are_not_read_whole(tmp_path: Path) -> None:
    source = "#include <time.h>\nstruct tm now, then;\nvoid f(void) { then = now; }\n"

    assert extract_source(tmp_path, source).whole_reads == ()


def test_member_access_that_error_recovery_dropped_is_no_whole_read(tmp_path: Path) -> None:
    # Clang keeps the record but drops the access to a member of an unknown type.
    source = (
        "typedef struct { Uint16 level; } Status;\n"
        "Status now;\n"
        "int f(void) { return now.level > 3U; }\n"
    )

    assert extract_source(tmp_path, source).whole_reads == ()
