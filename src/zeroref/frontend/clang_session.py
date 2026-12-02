"""Creation of libclang indexes and translation units."""

from collections.abc import Mapping, Sequence
from pathlib import Path

from clang.cindex import Index, TranslationUnit

# CXTranslationUnit_KeepGoing: keep building the AST after fatal errors such as a
# missing include. The Python bindings do not expose this flag.
_PARSE_KEEP_GOING = 0x200

PARSE_OPTIONS = TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD | _PARSE_KEEP_GOING


def create_index() -> Index:
    return Index.create()


def parse_translation_unit(
    index: Index,
    main_file: Path,
    args: Sequence[str],
    unsaved: Mapping[Path, bytes] | None = None,
) -> TranslationUnit:
    """Parse ``main_file``; files listed in ``unsaved`` are read from memory instead of disk."""
    overlay = unsaved or {}
    if main_file not in overlay and not main_file.is_file():
        raise FileNotFoundError(f"source file not found: {main_file}")
    return index.parse(
        str(main_file),
        args=list(args),
        unsaved_files=[(str(path), content) for path, content in overlay.items()],
        options=PARSE_OPTIONS,
    )
