from pathlib import Path

import pytest

from tests.integration.frontend.extraction import (
    MAIN_FILE,
    accesses,
    extract_file,
    extract_source,
    fact_path,
    references,
    symbol,
    write_sources,
)
from zeroref.model import (
    AccessKind,
    DiagnosticSeverity,
    SymbolAttribute,
    SymbolKind,
)

DECLARATIONS = """
    #define SET_B(o, v) ((o).b = (v))
    typedef struct { int a; int b; struct { int y; } inner; int list[2]; } T;
    struct Outer { int depth; };
    enum Color { RED, GREEN };
    T x;
    T *p;
    int y;
    int i;
    int buf[4];
    T items[2];
    int *ptr;
    void (*handler)(void);
    void (*callback)(void);
    static int hidden;
    void use(int value);
    void tick(void);
"""


def test_declarations_become_symbols_with_their_kinds(tmp_path: Path) -> None:
    facts = extract_source(
        tmp_path,
        DECLARATIONS
        + """
        void run(int count)
        {
            static int calls;
            int local;
        }
        """,
    )

    kinds = {item.qualified_name: item.kind for item in facts.symbols}
    assert kinds == kinds | {
        "SET_B": SymbolKind.MACRO,
        "T": SymbolKind.TYPEDEF,
        "T::b": SymbolKind.MEMBER,
        "Outer": SymbolKind.TAG,
        "Outer::depth": SymbolKind.MEMBER,
        "Color": SymbolKind.TAG,
        "RED": SymbolKind.ENUM_CONSTANT,
        "x": SymbolKind.GLOBAL,
        "hidden": SymbolKind.STATIC,
        "use": SymbolKind.FUNCTION,
        "run": SymbolKind.FUNCTION,
        "run::count": SymbolKind.PARAMETER,
        "run::calls": SymbolKind.STATIC,
        "run::local": SymbolKind.LOCAL,
    }


def test_member_belongs_to_its_record(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "typedef struct { int a; int b; } T;")

    member = symbol(facts, "T::b")

    assert member.record_id == "c:@SA@T"
    assert (member.symbol_id, member.name, member.is_definition) == ("c:@SA@T@FI@b", "b", True)


def test_unnamed_record_is_named_after_its_declarator(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "typedef struct { struct { int y; } inner[2]; } T;")

    member = symbol(facts, "T::inner::y")

    assert member.record_id is not None
    assert member.record_id.startswith("c:@SA@T@S@main.c@")


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("struct Outer { union { int u1; long u2; }; int after; };", "Outer::u2"),
        ("struct { int a; } single;", "single::a"),
        ("struct { int a; };", "(anonymous)::a"),
        ("struct { int a; };\nvoid run(void);", "(anonymous)::a"),
    ],
)
def test_members_of_anonymous_records(tmp_path: Path, source: str, name: str) -> None:
    facts = extract_source(tmp_path, source)

    assert symbol(facts, name).kind is SymbolKind.MEMBER


@pytest.mark.parametrize(
    ("source", "name", "record_id"),
    [
        ("struct Outer { union { int u1; long u2; }; int after; };", "Outer::u2", "c:@S@Outer"),
        (
            "struct Outer { struct { struct { int deep; }; }; };",
            "Outer::deep",
            "c:@S@Outer",
        ),
        ("typedef struct { int a; } T;", "T::a", "c:@SA@T"),
    ],
)
def test_members_of_anonymous_member_records_belong_to_the_outer_record(
    tmp_path: Path, source: str, name: str, record_id: str
) -> None:
    facts = extract_source(tmp_path, source)

    assert symbol(facts, name).record_id == record_id


def test_members_of_an_anonymous_record_inside_a_union_are_union_members(
    tmp_path: Path,
) -> None:
    facts = extract_source(tmp_path, "union Reg { struct { int lo; int hi; }; long all; };")

    assert SymbolAttribute.UNION_MEMBER in symbol(facts, "Reg::hi").attributes


@pytest.mark.parametrize(
    ("source", "name", "type_record_id"),
    [
        ("struct S { int a; };\nstruct S single;", "single", "c:@S@S"),
        ("struct S { int a; };\nvolatile struct S many[2][3];", "many", "c:@S@S"),
        ("typedef struct S { int a; } S_t;\nS_t named;", "named", "c:@S@S"),
        ("typedef struct S { int a; } S_t;", "S_t", "c:@S@S"),
        ("union U { int a; };\nunion U shared;", "shared", "c:@U@U"),
        ("struct In { int a; };\nstruct Out { struct In in; };", "Out::in", "c:@S@In"),
        ("struct S { int a; };\nint get(struct S s) { return s.a; }", "get::s", "c:@S@S"),
        ("struct S { int a; };\nvoid run(void) { struct S local; }", "run::local", "c:@S@S"),
        ("struct S { int a; };\nstruct S *pointer;", "pointer", None),
        ("typedef struct S *S_p;", "S_p", None),
        ("int plain;", "plain", None),
        ("enum E { A };\nenum E state;", "state", None),
    ],
)
def test_objects_and_typedefs_know_their_record_type(
    tmp_path: Path, source: str, name: str, type_record_id: str | None
) -> None:
    facts = extract_source(tmp_path, source)

    assert symbol(facts, name).type_record_id == type_record_id


def test_each_declaration_is_recorded_once(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "typedef struct { struct { int y; } inner; } T;")

    names = [item.qualified_name for item in facts.symbols]

    assert sorted(names) == ["T", "T::inner", "T::inner::y"]


def test_symbol_extent_starts_at_the_first_token_of_its_declaration(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "static volatile int\ncounter = 0;\n")

    found = symbol(facts, "counter")

    assert (found.extent.start.line, found.extent.start.column) == (1, 1)
    assert (found.span.start.line, found.extent.end_offset) == (2, 31)


def test_symbol_from_a_macro_has_an_extent_around_its_name(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "#define DECLARE(name) int name;\n\nDECLARE(made)\n")

    found = symbol(facts, "made")

    assert found.extent.start.path == found.span.start.path
    assert found.extent.start.offset <= found.span.start.offset <= found.extent.end_offset


def test_spans_in_a_file_with_crlf_line_ends_point_at_their_bytes(tmp_path: Path) -> None:
    raw = b"static volatile int\r\ncounter = 0;\r\nvoid run(void) { counter = 1; }\r\n"
    (tmp_path / MAIN_FILE).write_bytes(raw)

    facts = extract_file(tmp_path / MAIN_FILE)

    found = symbol(facts, "counter")
    spans = [found.span, *(item.span for item in references(facts, "counter"))]
    name_length = len(b"counter")
    starts = [raw[span.start.offset : span.start.offset + name_length] for span in spans]
    assert starts == [b"counter"] * 2
    assert (found.extent.start.offset, found.span.start.line) == (0, 2)


def test_symbol_span_starts_at_its_name(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "int first;\nint second = 2;\n")

    span = symbol(facts, "second").span

    assert (span.start.path, span.start.line, span.start.column) == (
        fact_path(tmp_path / MAIN_FILE),
        2,
        5,
    )
    assert (span.start.offset, span.end_offset) == (15, 25)


@pytest.mark.parametrize(
    ("declaration", "name", "expected"),
    [
        ("struct S { unsigned flag : 1; };", "S::flag", {SymbolAttribute.BITFIELD}),
        ("union U { int i; float f; };", "U::f", {SymbolAttribute.UNION_MEMBER}),
        ("union U { int all; struct { int lo; }; };", "U::lo", {SymbolAttribute.UNION_MEMBER}),
        ("struct S { volatile int v; };", "S::v", {SymbolAttribute.VOLATILE}),
        ("struct S { volatile int v[2]; };", "S::v", {SymbolAttribute.VOLATILE}),
        ("struct __attribute__((packed)) S { int p; };", "S::p", {SymbolAttribute.PACKED}),
        ("struct S { int plain; };", "S::plain", set()),
        ("volatile int ready;", "ready", {SymbolAttribute.VOLATILE}),
        ('int placed __attribute__((section("ramdata")));', "placed", {SymbolAttribute.SECTION}),
        (
            'struct S { int a; };\nstruct S kept __attribute__((section("ramdata")));',
            "kept",
            {SymbolAttribute.SECTION},
        ),
        ("extern int shared;", "shared", {SymbolAttribute.EXTERN_DECL}),
        ("extern int defined = 1;", "defined", set()),
        ("interrupt void isr(void) {}", "isr", {SymbolAttribute.INTERRUPT}),
    ],
)
def test_symbol_attributes(
    tmp_path: Path, declaration: str, name: str, expected: set[SymbolAttribute]
) -> None:
    facts = extract_source(tmp_path, declaration)

    assert symbol(facts, name).attributes == expected


def test_extern_declaration_is_not_a_definition_nor_a_reference(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "extern int shared;\nvoid f(void) { extern int shared; }")

    declarations = [item for item in facts.symbols if item.name == "shared"]

    assert [item.is_definition for item in declarations] == [False, False]
    assert {item.kind for item in declarations} == {SymbolKind.GLOBAL}
    assert references(facts, "shared") == []


@pytest.mark.parametrize(
    ("source", "generated"),
    [
        ("#define DEF_FLAG(n) static int n;\nDEF_FLAG(flag)", {"flag"}),
        ("#define FIELD(n) int n;\nstruct S { FIELD(a) int b; };", {"S::a"}),
        ("#define EXTERN extern\nEXTERN int shared;", set()),
        ("#define WIDTH 4\nint buffer[WIDTH];", set()),
    ],
)
def test_declarations_written_by_a_macro_are_marked(
    tmp_path: Path, source: str, generated: set[str]
) -> None:
    facts = extract_source(tmp_path, source)

    marked = {
        item.qualified_name
        for item in facts.symbols
        if SymbolAttribute.MACRO_GENERATED in item.attributes
    }

    assert marked == generated


@pytest.mark.parametrize(
    "source",
    [
        "int counter;",
        "static int counter;",
        "extern int counter;\nint counter;",
        "int counter;\nint counter;",
        "void f(void) { static int counter; }",
    ],
)
def test_a_variable_without_an_initializer_is_a_definition(tmp_path: Path, source: str) -> None:
    facts = extract_source(tmp_path, source)

    definitions = [item.is_definition for item in facts.symbols if item.name == "counter"]

    assert definitions[-1] is True


def test_own_initializer_is_not_a_reference(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "int counter = 5;\nint total = sizeof(total);\n")

    assert accesses(facts, "counter") == []
    assert accesses(facts, "total") == [AccessKind.SIZEOF]


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("x.b = 1;", {"T::b": [AccessKind.WRITE], "x": [AccessKind.WRITE]}),
        ("p->b = 1;", {"T::b": [AccessKind.WRITE], "p": [AccessKind.READ]}),
        ("x.b++;", {"T::b": [AccessKind.READ_WRITE], "x": [AccessKind.READ_WRITE]}),
        ("--x.b;", {"T::b": [AccessKind.READ_WRITE]}),
        ("x.b |= 1;", {"T::b": [AccessKind.READ_WRITE], "x": [AccessKind.READ_WRITE]}),
        ("ptr = &x.b;", {"T::b": [AccessKind.ADDRESS], "x": [AccessKind.ADDRESS]}),
        ("use(x.b);", {"T::b": [AccessKind.READ], "use": [AccessKind.CALL]}),
        ("y = (int)sizeof(x.b);", {"T::b": [AccessKind.SIZEOF], "x": [AccessKind.SIZEOF]}),
        ("y = x.b;", {"T::b": [AccessKind.READ], "y": [AccessKind.WRITE]}),
        ("y = (x.b);", {"T::b": [AccessKind.READ]}),
        ("(x).b = 1;", {"x": [AccessKind.WRITE]}),
        (
            "x.inner.y = 2;",
            {"T::inner::y": [AccessKind.WRITE], "T::inner": [AccessKind.WRITE]},
        ),
        ("x.list[i] = 2;", {"T::list": [AccessKind.WRITE], "i": [AccessKind.READ]}),
        ("buf[i] = 1;", {"buf": [AccessKind.WRITE], "i": [AccessKind.READ]}),
        ("buf[1]++;", {"buf": [AccessKind.READ_WRITE]}),
        ("ptr[0] = 1;", {"ptr": [AccessKind.READ]}),
        ("*ptr = 1;", {"ptr": [AccessKind.READ]}),
        ("y = buf[0] + *ptr;", {"buf": [AccessKind.READ], "ptr": [AccessKind.READ]}),
        ("handler = tick;", {"tick": [AccessKind.ADDRESS], "handler": [AccessKind.WRITE]}),
        ("handler = &tick;", {"tick": [AccessKind.ADDRESS]}),
        ("callback();", {"callback": [AccessKind.READ]}),
        ("y = y = 1;", {"y": [AccessKind.WRITE, AccessKind.WRITE]}),
        ("y = RED;", {"RED": [AccessKind.READ]}),
        # The operand of sizeof is never evaluated.
        ("y = sizeof(*ptr);", {"ptr": [AccessKind.SIZEOF]}),
        ("y = sizeof(buf[i]);", {"buf": [AccessKind.SIZEOF], "i": [AccessKind.SIZEOF]}),
        ("y = sizeof(x.b + i);", {"T::b": [AccessKind.SIZEOF], "i": [AccessKind.SIZEOF]}),
        ("y = sizeof(tick());", {"tick": [AccessKind.SIZEOF]}),
        # An array used as a pointer gives its address away.
        ("ptr = buf;", {"buf": [AccessKind.ADDRESS]}),
        ("ptr = buf + 1;", {"buf": [AccessKind.ADDRESS]}),
        ("*buf = 1;", {"buf": [AccessKind.WRITE]}),
        ("items->b = 1;", {"items": [AccessKind.WRITE], "T::b": [AccessKind.WRITE]}),
        ("items[1].b++;", {"items": [AccessKind.READ_WRITE]}),
    ],
)
def test_reference_access(
    tmp_path: Path, statement: str, expected: dict[str, list[AccessKind]]
) -> None:
    facts = extract_source(tmp_path, f"{DECLARATIONS}\nvoid run(void) {{ {statement} }}\n")

    assert {name: accesses(facts, name) for name in expected} == expected


def test_reference_inside_a_macro_expansion_is_marked(tmp_path: Path) -> None:
    facts = extract_source(
        tmp_path, f"{DECLARATIONS}\nvoid run(void) {{ SET_B(x, 4);\n x.b = 5; }}\n"
    )

    found = references(facts, "T::b")

    assert [(item.access, item.in_macro_expansion) for item in found] == [
        (AccessKind.WRITE, True),
        (AccessKind.WRITE, False),
    ]


def test_macro_and_type_uses_are_references(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, f"{DECLARATIONS}\nvoid run(void) {{ T copy; SET_B(x, 4); }}\n")

    assert accesses(facts, "SET_B") == [AccessKind.MACRO_USE]
    assert accesses(facts, "T") == [AccessKind.TYPE_USE] * 4
    assert [item.in_macro_expansion for item in references(facts, "SET_B")] == [False]


def test_macro_used_in_macro_arguments_is_a_reference(tmp_path: Path) -> None:
    facts = extract_source(
        tmp_path, f"{DECLARATIONS}\n#define LIMIT 4\nvoid run(void) {{ SET_B(x, LIMIT); }}\n"
    )

    assert accesses(facts, "LIMIT") == [AccessKind.MACRO_USE]
    assert [item.in_macro_expansion for item in references(facts, "T::b")] == [True]


@pytest.mark.parametrize(
    ("header", "guards"),
    [
        ("#ifndef CONFIG_H\n#define CONFIG_H\n#define SIZE 4\n#endif\n", {"CONFIG_H"}),
        (
            "/* Board settings. */\n// Revision 2\n#if !defined(BOARD_H)\n"
            "#define BOARD_H\n#define SIZE 4\n#endif\n",
            {"BOARD_H"},
        ),
        ("#ifndef CONFIG_H\n#define OTHER_H\n#define SIZE 4\n#endif\n", set()),
        ("#define SIZE 4\n", set()),
        ("/** Notes ** with * stars **/\n#ifndef A_H\n#define A_H\n#endif\n", {"A_H"}),
        # Many comments before a header without a guard once took exponential time.
        ("/* note */\n" * 40 + "#define SIZE 4\n", set()),
    ],
)
def test_header_guards_are_marked(tmp_path: Path, header: str, guards: set[str]) -> None:
    facts = extract_source(tmp_path, '#include "config.h"\n', {"config.h": header})

    marked = {
        item.name for item in facts.symbols if SymbolAttribute.HEADER_GUARD in item.attributes
    }
    assert marked == guards
    assert {item.kind for item in facts.symbols} == {SymbolKind.MACRO}


def test_reference_knows_its_enclosing_function(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "int g;\nint *at = &g;\nvoid run(void) { g = 1; }\n")

    found = references(facts, "g")

    assert [item.enclosing_function_id for item in found] == [None, "c:@F@run"]


def test_reference_span_covers_the_name(tmp_path: Path) -> None:
    facts = extract_source(
        tmp_path, "struct S { int field; } s;\nvoid run(void) { s.field = 1; }\n"
    )

    (reference,) = references(facts, "S::field")

    source = (tmp_path / MAIN_FILE).read_bytes()
    assert source[reference.span.start.offset : reference.span.end_offset] == b"field"
    assert (reference.span.start.line, reference.span.start.column) == (2, 20)


def test_the_files_a_unit_reads_are_recorded(tmp_path: Path) -> None:
    write_sources(
        tmp_path,
        {
            MAIN_FILE: '#include "board.h"\n#ifdef DEBUG\n#include "trace.h"\n#endif\n',
            "board.h": "int boardReady;\n",
            "trace.h": "int traceMask;\n",
        },
    )

    facts = extract_file(tmp_path / MAIN_FILE)

    assert {fact_path(tmp_path / MAIN_FILE), fact_path(tmp_path / "board.h")} <= set(
        facts.files_read
    )
    assert fact_path(tmp_path / "trace.h") not in facts.files_read


def test_inactive_preprocessor_ranges_are_recorded(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "int live;\n#if 0\nint dead;\n#endif\n")

    (inactive,) = facts.inactive_ranges

    assert (inactive.start.path, inactive.start.line) == (fact_path(tmp_path / MAIN_FILE), 2)
    assert inactive.start.offset < (tmp_path / MAIN_FILE).read_bytes().index(b"dead")
    assert [item.name for item in facts.symbols] == ["live"]


def test_packaged_headers_contribute_no_facts(tmp_path: Path) -> None:
    facts = extract_source(
        tmp_path,
        """
        #include <string.h>
        #include <stdint.h>
        uint16_t buffer[4];
        void clear(void) { memset(buffer, 0, sizeof(buffer)); }
        """,
    )

    paths = {item.span.start.path for item in facts.symbols}
    paths |= {item.span.start.path for item in facts.references}
    assert paths == {fact_path(tmp_path / MAIN_FILE)}
    assert {item.name for item in facts.symbols} == {"buffer", "clear"}
    assert facts.inactive_ranges == ()


def test_parse_errors_are_recorded(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, '#include "board.h"\nint broken = ;\n')

    # Parsing keeps going after a missing header, so clang reports it as an error.
    lines = [(item.severity, item.pos.line if item.pos else None) for item in facts.diagnostics]
    assert lines == [(DiagnosticSeverity.ERROR, 1), (DiagnosticSeverity.ERROR, 2)]
    assert "board.h" in facts.diagnostics[0].message
    assert facts.diagnostics[0].category


def test_errors_outside_project_files_are_recorded(tmp_path: Path) -> None:
    write_sources(tmp_path, {MAIN_FILE: "#define size_t int\n#include <stddef.h>\n"})

    facts = extract_file(tmp_path / MAIN_FILE, defines=("1x",))

    positions = [item.pos for item in facts.diagnostics]
    assert positions[0] is None
    assert positions[1] is not None
    assert positions[1].path.endswith("stddef.h")


def test_facts_name_their_compile_job(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "int g;")

    assert (facts.project, facts.configuration, facts.main_file) == (
        "app",
        "Debug",
        fact_path(tmp_path / MAIN_FILE),
    )


def test_header_symbols_keep_their_identity_across_translation_units(tmp_path: Path) -> None:
    write_sources(
        tmp_path,
        {
            "shared.h": "typedef struct { int a; struct { int y; } inner; } T;\n",
            "one.c": '#include "shared.h"\nT one;\n',
            "two.c": '#include "shared.h"\nint pad;\nT two;\n',
        },
    )

    first, second = extract_file(tmp_path / "one.c"), extract_file(tmp_path / "two.c")

    for name in ("T::a", "T::inner::y"):
        assert symbol(first, name).symbol_id == symbol(second, name).symbol_id


@pytest.mark.parametrize(
    ("header", "name"),
    [
        ("typedef struct { struct { int y; } inner; } T;\n", "T::inner::y"),
        ("static int counter;\n", "counter"),
        ("#define LIMIT 4\n", "LIMIT"),
    ],
)
def test_file_local_symbols_of_same_named_files_stay_apart(
    tmp_path: Path, header: str, name: str
) -> None:
    write_sources(
        tmp_path,
        {
            "a/local.h": header,
            "b/local.h": header,
            "a/main.c": '#include "local.h"\n',
            "b/main.c": '#include "local.h"\n',
        },
    )

    first, second = extract_file(tmp_path / "a/main.c"), extract_file(tmp_path / "b/main.c")

    assert symbol(first, name).symbol_id != symbol(second, name).symbol_id
