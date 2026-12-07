"""Find the source files of each project and the translation units to compile."""

import os
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePath

from zeroref.config.schema import BuildConfiguration, ProjectConfig, WorkspaceConfig
from zeroref.globs import Glob, compile_glob, is_absolute_pattern, split_static_prefix
from zeroref.model import Core, FileKind, FileRole

_KIND_BY_SUFFIX = {
    ".c": FileKind.C_SOURCE,
    ".h": FileKind.HEADER,
    ".cla": FileKind.CLA_SOURCE,
    ".asm": FileKind.ASM,
    ".s": FileKind.ASM,
    ".cmd": FileKind.LINKER_CMD,
}
_COMPILED_KINDS = frozenset({FileKind.C_SOURCE, FileKind.CLA_SOURCE})
# SysConfig output is generated source that is part of every build.
_SYSCONFIG_DIRECTORY = "syscfg"
_DOUBLE_STAR = "**"

DirectoryFilter = Callable[[Path], bool]


def file_kind(path: PurePath) -> FileKind | None:
    """The kind of a file by its extension, or ``None`` if ZeroRef does not read it."""
    return _KIND_BY_SUFFIX.get(path.suffix.lower())


@dataclass(frozen=True, slots=True)
class SourceFile:
    path: Path
    project: str
    role: FileRole
    kind: FileKind


@dataclass(frozen=True, slots=True)
class CompileJob:
    project: str
    configuration: BuildConfiguration
    main_file: Path
    core: Core


@dataclass(frozen=True, slots=True)
class FileClassifier:
    """Assigns a role to any path, including headers found only while parsing."""

    root: Path
    exclude: tuple[Glob, ...]
    vendor: tuple[Glob, ...]
    public_api: tuple[Glob, ...]
    build_directories: tuple[Path, ...]

    def is_excluded(self, path: Path) -> bool:
        return _matches_path(self.exclude, path, self.root)

    def role_of(self, path: Path) -> FileRole:
        if self.is_excluded(path):
            return FileRole.EXCLUDED
        # Files outside the workspace are never reported or modified.
        if not path.is_relative_to(self.root) or _matches_path(self.vendor, path, self.root):
            return FileRole.VENDOR
        if any(path.is_relative_to(directory) for directory in self.build_directories):
            return FileRole.GENERATED
        if _matches_path(self.public_api, path, self.root):
            return FileRole.PUBLIC_API
        return FileRole.PROJECT


@dataclass(frozen=True, slots=True)
class SourceSet:
    files: tuple[SourceFile, ...]
    jobs: tuple[CompileJob, ...]
    classifier: FileClassifier
    # (project, pattern) for wildcard-free source patterns that name no existing file.
    missing_sources: tuple[tuple[str, str], ...] = ()
    # Sources that only build configurations other than the analyzed ones compile.
    other_configuration_files: tuple[Path, ...] = ()

    def role_of(self, path: Path) -> FileRole:
        return self.classifier.role_of(path)


def discover_sources(config: WorkspaceConfig) -> SourceSet:
    classifier = FileClassifier(
        root=config.root,
        exclude=_compile_all(config.exclude),
        vendor=_compile_all(config.vendor),
        public_api=_compile_all(config.public_api),
        build_directories=tuple(
            project.root / configuration.name
            for project in config.projects
            for configuration in project.configurations
        ),
    )
    files: list[SourceFile] = []
    jobs: list[CompileJob] = []
    missing: list[tuple[str, str]] = []
    others: list[Path] = []
    for project in config.projects:
        project_files, walked_paths = _project_files(project, classifier)
        files.extend(project_files)
        project_jobs, project_others = _project_jobs(project, project_files, walked_paths)
        jobs.extend(project_jobs)
        others.extend(project_others)
        missing.extend((project.name, pattern) for pattern in _missing_literal_sources(project))
    compiled = {job.main_file for job in jobs}
    unbuilt = tuple(dict.fromkeys(path for path in others if path not in compiled))
    return SourceSet(tuple(files), tuple(jobs), classifier, tuple(missing), unbuilt)


def _project_files(
    project: ProjectConfig, classifier: FileClassifier
) -> tuple[list[SourceFile], dict[Path, Path]]:
    """Return the project's files and, for each, the path it was reached through.

    Files are identified by their real path. Exclude patterns are also checked
    against the walked path, which differs when the file is reached through a link.
    """
    exclude = _compile_all(project.exclude)
    candidates = _candidate_paths(project)
    files: list[SourceFile] = []
    walked_paths: dict[Path, Path] = {}
    for path in sorted(candidates, key=_sort_key):
        walked = candidates[path]
        kind = file_kind(path)
        if kind is None or _is_excluded(exclude, path, walked, project.root):
            continue
        role = classifier.role_of(path)
        if role is FileRole.EXCLUDED or classifier.is_excluded(walked):
            continue
        files.append(SourceFile(path, project.name, role, kind))
        walked_paths[path] = walked
    return files, walked_paths


def _project_jobs(
    project: ProjectConfig, files: Sequence[SourceFile], walked_paths: Mapping[Path, Path]
) -> tuple[list[CompileJob], list[Path]]:
    """The jobs of the analyzed configuration, and the sources only other ones compile."""
    configuration = project.analyzed_configuration
    build_directory = project.root / configuration.name
    other_configurations = [
        item for item in project.configurations if item.name != configuration.name
    ]
    others = [_compile_all(item.exclude) for item in other_configurations]
    other_build_directories = [project.root / item.name for item in other_configurations]
    exclude = _compile_all(configuration.exclude)
    jobs: list[CompileJob] = []
    unbuilt: list[Path] = []
    for file in files:
        if file.kind not in _COMPILED_KINDS:
            continue
        if file.role is FileRole.GENERATED and not file.path.is_relative_to(build_directory):
            if any(file.path.is_relative_to(other) for other in other_build_directories):
                unbuilt.append(file.path)
            continue
        walked = walked_paths[file.path]
        if not _is_excluded(exclude, file.path, walked, project.root):
            core = Core.CLA if file.kind is FileKind.CLA_SOURCE else configuration.core
            jobs.append(CompileJob(project.name, configuration, file.path, core))
        elif any(not _is_excluded(other, file.path, walked, project.root) for other in others):
            unbuilt.append(file.path)
    return jobs, unbuilt


def _missing_literal_sources(project: ProjectConfig) -> Iterator[str]:
    for pattern in project.sources:
        literal, rest = split_static_prefix(pattern)
        if rest:
            continue
        path = Path(literal) if is_absolute_pattern(pattern) else project.root / literal
        if not path.is_file():
            yield pattern


def _candidate_paths(project: ProjectConfig) -> dict[Path, Path]:
    """Map the real path of every matching file to the path it was found at."""
    build_names = {configuration.name.casefold() for configuration in project.configurations}

    def skip_build_output(directory: Path) -> bool:
        return directory.parent == project.root and directory.name.casefold() in build_names

    found: list[Path] = []
    relative = [
        compile_glob(pattern) for pattern in project.sources if not is_absolute_pattern(pattern)
    ]
    if relative:
        found.extend(
            path
            for path in walk_files(project.root, None, skip_build_output)
            if _matches_any(relative, path.relative_to(project.root).as_posix())
        )
    for pattern in project.sources:
        if is_absolute_pattern(pattern):
            found.extend(_absolute_matches(pattern, skip_build_output))
    for configuration in project.configurations:
        sysconfig_output = project.root / configuration.name / _SYSCONFIG_DIRECTORY
        found.extend(walk_files(sysconfig_output, None, lambda _directory: False))
    candidates: dict[Path, Path] = {}
    for path in found:
        candidates.setdefault(path.resolve(), path)
    return candidates


def _absolute_matches(pattern: str, skip: DirectoryFilter) -> Iterator[Path]:
    base_text, rest = split_static_prefix(pattern)
    base = Path(base_text)
    if not rest:
        if base.is_file():
            yield base
        return
    glob = compile_glob(pattern)
    rest_segments = rest.split("/")
    max_depth = None if _DOUBLE_STAR in rest_segments else len(rest_segments) - 1
    for path in walk_files(base, max_depth, skip):
        if glob.matches(path.as_posix()):
            yield path


def walk_files(directory: Path, max_depth: int | None, skip: DirectoryFilter) -> Iterator[Path]:
    """Yield files below ``directory`` in sorted order.

    Hidden directories are skipped. Directory links are followed, but every
    real directory is visited once, so a link cycle cannot loop forever.
    """
    visited: set[Path] = set()
    for current, directory_names, file_names in os.walk(directory, followlinks=True):
        current_path = Path(current)
        real_path = current_path.resolve()
        if real_path in visited:
            directory_names.clear()
            continue
        visited.add(real_path)
        depth = len(current_path.relative_to(directory).parts)
        if max_depth is not None and depth >= max_depth:
            directory_names.clear()
        else:
            directory_names[:] = sorted(
                name
                for name in directory_names
                if not name.startswith(".") and not skip(current_path / name)
            )
        for name in sorted(file_names):
            yield current_path / name


def _is_excluded(globs: Sequence[Glob], path: Path, walked: Path, project_root: Path) -> bool:
    return _matches_path(globs, path, project_root) or _matches_path(globs, walked, project_root)


def _matches_path(globs: Iterable[Glob], path: Path, base: Path) -> bool:
    """Match absolute patterns against the absolute path, others against the path below ``base``.

    A file outside ``base`` is matched by its absolute path, so a relative pattern
    like ``**/driverlib/**`` also covers an SDK installed elsewhere.
    """
    absolute = path.as_posix()
    relative = path.relative_to(base).as_posix() if path.is_relative_to(base) else absolute
    return any(
        glob.matches(absolute if is_absolute_pattern(glob.pattern) else relative) for glob in globs
    )


def _matches_any(globs: Iterable[Glob], text: str) -> bool:
    return any(glob.matches(text) for glob in globs)


def _compile_all(patterns: Iterable[str]) -> tuple[Glob, ...]:
    return tuple(compile_glob(pattern) for pattern in patterns)


def _sort_key(path: Path) -> str:
    return os.path.normcase(str(path))
