"""Derive a configuration from the C files of a folder that is not a CCS project."""

from pathlib import Path

from zeroref.config.ccs_import import ImportedConfiguration, ImportedProject, is_ccs_project_file
from zeroref.discovery import file_kind, walk_files
from zeroref.errors import ConfigError
from zeroref.model import Core, FileKind

DEFAULT_CONFIGURATION = "Debug"
# A folder name can be empty only for a file system root.
_FALLBACK_PROJECT_NAME = "project"
_SOURCE_KINDS = frozenset({FileKind.C_SOURCE, FileKind.CLA_SOURCE})


def scan_source_tree(root: Path, core: Core) -> ImportedProject:
    """One project for every C file below ``root``, with each header folder on the include path.

    Defines are unknown without a build system, so the user adds them.
    """
    has_source = False
    header_dirs: set[str] = set()
    ccs_files: list[str] = []
    for path in walk_files(root, None, lambda _directory: False):
        relative = path.relative_to(root)
        kind = file_kind(path)
        if kind in _SOURCE_KINDS:
            has_source = True
        elif kind is FileKind.HEADER:
            header_dirs.add(relative.parent.as_posix())
        elif is_ccs_project_file(path):
            ccs_files.append(relative.as_posix())
    if not has_source:
        raise ConfigError(
            f"no C source file (.c, .cla) in {root}; run init in the folder of your sources"
        )
    configuration = ImportedConfiguration(
        name=DEFAULT_CONFIGURATION, core=core, include_dirs=tuple(sorted(header_dirs))
    )
    return ImportedProject(
        name=root.name or _FALLBACK_PROJECT_NAME,
        root=root,
        configurations=(configuration,),
        warnings=_ccs_warnings(ccs_files),
    )


def _ccs_warnings(ccs_files: list[str]) -> tuple[str, ...]:
    if not ccs_files:
        return ()
    return (
        f"found CCS project files ({', '.join(ccs_files)}); "
        "'zeroref init --from-ccs PATH' reads their defines and include paths",
    )
