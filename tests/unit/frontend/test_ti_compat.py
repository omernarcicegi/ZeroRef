from pathlib import Path

import pytest

from zeroref.config.schema import BuildConfiguration
from zeroref.frontend.ti_compat import (
    PRELUDE,
    STD_INCLUDE_DIR,
    attribute_form_overlay,
    compat_args,
)
from zeroref.model import Core

ISR_ATTRIBUTE = '__attribute__((annotate("zeroref_interrupt")))'
C28X_MACROS = {"__TMS320C2000__", "__TMS320C28XX__", "_TMS320C28X", "__LARGE_MODEL__"}
CM_MACROS = {"__TI_ARM__", "__TI_ARM_V7M4__", "__little_endian__"}


def configuration(core: Core = Core.C28X, **fields: object) -> BuildConfiguration:
    return BuildConfiguration.model_validate({"name": "CPU1_RAM", "core": core, **fields})


def macros(args: list[str]) -> dict[str, str | None]:
    """Macros defined by ``-D`` arguments, mapped to their value (None when there is none)."""
    defined: dict[str, str | None] = {}
    for arg in args:
        if arg.startswith("-D"):
            name, separator, value = arg.removeprefix("-D").partition("=")
            defined[name] = value if separator else None
    return defined


def macro_names(core: Core, *options: str) -> set[str]:
    return set(macros(compat_args(core, configuration(compiler_options=options))))


def option_after(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]


@pytest.mark.parametrize(
    ("core", "target"),
    [
        (Core.C28X, "msp430-none-elf"),
        (Core.CLA, "i386-unknown-none-elf"),
        (Core.CM, "thumbv7em-none-eabi"),
    ],
)
def test_each_core_parses_for_a_target_with_matching_type_widths(core: Core, target: str) -> None:
    args = compat_args(core, configuration(core))

    assert f"--target={target}" in args


def test_configured_target_replaces_the_default() -> None:
    args = compat_args(Core.C28X, configuration(target="x86_64-unknown-none-elf"))

    assert [arg for arg in args if arg.startswith("--target=")] == [
        "--target=x86_64-unknown-none-elf"
    ]


def test_configured_target_does_not_apply_to_cla_files_of_a_c28x_configuration() -> None:
    args = compat_args(Core.CLA, configuration(Core.C28X, target="x86_64-unknown-none-elf"))

    assert "--target=i386-unknown-none-elf" in args


def test_sources_are_parsed_as_freestanding_c_with_packaged_headers() -> None:
    args = compat_args(Core.C28X, configuration())

    assert args[:2] == ["-x", "c"]
    assert {"-ffreestanding", "-nostdinc", "-ferror-limit=0"} <= set(args)
    assert option_after(args, "-isystem") == str(STD_INCLUDE_DIR)
    assert option_after(args, "-include") == str(PRELUDE)


def test_packaged_headers_exist() -> None:
    assert PRELUDE.is_file()
    assert (STD_INCLUDE_DIR / "stdint.h").is_file()


def test_language_standard_comes_from_the_configuration() -> None:
    assert "-std=gnu99" in compat_args(Core.C28X, configuration())
    assert "-std=c11" in compat_args(Core.C28X, configuration(std="c11"))


def test_errors_that_the_ti_compilers_accept_are_relaxed() -> None:
    args = compat_args(Core.C28X, configuration())

    assert {
        "-Wno-implicit-function-declaration",
        "-Wno-implicit-int",
        "-Wno-int-conversion",
        "-Wno-incompatible-function-pointer-types",
        "-Wno-error=return-type",
    } <= set(args)


@pytest.mark.parametrize("core", list(Core))
def test_ti_keywords_are_defined_for_every_core(core: Core) -> None:
    defined = macros(compat_args(core, configuration(core)))

    assert defined["interrupt"] == ISR_ATTRIBUTE
    assert defined["__interrupt"] == ISR_ATTRIBUTE
    assert defined["cregister"] == ""
    assert defined["__cregister"] == ""
    assert defined["__TI_COMPILER_VERSION__"] == "22006001"


@pytest.mark.parametrize("core", list(Core))
def test_eabi_is_the_default_abi(core: Core) -> None:
    assert "__TI_EABI__" in macro_names(core)
    assert "__TI_EABI__" in macro_names(core, "--abi=eabi")


def test_coff_abi_does_not_define_the_eabi_macro() -> None:
    assert "__TI_EABI__" not in macro_names(Core.C28X, "--abi=coffabi")


def test_c28x_defines_the_c28x_macros_only() -> None:
    names = macro_names(Core.C28X)

    assert names >= C28X_MACROS
    assert not names & CM_MACROS
    assert not any("CLA" in name or "FPU" in name or "TMU" in name for name in names)


@pytest.mark.parametrize(
    ("option", "expected"),
    [
        ("--float_support=fpu32", {"__TMS320C28XX_FPU32__"}),
        ("--float_support=fpu64", {"__TMS320C28XX_FPU32__", "__TMS320C28XX_FPU64__"}),
        ("--float_support=FPU64", {"__TMS320C28XX_FPU32__", "__TMS320C28XX_FPU64__"}),
        ("--float_support=none", set()),
        ("--tmu_support=tmu0", {"__TMS320C28XX_TMU__", "__TMS320C28XX_TMU0__"}),
        ("--tmu_support=tmu1", {"__TMS320C28XX_TMU__", "__TMS320C28XX_TMU1__"}),
        ("--vcu_support=vcu2", {"__TMS320C28XX_VCU2__"}),
        ("--vcu_support=vcrc", {"__TMS320C28XX_VCRC__"}),
        ("--idiv_support=idiv0", {"__TMS320C28XX_IDIV__"}),
        ("--idiv_support=none", set()),
        ("--cla_support=cla2", set()),
        ("--silicon_version=28", set()),
    ],
)
def test_c28x_architecture_options_define_their_macros(option: str, expected: set[str]) -> None:
    baseline = macro_names(Core.C28X)

    assert macro_names(Core.C28X, option) - baseline == expected


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ((), {"__TMS320C28XX_CLA__"}),
        (("--cla_support=cla1",), {"__TMS320C28XX_CLA__", "__TMS320C28XX_CLA1__"}),
        (("--cla_support=cla2",), {"__TMS320C28XX_CLA__", "__TMS320C28XX_CLA2__"}),
    ],
)
def test_cla_defines_the_cla_macros_only(options: tuple[str, ...], expected: set[str]) -> None:
    names = macro_names(Core.CLA, "--float_support=fpu64", "--tmu_support=tmu0", *options)

    assert {name for name in names if name.startswith("__TMS320") or name in CM_MACROS} == (
        expected
    )
    assert "_TMS320C28X" not in names


def test_cm_defines_the_arm_macros_only() -> None:
    names = macro_names(Core.CM, "--silicon_version=7M4", "--little_endian")

    assert names >= CM_MACROS
    assert not any(name.startswith(("__TMS320", "_TMS320")) for name in names)


def test_project_settings_follow_the_compatibility_macros_in_order(tmp_path: Path) -> None:
    include = tmp_path / "include"
    args = compat_args(
        Core.C28X,
        configuration(
            defines=("BOARD=LAUNCHXL", "__TI_EABI__"),
            include_dirs=(include,),
            extra_args=("-Wno-everything", "-UDEBUG"),
        ),
    )

    tail = args[args.index("-D__TMS320C28XX__") :]
    assert tail[-5:] == [
        "-DBOARD=LAUNCHXL",
        "-D__TI_EABI__",
        f"-I{include}",
        "-Wno-everything",
        "-UDEBUG",
    ]


def test_source_without_attribute_form_isr_needs_no_overlay() -> None:
    raw = b"interrupt void isr(void) {}\n__attribute__((aligned(4))) int buffer[2];\n"

    assert attribute_form_overlay(raw) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            b"__attribute__((interrupt)) void task(void);",
            b"__attribute__((zrisrattr)) void task(void);",
        ),
        (
            b'__attribute__((interrupt("background"))) void bg(void);',
            b'__attribute__((zrisrargs("background"))) void bg(void);',
        ),
        (
            b'__attribute__ (( interrupt ("INT") )) void isr(void);',
            b'__attribute__ (( zrisrargs ("INT") )) void isr(void);',
        ),
        (
            b"__attribute__((ramfunc, interrupt)) void task(void);",
            b"__attribute__((ramfunc, zrisrattr)) void task(void);",
        ),
        (
            b"__attribute__((\n    interrupt\n)) void task(void);",
            b"__attribute__((\n    zrisrattr\n)) void task(void);",
        ),
        (
            b'__attribute__((section(")("), interrupt)) void task(void);',
            b'__attribute__((section(")("), zrisrattr)) void task(void);',
        ),
    ],
)
def test_attribute_form_isr_is_renamed_in_place(raw: bytes, expected: bytes) -> None:
    assert attribute_form_overlay(raw) == expected


def test_every_attribute_form_isr_in_a_file_is_renamed() -> None:
    raw = b"__attribute__((interrupt)) void a(void);\n__attribute__((interrupt)) void b(void);\n"

    overlay = attribute_form_overlay(raw)

    assert overlay is not None
    assert overlay.count(b"zrisrattr") == 2
    assert b"interrupt" not in overlay


@pytest.mark.parametrize(
    "raw",
    [
        b"__attribute__((interruptible)) void task(void);",
        b'__attribute__((section("interrupt"))) void task(void);',
        b"__attribute__((annotate(interrupt))) void task(void);",
        b"int interrupt_count; __attribute__((unused)) int interrupt_level;",
        b'__attribute__((section("unterminated',
        b"__attribute__((aligned(4)",
    ],
)
def test_interrupt_outside_an_attribute_name_is_left_alone(raw: bytes) -> None:
    assert attribute_form_overlay(raw) is None


@pytest.mark.parametrize(
    "raw",
    [
        b"__attribute__((interrupt)) void task(void);",
        '/* ölçüm */ __attribute__((interrupt("background"))) void bg(void);'.encode("cp1254"),
    ],
)
def test_overlay_keeps_every_byte_offset(raw: bytes) -> None:
    start = raw.index(b"interrupt")
    end = start + len(b"interrupt")

    overlay = attribute_form_overlay(raw)

    assert overlay is not None
    assert len(overlay) == len(raw)
    assert (overlay[:start], overlay[end:]) == (raw[:start], raw[end:])
