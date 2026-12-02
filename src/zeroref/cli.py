"""Command-line interface."""

import argparse
import sys
from collections.abc import Sequence
from typing import NoReturn

from zeroref import __version__

PROGRAM_NAME = "zeroref"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROGRAM_NAME,
        description="Find and remove unused and write-only symbols in TI C2000 C code.",
    )
    parser.add_argument("--version", action="version", version=f"{PROGRAM_NAME} {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0


def entry() -> NoReturn:
    sys.exit(main())
