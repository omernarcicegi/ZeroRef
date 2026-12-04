"""Derive a configuration from the C files of a folder that is not a CCS project."""

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from zeroref.config.ccs_import import ImportedConfiguration, ImportedProject, is_ccs_project_file
from zeroref.discovery import file_kind, walk_files
from zeroref.errors import ConfigError
from zeroref.globs import escape_glob
from zeroref.model import Core, FileKind

DEFAULT_CONFIGURATION = "Debug"
# A folder name can be empty only for a file system root.
_FALLBACK_PROJECT_NAME = "project"
_SOURCE_KINDS = frozenset({FileKind.C_SOURCE, FileKind.CLA_SOURCE})
# CCS writes this makefile part into every build output folder, next to generated sources.
_BUILD_OUTPUT_MARKER = "objects.mk"
_EVERYTHING_BELOW = "/**"


@dataclass(slots=True)
class _Scan:
    has_source: bool = False
    header_dirs: set[str] = field(default_factory=set)
    # Header file name, case-folded as on Windows and macOS, to the folders holding it.
    header_names: defaultdict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    build_outputs: list[str] = field(default_factory=list)
    ccs_files: list[str] = field(default_factory=list)


def scan_source_tree(root: Path, core: Core) -> ImportedProject:
    """One project for every C file below ``root``, with each header folder on the include path.

    CCS build output folders are left out. Defines are unknown without a
    build system, so the user adds them.
    """
    if not root.is_dir():
        raise ConfigError(f"folder not found: {root}")
    scan = _scan(root)
    if not scan.has_source:
        raise ConfigError(
            f"no C source file (.c, .cla) in {root}; run init in the folder of your sources"
        )
    configuration = ImportedConfiguration(
        name=_configuration_name(root),
        core=core,
        include_dirs=tuple(sorted(scan.header_dirs)),
        exclude=tuple(escape_glob(folder) + _EVERYTHING_BELOW for folder in scan.build_outputs),
    )
    return ImportedProject(
        name=root.name or _FALLBACK_PROJECT_NAME,
        root=root,
        configurations=(configuration,),
        warnings=_warnings(scan),
    )


def _scan(root: Path) -> _Scan:
    scan = _Scan()

    def skip_build_output(directory: Path) -> bool:
        if not (directory / _BUILD_OUTPUT_MARKER).is_file():
            return False
        scan.build_outputs.append(directory.relative_to(root).as_posix())
        return True

    for path in walk_files(root, None, skip_build_output):
        relative = path.relative_to(root)
        kind = file_kind(path)
        if kind in _SOURCE_KINDS:
            scan.has_source = True
        elif kind is FileKind.HEADER:
            folder = relative.parent.as_posix()
            scan.header_dirs.add(folder)
            scan.header_names[path.name.casefold()].add(folder)
        elif is_ccs_project_file(path):
            scan.ccs_files.append(relative.as_posix())
    scan.build_outputs.sort()
    return scan


def _configuration_name(root: Path) -> str:
    """A name that differs from every top-level folder.

    Discovery treats the top-level folder named like a configuration as its
    build output, so a source folder of that name would be skipped.
    """
    taken = {path.name.casefold() for path in root.iterdir() if path.is_dir()}
    name = DEFAULT_CONFIGURATION
    suffix = 2
    while name.casefold() in taken:
        name = f"{DEFAULT_CONFIGURATION}{suffix}"
        suffix += 1
    return name


def _warnings(scan: _Scan) -> tuple[str, ...]:
    warnings: list[str] = []
    shared = sorted(name for name, folders in scan.header_names.items() if len(folders) > 1)
    if shared:
        warnings.append(
            f"headers with the same name are in more than one include folder "
            f"({', '.join(shared)}); remove the folders your build does not use from include_dirs"
        )
    if scan.ccs_files:
        warnings.append(
            f"found CCS project files ({', '.join(sorted(scan.ccs_files))}); "
            "'zeroref init --from-ccs PATH' reads their defines and include paths"
        )
    return tuple(warnings)
