"""Names that a unit with errors lost from its syntax tree.

Clang drops a statement with an error from the syntax tree, and every use of
a member whose type it does not know. The names written there are recorded
as lost mentions, so that the analysis does not take a lost read for no read.
"""

from pathlib import Path

import pytest

from tests.integration.frontend.extraction import extract_source, symbol
from zeroref.model import SymbolAttribute, TranslationUnitFacts

DECLARATIONS = """\
typedef struct { int a; int b; } Tag_t;
Tag_t gTag;
int gOut;
int gArg;
#define PLUS_ONE(x) ((x) + 1)
#define READ_BOTH() (gArg + gTag.a)
#define BOTH (gArg + gTag.a)
"""


def lost_on_line(facts: TranslationUnitFacts, line: int) -> set[tuple[str, bool]]:
    """The lost names on ``line`` and whether each follows "." or "->"."""
    return {
        (item.name, item.member_access)
        for item in facts.lost_mentions
        if item.span.start.line == line
    }


def task(*statements: str) -> str:
    """The declarations, then a function of the ``statements``, the first on line 10."""
    body = "".join(f"    {statement}\n" for statement in statements)
    return f"{DECLARATIONS}void task(void)\n{{\n{body}}}\n"


def test_a_unit_without_errors_loses_nothing(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, task("gOut = gTag.b + PLUS_ONE(gArg);"))

    assert facts.lost_mentions == ()


def test_the_names_of_a_dropped_statement_are_lost(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, task("gOut = gTag.b + undefinedVar;"))

    assert lost_on_line(facts, 10) == {
        ("gOut", False),
        ("gTag", False),
        ("b", True),
        ("undefinedVar", False),
    }


def test_the_names_of_a_condition_with_an_error_are_lost(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, task("if (gTag.a == UNDEFINED_LIMIT) { gOut = 1; }"))

    assert lost_on_line(facts, 10) == {("gTag", False), ("a", True), ("UNDEFINED_LIMIT", False)}


def test_the_names_of_parsed_statements_in_a_unit_with_errors_are_not_lost(
    tmp_path: Path,
) -> None:
    facts = extract_source(tmp_path, task("gOut = gTag.b;", "gOut = undefinedVar;"))

    assert lost_on_line(facts, 10) == set()


def test_preprocessor_lines_and_inactive_code_lose_nothing(tmp_path: Path) -> None:
    source = (
        '#pragma DATA_SECTION(gTag, "ramgs0")\n'
        f"{task('gOut = undefinedVar;')}"
        "#ifdef NOT_CONFIGURED\nvoid other(void) { gOut = gTag.b; }\n#endif\n"
    )

    facts = extract_source(tmp_path, source)

    # Line 11 is the dropped statement; the pragma, macro and inactive lines lose nothing.
    assert {item.span.start.line for item in facts.lost_mentions} == {11}


def test_tag_names_and_attribute_arguments_lose_nothing(tmp_path: Path) -> None:
    """Clang spells a reference to a tag with its keyword, as "struct Tag"."""
    source = (
        "struct Tag { int a; };\n"
        "union U { int x; };\n"
        "enum E { E_ONE };\n"
        "struct Tag *gPtr;\n"
        "union U gU;\n"
        "enum E gE;\n"
        "int gSize = sizeof(struct Tag);\n"
        'int gAligned __attribute__((aligned(4), section(".ebss")));\n'
        "void f(void) { gE = undefinedVar; }\n"
    )

    facts = extract_source(tmp_path, source)

    assert {item.span.start.line for item in facts.lost_mentions} == {9}


def test_an_attribute_without_its_list_hides_no_lost_names(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, "int gBroken __attribute__;\nint gNext = undefinedVar;\n")

    assert ("undefinedVar", False) in {
        (item.name, item.member_access) for item in facts.lost_mentions
    }


def test_the_member_of_a_dropped_offsetof_is_named_as_a_member(tmp_path: Path) -> None:
    source = (
        "#include <stddef.h>\n"
        "typedef struct { int gain; } Cfg_t;\n"
        "int read(const char *buf) { return buf[offsetof(Cfg_t, gain)] + undefinedVar; }\n"
    )

    facts = extract_source(tmp_path, source)

    assert ("gain", True) in {(item.name, item.member_access) for item in facts.lost_mentions}


def test_a_macro_argument_is_lost_only_with_its_statement(tmp_path: Path) -> None:
    facts = extract_source(
        tmp_path, task("gOut = PLUS_ONE(gArg);", "gOut = PLUS_ONE(gArg) + undefinedVar;")
    )

    assert ("gArg", False) not in lost_on_line(facts, 10)
    assert ("gArg", False) in lost_on_line(facts, 11)


@pytest.mark.parametrize("macro", ["READ_BOTH()", "BOTH"])
def test_the_names_in_the_body_of_a_dropped_macro_use_are_lost_where_it_is_used(
    tmp_path: Path, macro: str
) -> None:
    facts = extract_source(tmp_path, task(f"gOut = {macro};", f"gOut = {macro} + undefinedVar;"))

    assert lost_on_line(facts, 10) == set()
    assert {("gArg", False), ("a", True)} <= lost_on_line(facts, 11)


def test_names_in_a_header_with_errors_are_lost_too(tmp_path: Path) -> None:
    header = '#include "tag.h"\nstatic inline int peek(void) { return gTag.b + undefinedVar; }\n'
    source = '#include "peek.h"\nint main(void) { return peek(); }\n'

    facts = extract_source(tmp_path, source, {"tag.h": DECLARATIONS, "peek.h": header})

    lost = {(item.name, Path(item.span.start.path).name) for item in facts.lost_mentions}
    assert ("b", "peek.h") in lost


def test_a_member_of_an_unknown_type_is_invalid(tmp_path: Path) -> None:
    source = (
        '#include "missing_types.h"\n'
        "typedef struct { Uint16 count; int plain; } Counters_t;\n"
        "Counters_t counters;\n"
    )

    facts = extract_source(tmp_path, source)

    assert SymbolAttribute.INVALID in symbol(facts, "Counters_t::count").attributes
    assert SymbolAttribute.INVALID not in symbol(facts, "Counters_t::plain").attributes
    assert SymbolAttribute.INVALID not in symbol(facts, "counters").attributes


def test_a_variable_of_an_unknown_type_is_invalid(tmp_path: Path) -> None:
    facts = extract_source(tmp_path, '#include "missing_types.h"\nUint16 counter;\n')

    assert SymbolAttribute.INVALID in symbol(facts, "counter").attributes
