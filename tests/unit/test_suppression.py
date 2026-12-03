import pytest

from zeroref.globs import compile_glob
from zeroref.model import RuleId, SourcePos, SourceSpan, SymbolDecl, SymbolKind
from zeroref.suppression import KeepMarker, find_keep_markers, is_kept

DEFAULT_GLOBS = (compile_glob("rsvd*"), compile_glob("reserved*"))


def member(name: str, line: int, first_line: int | None = None) -> SymbolDecl:
    span = SourceSpan(SourcePos("/work/regs.h", 0, line, 9), 0)
    extent = SourceSpan(SourcePos("/work/regs.h", 0, first_line or line, 1), 0)
    return SymbolDecl(
        symbol_id=f"c:@S@Regs@FI@{name}",
        name=name,
        qualified_name=f"Regs::{name}",
        kind=SymbolKind.MEMBER,
        span=span,
        extent=extent,
        is_definition=True,
        record_id="c:@S@Regs",
        attributes=frozenset(),
    )


@pytest.mark.parametrize(
    ("raw", "markers"),
    [
        (b"int x; // zeroref:keep\n", {1: KeepMarker(None, own_line=False)}),
        (
            b"int a;\n/* zeroref:keep(write-only-member) */\nint b;\n",
            {2: KeepMarker(frozenset({RuleId.WRITE_ONLY_MEMBER}))},
        ),
        (
            b"int c; // zeroref:keep( unused-member ,write-only-member )\n",
            {
                1: KeepMarker(
                    frozenset({RuleId.UNUSED_MEMBER, RuleId.WRITE_ONLY_MEMBER}), own_line=False
                )
            },
        ),
        (
            b"/*\n * Kept for the bootloader.\n * zeroref:keep\n */\n",
            {4: KeepMarker(None)},
        ),
        (
            b"int d; // zeroref:keep(unused-membr)\n",
            {1: KeepMarker(frozenset(), own_line=False, unknown_rules=("unused-membr",))},
        ),
    ],
)
def test_keep_markers_in_comments(raw: bytes, markers: dict[int, KeepMarker]) -> None:
    assert find_keep_markers(raw) == markers


@pytest.mark.parametrize(
    "raw",
    [
        b'const char *text = "// zeroref:keep";\n',
        b"int e; // zeroref:keeper\n",
        b"int zeroref_keep;\n",
    ],
)
def test_text_that_only_looks_like_a_marker_is_not_one(raw: bytes) -> None:
    assert find_keep_markers(raw) == {}


@pytest.mark.parametrize(
    ("marker_line", "rule", "kept"),
    [
        (5, RuleId.UNUSED_MEMBER, True),
        (4, RuleId.UNUSED_MEMBER, True),
        (3, RuleId.UNUSED_MEMBER, False),
        (6, RuleId.UNUSED_MEMBER, False),
        (5, RuleId.WRITE_ONLY_MEMBER, False),
    ],
)
def test_marker_keeps_a_declaration_on_its_line_or_the_line_above(
    marker_line: int, rule: RuleId, kept: bool
) -> None:
    markers = {marker_line: KeepMarker(frozenset({RuleId.UNUSED_MEMBER}))}

    assert is_kept(member("spare", 5), rule, markers, ()) is kept


def test_trailing_marker_does_not_keep_the_next_line() -> None:
    markers = find_keep_markers(b"int a; // zeroref:keep\nint b;\n")

    assert is_kept(member("a", 1), RuleId.UNUSED_GLOBAL, markers, ())
    assert not is_kept(member("b", 2), RuleId.UNUSED_GLOBAL, markers, ())


def test_block_comment_above_keeps_the_declaration_below_it() -> None:
    markers = find_keep_markers(b"/*\n * zeroref:keep\n */\nint spare;\n")

    assert is_kept(member("spare", 4), RuleId.UNUSED_GLOBAL, markers, ())


def test_marker_before_code_on_its_line_keeps_that_line() -> None:
    markers = find_keep_markers(b"/* zeroref:keep */ int spare;\nint next;\n")

    assert is_kept(member("spare", 1), RuleId.UNUSED_GLOBAL, markers, ())
    assert not is_kept(member("next", 2), RuleId.UNUSED_GLOBAL, markers, ())


@pytest.mark.parametrize(
    "raw",
    [
        b"/* zeroref:keep */\nstatic void\nhelper(void) { }\n",
        b"static void // zeroref:keep\nhelper(void) { }\n",
        b"static void\nhelper(void) { } // zeroref:keep\n",
    ],
)
def test_marker_keeps_a_declaration_written_over_several_lines(raw: bytes) -> None:
    lines = raw.decode().splitlines()
    first_line = next(number for number, text in enumerate(lines, 1) if "static" in text)
    name_line = next(number for number, text in enumerate(lines, 1) if "helper" in text)
    helper = member("helper", name_line, first_line)

    assert is_kept(helper, RuleId.UNUSED_FUNCTION, find_keep_markers(raw), ())


def test_marker_alone_on_a_crlf_line_keeps_the_next_line() -> None:
    markers = find_keep_markers(b"int a;\r\n// zeroref:keep\r\nint g;\r\n")

    assert markers == {2: KeepMarker(None, own_line=True)}


def test_several_markers_in_one_comment_add_up() -> None:
    markers = find_keep_markers(b"int g; // zeroref:keep zeroref:keep(unused-global)\n")

    assert markers == {1: KeepMarker(None, own_line=False)}


def test_empty_rule_list_keeps_from_every_rule() -> None:
    assert find_keep_markers(b"int g; // zeroref:keep()\n") == {1: KeepMarker(None, own_line=False)}


def test_marker_without_rules_keeps_from_every_rule() -> None:
    markers = {5: KeepMarker(None)}

    assert all(is_kept(member("spare", 5), rule, markers, ()) for rule in RuleId)


@pytest.mark.parametrize(
    ("name", "kept"),
    [("rsvd1", True), ("RSVD_2", True), ("Reserved", True), ("spare", False), ("my_rsvd", False)],
)
def test_keep_globs_match_names_ignoring_case(name: str, kept: bool) -> None:
    assert is_kept(member(name, 5), RuleId.UNUSED_MEMBER, {}, DEFAULT_GLOBS) is kept
