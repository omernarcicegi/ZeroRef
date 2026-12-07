import os
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from zeroref.discovery import FileClassifier, SourceFile, SourceSet, file_kind
from zeroref.errors import SourceReadError
from zeroref.globs import compile_glob
from zeroref.model import FileRole, SourcePos, SourceSpan
from zeroref.text_scan import Mention, MentionIndex, MentionKind, scan_text_mentions


def normalized(path: Path) -> str:
    return os.path.normcase(os.path.realpath(path))


def source_set(
    root: Path,
    files: Mapping[str, bytes],
    excluded: Sequence[str] = (),
    other_configurations: Sequence[str] = (),
) -> SourceSet:
    entries = []
    for name, raw in files.items():
        path = root / name
        path.write_bytes(raw)
        kind = file_kind(path)
        assert kind is not None
        role = FileRole.EXCLUDED if name in excluded else FileRole.PROJECT
        entries.append(SourceFile(path=path, project="app", role=role, kind=kind))
    classifier = FileClassifier(
        root=root.resolve(),
        exclude=tuple(compile_glob(name) for name in excluded),
        vendor=(),
        public_api=(),
        build_directories=(),
    )
    return SourceSet(
        files=tuple(entries),
        jobs=(),
        classifier=classifier,
        other_configuration_files=tuple(root / name for name in other_configurations),
    )


def scan(
    root: Path,
    files: Mapping[str, bytes],
    inactive: Mapping[str, Sequence[tuple[int, int]]] | None = None,
    excluded: Sequence[str] = (),
) -> MentionIndex:
    """Scan ``files`` as if the analyzed units read all of them."""
    spans: dict[str, list[SourceSpan]] = {}
    for name, ranges in (inactive or {}).items():
        path = normalized(root / name)
        spans[path] = [SourceSpan(SourcePos(path, start, 1, 1), end) for start, end in ranges]
    files_read = {normalized(root / name) for name in files}
    return scan_text_mentions(source_set(root, files, excluded), spans, files_read)


def scan_configuration(
    root: Path,
    files: Mapping[str, bytes],
    *,
    other_configurations: Sequence[str] = (),
    read: Sequence[str] | None = None,
) -> MentionIndex:
    """Scan ``files``; the analyzed units read ``read``, by default all of them."""
    sources = source_set(root, files, other_configurations=other_configurations)
    files_read = {normalized(root / name) for name in (files if read is None else read)}
    return scan_text_mentions(sources, {}, files_read)


def lines(found: Sequence[Mention]) -> list[tuple[MentionKind, int, int]]:
    return sorted((item.kind, item.pos.line, item.pos.column) for item in found)


def range_of(raw: bytes, text: bytes) -> tuple[int, int]:
    start = raw.index(text)
    return start, start + len(text)


def test_assembly_names_count_with_and_without_their_underscore(tmp_path: Path) -> None:
    raw = b"    .global _counter\n    MOVW DP,#_counter ; _ghost\n* _star\n    .data\n"

    index = scan(tmp_path, {"isr.asm": raw})

    expected = [(MentionKind.ASM, 1, 13), (MentionKind.ASM, 2, 14)]
    assert lines(index.mentions("counter")) == expected
    assert lines(index.mentions("_counter")) == expected
    assert index.mentions("ghost") == ()
    assert index.mentions("star") == ()
    assert index.mentions("data") == ()


@pytest.mark.parametrize(
    "raw",
    [
        b'void f(void) { asm(" MOVL XAR6,#inpdata "); }\n',
        b'void f(void) { __asm(" MOVL XAR6,#_inpdata"); }\n',
        b'void f(void) { __asm__ volatile (" NOP\\n"\n  " MOVL XAR6,#inpdata"); }\n',
    ],
)
def test_inline_assembly_in_c_names_symbols(tmp_path: Path, raw: bytes) -> None:
    index = scan(tmp_path, {"main.c": raw})

    assert [item.kind for item in index.mentions("inpdata")] == [MentionKind.ASM]


@pytest.mark.parametrize(
    "raw",
    [
        b'const char *text = " MOVL XAR6,#inpdata";\n',
        b'// asm(" MOVL XAR6,#inpdata");\n',
        b'void f(void) { asm(" .global n\\ninpdata_x"); }\n',
    ],
)
def test_other_strings_and_escapes_are_no_inline_assembly(tmp_path: Path, raw: bytes) -> None:
    index = scan(tmp_path, {"main.c": raw})

    assert (index.mentions("inpdata"), index.mentions("ninpdata_x")) == ((), ())


def test_numbers_in_assembly_are_not_names(tmp_path: Path) -> None:
    index = scan(tmp_path, {"boot.asm": b"    MOV AL,#0x5000\n    MOV AH,#7FFFh\n"})

    assert index.mentions("x5000") == ()
    assert index.mentions("h") == ()


def test_linker_command_names_outside_comments_and_strings(tmp_path: Path) -> None:
    raw = b'-e _c_int00\n/* _hidden */\n-l "rts_name.lib"\nRamfuncsLoadStart = .;\n'

    index = scan(tmp_path, {"link.cmd": raw})

    assert lines(index.mentions("c_int00")) == [(MentionKind.LINKER_CMD, 1, 4)]
    assert lines(index.mentions("RamfuncsLoadStart")) == [(MentionKind.LINKER_CMD, 4, 1)]
    assert index.mentions("hidden") == ()
    assert index.mentions("rts_name") == ()


def test_pragmas_name_their_target_symbol(tmp_path: Path) -> None:
    raw = (
        b'#pragma DATA_SECTION(buffer, "ramgs0")\n'
        b"  #  pragma RETAIN ( isr_table )\n"
        b'#pragma CODE_SECTION(fast, ".TI.ramfunc")\n'
        b'#pragma DATA_SECTION("sec")\n'
        b"// #pragma RETAIN(commented)\n"
    )

    index = scan(tmp_path, {"main.c": raw})

    found = [
        (item.name, item.pragma, item.pos.line)
        for name in ("buffer", "isr_table", "fast", "commented", "sec")
        for item in index.mentions(name, {MentionKind.PRAGMA})
    ]
    assert found == [
        ("buffer", "DATA_SECTION", 1),
        ("isr_table", "RETAIN", 2),
        ("fast", "CODE_SECTION", 3),
    ]


def test_conditional_directives_mention_their_macros(tmp_path: Path) -> None:
    raw = (
        b"#ifdef DEBUG\n"
        b"#elif defined(OTHER) && LEVEL > 2 // VALUE_IN_COMMENT\n"
        b"#endif\n"
        b"#if VALUE && \\\n    CONTINUED\n#endif\n"
        b"#ifndef GUARD_H\n#endif\n"
        b"#define NOT_A_CONDITION 1\n"
    )

    index = scan(tmp_path, {"config.h": raw})

    names = sorted(
        {name for name in index.names() if index.mentions(name, {MentionKind.PP_DIRECTIVE})}
    )
    assert names == ["CONTINUED", "DEBUG", "GUARD_H", "LEVEL", "OTHER", "VALUE"]


def test_a_condition_continued_over_a_windows_line_end_mentions_its_macros(
    tmp_path: Path,
) -> None:
    index = scan(tmp_path, {"config.h": b"#if VALUE && \\\r\n    CONTINUED\r\n#endif\r\n"})

    assert index.mentions("CONTINUED", {MentionKind.PP_DIRECTIVE}) != ()


def test_names_in_inactive_code_are_inactive_mentions(tmp_path: Path) -> None:
    raw = (
        b"int live;\n"
        b"#ifdef DEBUG\n"
        b"state.counter = debug_value; /* commented */\n"
        b"p ->\n    field = 1;\n"
        b"#endif\n"
    )

    index = scan(tmp_path, {"main.c": raw}, {"main.c": [range_of(raw, raw[10:-7])]})

    (counter,) = index.mentions("counter")
    assert (counter.kind, counter.member_access, counter.pos.line) == (
        MentionKind.INACTIVE,
        True,
        3,
    )
    (field,) = index.mentions("field")
    assert field.member_access
    (value,) = index.mentions("debug_value")
    assert (value.kind, value.member_access) == (MentionKind.INACTIVE, False)
    assert lines(index.mentions("DEBUG")) == [(MentionKind.PP_DIRECTIVE, 2, 8)]
    assert index.mentions("commented") == ()
    assert index.mentions("live") == ()


def test_inactive_pragma_is_an_inactive_mention(tmp_path: Path) -> None:
    raw = b"#if 0\n#pragma RETAIN(old_table)\n#endif\n"

    index = scan(tmp_path, {"main.c": raw}, {"main.c": [range_of(raw, raw[:-1])]})

    assert [item.kind for item in index.mentions("old_table")] == [MentionKind.INACTIVE]


def test_inactive_ranges_of_files_outside_the_source_set_are_scanned(tmp_path: Path) -> None:
    raw = b"#if 0\nint vendor_only;\n#endif\n"
    (tmp_path / "vendor.h").write_bytes(raw)

    index = scan(tmp_path, {}, {"vendor.h": [range_of(raw, raw[:-1])]})

    assert [item.kind for item in index.mentions("vendor_only")] == [MentionKind.INACTIVE]


def test_bytes_of_any_encoding_are_skipped_without_decoding(tmp_path: Path) -> None:
    raw = (
        b"/* saya\xe7 de\xf0eri */\n"
        b'const char *text = "\xc3\xa7ok";\n'
        b"#pragma RETAIN(after_comments)\n"
        b"char quote = '\"';\n"
        b"#pragma RETAIN(after_quote)\n"
    )

    index = scan(tmp_path, {"main.c": raw})

    assert lines(index.mentions("after_comments")) == [(MentionKind.PRAGMA, 3, 16)]
    assert lines(index.mentions("after_quote")) == [(MentionKind.PRAGMA, 5, 16)]


def test_unterminated_comment_hides_the_rest_of_the_file(tmp_path: Path) -> None:
    index = scan(tmp_path, {"main.c": b"/* open\n#pragma RETAIN(hidden)\n"})

    assert index.mentions("hidden") == ()


def test_excluded_files_are_not_scanned(tmp_path: Path) -> None:
    index = scan(tmp_path, {"old.asm": b"    .global _legacy\n"}, excluded=["old.asm"])

    assert index.mentions("legacy") == ()


def test_inactive_ranges_of_excluded_files_are_not_scanned(tmp_path: Path) -> None:
    raw = b"#if 0\nint g_debug_flag;\n#endif\n"
    (tmp_path / "old.h").write_bytes(raw)

    index = scan(tmp_path, {}, {"old.h": [range_of(raw, raw[:-1])]}, excluded=["old.h"])

    assert index.mentions("g_debug_flag") == ()


def test_mentions_record_normalized_paths(tmp_path: Path) -> None:
    index = scan(tmp_path, {"link.cmd": b"entry\n"})

    (mention,) = index.mentions("entry")
    assert mention.pos.path == normalized(tmp_path / "link.cmd")
    assert mention.pos.offset == 0


def test_overlapping_inactive_ranges_mention_a_name_once(tmp_path: Path) -> None:
    raw = b"#if A\n#if B\nint shared_name;\n#endif\n#endif\n"
    outer, inner = range_of(raw, raw[:-1]), range_of(raw, b"#if B\nint shared_name;\n#endif")

    index = scan(tmp_path, {"main.c": raw}, {"main.c": [inner, outer]})

    assert [item.kind for item in index.mentions("shared_name")] == [MentionKind.INACTIVE]


@pytest.mark.parametrize("name", ["main.c", "boot.asm"])
def test_a_file_that_disappears_is_named_in_the_error(tmp_path: Path, name: str) -> None:
    sources = source_set(tmp_path, {name: b"int x;\n"})
    (tmp_path / name).unlink()

    with pytest.raises(SourceReadError, match=name.replace(".", r"\.")):
        scan_text_mentions(sources, {}, ())


ONLY_IN_FLASH = b"""\
#pragma RETAIN(kept)
int f(void) { return counter + p->field; }
#if LEVEL
#endif
void g(void) { asm(" MOVL XAR4,#_isrCount"); }
"""


def test_a_file_that_only_other_configurations_build_is_inactive_code(tmp_path: Path) -> None:
    index = scan_configuration(
        tmp_path, {"flash.c": ONLY_IN_FLASH}, other_configurations=["flash.c"]
    )

    assert lines(index.mentions("counter")) == [(MentionKind.INACTIVE, 2, 22)]
    assert [item.member_access for item in index.mentions("field")] == [True]
    assert lines(index.mentions("kept")) == [(MentionKind.INACTIVE, 1, 16)]
    assert lines(index.mentions("LEVEL")) == [(MentionKind.PP_DIRECTIVE, 3, 5)]


def test_inline_assembly_of_such_a_file_is_inactive_code_too(tmp_path: Path) -> None:
    index = scan_configuration(
        tmp_path, {"flash.c": ONLY_IN_FLASH}, other_configurations=["flash.c"]
    )

    expected = [(MentionKind.INACTIVE, 5, 33)]
    assert lines(index.mentions("isrCount")) == expected
    assert lines(index.mentions("_isrCount")) == expected


TRACE_FILES = {
    "main.c": b'#include "board.h"\n#ifdef DEBUG\n#include "trace.h"\n#endif\n',
    "board.h": b"extern int boardReady;\n",
    "trace.h": b"static inline int traceMask(void) { return gTraceMask; }\n",
    "orphan.h": b"static inline int orphan(void) { return orphanUse; }\n",
}


def test_an_included_header_that_no_unit_read_is_inactive_code(tmp_path: Path) -> None:
    index = scan_configuration(tmp_path, TRACE_FILES, read=["main.c", "board.h"])

    assert lines(index.mentions("gTraceMask")) == [(MentionKind.INACTIVE, 1, 44)]
    assert index.mentions("boardReady") == ()


def test_a_header_that_nothing_includes_stays_unscanned(tmp_path: Path) -> None:
    index = scan_configuration(tmp_path, TRACE_FILES, read=["main.c", "board.h"])

    assert index.mentions("orphanUse") == ()
