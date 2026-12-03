from pathlib import Path

import pytest
from clang.cindex import Cursor, CursorKind

from tests.integration.frontend.extraction import MAIN_FILE, extract_source
from zeroref.frontend.clang_session import create_index, parse_translation_unit
from zeroref.frontend.initializers import member_inits
from zeroref.model import AccessKind, TranslationUnitFacts

RECORDS = """
    #define PAIR 1, 2
    #define ZERO_S { 0 }
    enum { LAST = 1 };
    struct In { int y; int z; };
    struct S { int a; struct In inner; int arr[2]; int b; };
    union U { int i; float f; };
    struct Outer { union { int u1; long u2; }; int after; };
    struct Bits { int a : 3; int : 5; int b : 2; };
    struct Text { char name[4]; int n; };
    struct In shared;
"""

# (member, element text, brace elided, from macro)
Positional = tuple[str, str, bool, bool]


def initialized(facts: TranslationUnitFacts) -> list[str]:
    names = {item.symbol_id: item.qualified_name for item in facts.symbols}
    found = [item for item in facts.references if item.access is AccessKind.INIT]
    return [
        names[item.symbol_id] for item in sorted(found, key=lambda item: item.span.start.offset)
    ]


def positional(facts: TranslationUnitFacts, source: bytes) -> list[Positional]:
    names = {item.symbol_id: item.qualified_name for item in facts.symbols}
    ordered = sorted(
        facts.positional_inits,
        key=lambda item: (item.element_span.start.offset, item.element_span.end_offset),
    )
    return [
        (
            names[item.member_id],
            source[item.element_span.start.offset : item.element_span.end_offset].decode(),
            item.brace_elided,
            item.from_macro,
        )
        for item in ordered
    ]


def extract_initializer(directory: Path, declaration: str) -> tuple[list[str], list[Positional]]:
    facts = extract_source(directory, f"{RECORDS}\n{declaration}\n")
    source = (directory / MAIN_FILE).read_bytes()
    return initialized(facts), positional(facts, source)


@pytest.mark.parametrize(
    ("declaration", "members"),
    [
        ("struct S d = { .inner.y = 1, .b = 2 };", ["S::inner", "In::y", "S::b"]),
        ("struct S d[2] = { [1].b = 7 };", ["S::b"]),
        ("union U u = { .f = 1.0f };", ["U::f"]),
        ("struct Outer o = { .u1 = 1 };", ["Outer::u1"]),
        ("struct S d = { .arr[LAST] = 1 };", ["S::arr"]),
    ],
)
def test_designators_initialize_their_members(
    tmp_path: Path, declaration: str, members: list[str]
) -> None:
    assert extract_initializer(tmp_path, declaration) == (members, [])


@pytest.mark.parametrize(
    ("declaration", "elements"),
    [
        (
            "struct S p = { 1, { 2, 3 }, { 4, 5 }, 6 };",
            [
                ("S::a", "1", False, False),
                ("S::inner", "{ 2, 3 }", False, False),
                ("In::y", "2", False, False),
                ("In::z", "3", False, False),
                ("S::arr", "{ 4, 5 }", False, False),
                ("S::b", "6", False, False),
            ],
        ),
        (
            "struct S e = { 1, 2, 3, 4, 5, 6 };",
            [
                ("S::a", "1", False, False),
                ("S::inner", "2", True, False),
                ("In::y", "2", True, False),
                ("In::z", "3", True, False),
                ("S::arr", "4", True, False),
                ("S::b", "6", False, False),
            ],
        ),
        (
            "struct S m = { PAIR };",
            [
                ("S::a", "PAIR", False, True),
                ("S::inner", "PAIR", True, True),
                ("In::y", "PAIR", True, True),
            ],
        ),
        ("struct S zero = ZERO_S;", [("S::a", "ZERO_S", False, True)]),
        (
            "struct S list[2] = { { 1 }, { .b = 2 } };",
            [("S::a", "1", False, False)],
        ),
        ("union U u = { 5 };", [("U::i", "5", False, False)]),
        (
            "struct Outer o = { { 1 }, 2 };",
            [("Outer::u1", "1", False, False), ("Outer::after", "2", False, False)],
        ),
        (
            "struct Bits bits = { 1, 2 };",
            [("Bits::a", "1", False, False), ("Bits::b", "2", False, False)],
        ),
        (
            'struct Text text = { "abc", 1 };',
            [("Text::name", '"abc"', False, False), ("Text::n", "1", False, False)],
        ),
        (
            "struct S whole = { 1, shared };",
            [("S::a", "1", False, False), ("S::inner", "shared", False, False)],
        ),
    ],
)
def test_positional_elements_initialize_members_in_order(
    tmp_path: Path, declaration: str, elements: list[Positional]
) -> None:
    _, found = extract_initializer(tmp_path, declaration)

    assert found == elements


@pytest.mark.parametrize(
    ("declaration", "elements"),
    [
        (
            "struct S d = { .inner.y = 1, 5, 6 };",
            [("In::z", "5", False, False), ("S::arr", "6", True, False)],
        ),
        ("struct S d = { .arr[LAST] = 1, 9 };", [("S::b", "9", False, False)]),
        ("struct Outer o = { .u2 = 1, 2 };", [("Outer::after", "2", False, False)]),
        (
            "struct S d = { .inner = { 2, 3 } };",
            [("In::y", "2", False, False), ("In::z", "3", False, False)],
        ),
        (
            "struct S d = { .inner = 2, 3 };",
            [("In::y", "2", True, False), ("In::z", "3", True, False)],
        ),
    ],
)
def test_positions_continue_after_a_designator(
    tmp_path: Path, declaration: str, elements: list[Positional]
) -> None:
    _, found = extract_initializer(tmp_path, declaration)

    assert found == elements


@pytest.mark.parametrize(
    "declaration",
    [
        "struct In excess = { 1, 2, 3 };",
        "struct In range[4] = { [0 ... 2].y = 1 };",
        "struct In unknown[2] = { [sizeof(int) * 7].y = 1 };",
        "struct In index_into_record = { [0] = 1 };",
        "struct In index_into_scalar = { .y[0] = 1 };",
        "struct In member_of_array[2] = { .y = 1 };",
    ],
)
def test_elements_that_do_not_fit_initialize_every_member(tmp_path: Path, declaration: str) -> None:
    members, found = extract_initializer(tmp_path, declaration)

    list_text = declaration[declaration.index("{") : declaration.rindex("}") + 1]
    assert members == ["In::y", "In::z"]
    assert found == [("In::y", list_text, True, False), ("In::z", list_text, True, False)]


def test_anonymous_members_are_not_reported(tmp_path: Path) -> None:
    members, _ = extract_initializer(tmp_path, "struct Outer excess = { 1, 2, 3 };")

    assert members == ["Outer::u1", "Outer::u2", "Outer::after"]


def test_members_of_packaged_records_are_not_reported(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "#include <time.h>\nstruct tm start = { 1 };\n")

    assert facts.references == ()
    assert facts.positional_inits == ()


def test_braces_around_a_scalar_initialize_no_member(tmp_path: Path) -> None:
    assert extract_initializer(tmp_path, "int scalar = { 5 };") == ([], [])


def test_compound_literal_in_a_function_is_mapped(tmp_path: Path) -> None:
    facts = extract_source(
        tmp_path, f"{RECORDS}\nvoid run(void) {{ shared = (struct In){{ .z = 3 }}; }}\n"
    )

    (init,) = [item for item in facts.references if item.access is AccessKind.INIT]
    assert init.enclosing_function_id == "c:@F@run"
    assert initialized(facts) == ["In::z"]


def test_values_inside_initializers_are_read(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, f"{RECORDS}\nint value;\nstruct In d = {{ .y = value }};\n")

    names = {item.symbol_id: item.qualified_name for item in facts.symbols}
    uses = {(names[item.symbol_id], item.access) for item in facts.references}
    assert ("value", AccessKind.READ) in uses


def init_list(directory: Path, declaration: str) -> Cursor:
    path = directory / MAIN_FILE
    path.write_text(f"struct In {{ int y; int z; }};\n{declaration}\n", encoding="utf-8")
    tu = parse_translation_unit(create_index(), path, ["-x", "c"])
    (found,) = [
        item for item in tu.cursor.walk_preorder() if item.kind == CursorKind.INIT_LIST_EXPR
    ]
    return found


@pytest.mark.parametrize(
    "declaration",
    [
        "struct In index_into_record = { [0] = 1 };",
        "struct In index_into_scalar = { .y[0] = 1 };",
        "struct In out_of_bounds[2] = { [7].y = 1 };",
    ],
)
def test_designators_that_do_not_fit_are_a_mismatch_even_unflagged(
    tmp_path: Path, declaration: str
) -> None:
    found = member_inits(init_list(tmp_path, declaration), is_valid=True)

    assert [(item.member.spelling, item.brace_elided) for item in found] == [
        ("y", True),
        ("z", True),
    ]
