"""Clang arguments and in-memory source overlays that let libclang read TI C2000 code."""

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path

from clang.cindex import Index, TranslationUnit

from zeroref.config.schema import BuildConfiguration
from zeroref.frontend.clang_session import parse_translation_unit
from zeroref.model import Core

INCLUDE_DIR = Path(__file__).resolve().parent / "include"
STD_INCLUDE_DIR = INCLUDE_DIR / "std"
PRELUDE = INCLUDE_DIR / "zeroref_ti_prelude.h"

ISR_ANNOTATION = "zeroref_interrupt"
_ISR_ATTRIBUTE = f'__attribute__((annotate("{ISR_ANNOTATION}")))'

# Targets whose type widths match the core: msp430 has the 16-bit int and 32-bit
# long of the C28x, i386 the 32-bit int of the CLA.
DEFAULT_TARGETS: Mapping[Core, str] = {
    Core.C28X: "msp430-none-elf",
    Core.CLA: "i386-unknown-none-elf",
    Core.CM: "thumbv7em-none-eabi",
}

_FREESTANDING_ARGS = ("-ferror-limit=0", "-ffreestanding", "-nostdinc")
# The TI compilers accept these constructs; clang rejects them by default.
_RELAXED_DIAGNOSTICS = (
    "-Wno-implicit-function-declaration",
    "-Wno-implicit-int",
    "-Wno-int-conversion",
    "-Wno-incompatible-function-pointer-types",
    # For example "return 0;" in "void main(void)", which C2000Ware examples contain.
    "-Wno-error=return-type",
)

# C28x compiler 22.6.1.LTS, which CCS 12 ships. Sources compare the version only
# with much older releases.
_TI_COMPILER_VERSION = 22_006_001
_KEYWORD_MACROS = (
    f"__TI_COMPILER_VERSION__={_TI_COMPILER_VERSION}",
    f"interrupt={_ISR_ATTRIBUTE}",
    f"__interrupt={_ISR_ATTRIBUTE}",
    "cregister=",
    "__cregister=",
)
_EABI_MACRO = "__TI_EABI__"
_C28X_MACROS = ("__TMS320C2000__", "__TMS320C28XX__", "_TMS320C28X", "__LARGE_MODEL__")
_CLA_MACRO = "__TMS320C28XX_CLA__"
_CM_MACROS = ("__TI_ARM__", "__TI_ARM_V7M4__", "__little_endian__")
_UNIT_MACRO_PREFIX = "__TMS320C28XX_"
_TMU_MACRO = "__TMS320C28XX_TMU__"
_IDIV_MACRO = "__TMS320C28XX_IDIV__"
_FPU_MACROS = {
    "fpu32": ("__TMS320C28XX_FPU32__",),
    "fpu64": ("__TMS320C28XX_FPU32__", "__TMS320C28XX_FPU64__"),
}

_ABI_OPTION = "abi"
_COFF_ABI = "coffabi"
_FLOAT_OPTION = "float_support"
_CLA_OPTION = "cla_support"
_TMU_OPTION = "tmu_support"
_VCU_OPTION = "vcu_support"
_IDIV_OPTION = "idiv_support"
_UNSUPPORTED = "none"

_ATTRIBUTE_LIST_START = re.compile(rb"__attribute__\s*\(\(")
_IDENTIFIER = re.compile(rb"[A-Za-z_][A-Za-z0-9_]*")
_STRING_LITERAL = re.compile(rb'"(?:[^"\\]|\\.)*"', re.DOTALL)
_ARGUMENTS_FOLLOW = re.compile(rb"\s*\(")
_OPEN, _CLOSE, _QUOTE = b"(", b")", b'"'
_ISR_ATTRIBUTE_NAME = b"interrupt"
# Same length as "interrupt" so that every byte offset stays valid; the prelude
# turns both names into the ISR annotation.
_ISR_RENAME = b"zrisrattr"
_ISR_RENAME_WITH_ARGUMENTS = b"zrisrargs"


def compat_args(core: Core, configuration: BuildConfiguration) -> list[str]:
    """Clang arguments that read ``core`` sources the way the TI compiler does."""
    # A target set for the configuration's core does not fit the CLA sources that
    # a C28x configuration also compiles.
    target = DEFAULT_TARGETS[core]
    if core == configuration.core and configuration.target:
        target = configuration.target
    return [
        "-x",
        "c",
        f"-std={configuration.std}",
        *_FREESTANDING_ARGS,
        "-isystem",
        str(STD_INCLUDE_DIR),
        "-include",
        str(PRELUDE),
        f"--target={target}",
        *_RELAXED_DIAGNOSTICS,
        *(f"-D{macro}" for macro in _predefined_macros(core, configuration.compiler_options)),
        *(f"-D{define}" for define in configuration.defines),
        *(f"-I{directory}" for directory in configuration.include_dirs),
        *configuration.extra_args,
    ]


def _predefined_macros(core: Core, compiler_options: Iterable[str]) -> list[str]:
    options = _option_values(compiler_options)
    macros = list(_KEYWORD_MACROS)
    if options.get(_ABI_OPTION) != _COFF_ABI:
        macros.append(_EABI_MACRO)
    if core is Core.CM:
        return [*macros, *_CM_MACROS]
    if core is Core.CLA:
        # The CLA level macros exist only while compiling CLA sources.
        macros.append(_CLA_MACRO)
        if level := options.get(_CLA_OPTION):
            macros.append(_unit_macro(level))
        return macros
    macros.extend(_C28X_MACROS)
    macros.extend(_FPU_MACROS.get(options.get(_FLOAT_OPTION, ""), ()))
    if tmu := options.get(_TMU_OPTION):
        macros.extend((_TMU_MACRO, _unit_macro(tmu)))
    if vcu := options.get(_VCU_OPTION):
        macros.append(_unit_macro(vcu))
    if options.get(_IDIV_OPTION):
        macros.append(_IDIV_MACRO)
    return macros


def _option_values(compiler_options: Iterable[str]) -> dict[str, str]:
    """Map ``--name=value`` options to their lower-case value, leaving out unsupported units."""
    values: dict[str, str] = {}
    for option in compiler_options:
        name, _, value = option.removeprefix("--").partition("=")
        value = value.lower()
        if value != _UNSUPPORTED:
            values[name.lower()] = value
    return values


def _unit_macro(unit: str) -> str:
    return f"{_UNIT_MACRO_PREFIX}{unit.upper()}__"


def attribute_form_overlay(raw: bytes) -> bytes | None:
    """Rename attribute-form ISRs in place; ``None`` when ``raw`` has none.

    ``interrupt`` inside ``__attribute__((...))`` cannot be rewritten by a macro,
    because the ``interrupt`` keyword already is one.
    """
    renames = [
        rename
        for start in _ATTRIBUTE_LIST_START.finditer(raw)
        for rename in _isr_renames(raw, start.end())
    ]
    if not renames:
        return None
    overlay = bytearray(raw)
    for offset, name in renames:
        overlay[offset : offset + len(name)] = name
    return bytes(overlay)


def _isr_renames(raw: bytes, position: int) -> Iterator[tuple[int, bytes]]:
    """Yield ``(offset, new name)`` for each ``interrupt`` in the attribute list at ``position``."""
    depth = 0
    while position < len(raw):
        current = raw[position : position + 1]
        if current == _QUOTE:
            literal = _STRING_LITERAL.match(raw, position)
            if literal is None:
                return
            position = literal.end()
            continue
        if current == _OPEN:
            depth += 1
        elif current == _CLOSE:
            if depth == 0:
                return
            depth -= 1
        elif depth == 0 and (identifier := _IDENTIFIER.match(raw, position)):
            if identifier.group() == _ISR_ATTRIBUTE_NAME:
                has_arguments = _ARGUMENTS_FOLLOW.match(raw, identifier.end()) is not None
                yield position, _ISR_RENAME_WITH_ARGUMENTS if has_arguments else _ISR_RENAME
            position = identifier.end()
            continue
        position += 1


class OverlayCache:
    """Remembers, per worker process, which files need an attribute-form ISR overlay."""

    def __init__(self) -> None:
        self._overlays: dict[Path, bytes | None] = {}

    def overlay_for(self, path: Path) -> bytes | None:
        if path not in self._overlays:
            self._overlays[path] = attribute_form_overlay(path.read_bytes())
        return self._overlays[path]


def parse_with_overlay(
    index: Index, main_file: Path, args: Sequence[str], overlays: OverlayCache
) -> TranslationUnit:
    """Parse ``main_file``; parse it again with overlays if it includes attribute-form ISRs.

    Overlays live in memory only, so the files on disk never change.
    """
    tu = parse_translation_unit(index, main_file, args)
    included = {Path(inclusion.include.name) for inclusion in tu.get_includes()}
    unsaved = {
        path: overlay
        for path in sorted({main_file, *included})
        if (overlay := overlays.overlay_for(path)) is not None
    }
    if not unsaved:
        return tu
    return parse_translation_unit(index, main_file, args, unsaved)
