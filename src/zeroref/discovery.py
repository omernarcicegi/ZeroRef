"""Find the source files of each project and the translation units to compile."""

import os
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from zeroref.config.schema import BuildConfiguration, ProjectConfig, WorkspaceConfig
from zeroref.globs import Glob, compile_glob, is_absolute_pattern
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
# CCS writes build output to a folder named after the configuration; these two
# names are common leftovers from older or hand-made projects.
_EXTRA_BUILD_DIRECTORY_NAMES = ("Debug", "Release")
# SysConfig output is generated source that is part of every build.
_SYSCONFIG_DIRECTORY = "syscfg"
_GLOB_CHARACTERS = frozenset("*?[")
_DOUBLE_STAR = "**"

DirectoryFilter = Callable[[Path], bool]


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

    def role_of(self, path: Path) -> FileRole:
        inside = path.is_relative_to(self.root)
        text = path.relative_to(self.root).as_posix() if inside else path.as_posix()
        if _matches_any(self.exclude, text):
            return FileRole.EXCLUDED
        # Files outside the workspace are never reported or modified.
        if not inside or _matches_any(self.vendor, text):
            return FileRole.VENDOR
        if any(path.is_relative_to(directory) for directory in self.build_directories):
            return FileRole.GENERATED
        if _matches_any(self.public_api, text):
            return FileRole.PUBLIC_API
        return FileRole.PROJECT


@dataclass(frozen=True, slots=True)
class SourceSet:
    files: tuple[SourceFile, ...]
    jobs: tuple[CompileJob, ...]
    classifier: FileClassifier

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
    for project in config.projects:
        project_files = _project_files(project, classifier)
        files.extend(project_files)
        jobs.extend(_project_jobs(project, project_files))
    return SourceSet(tuple(files), tuple(jobs), classifier)


def _project_files(project: ProjectConfig, classifier: FileClassifier) -> list[SourceFile]:
    exclude = _compile_all(project.exclude)
    files: list[SourceFile] = []
    for path in sorted(_candidate_paths(project), key=_sort_key):
        kind = _KIND_BY_SUFFIX.get(path.suffix.lower())
        if kind is None or _is_excluded(exclude, path, project.root):
            continue
        role = classifier.role_of(path)
        if role is not FileRole.EXCLUDED:
            files.append(SourceFile(path, project.name, role, kind))
    return files


def _project_jobs(project: ProjectConfig, files: Sequence[SourceFile]) -> list[CompileJob]:
    jobs: list[CompileJob] = []
    for configuration in project.configurations:
        exclude = _compile_all(configuration.exclude)
        build_directory = project.root / configuration.name
        for file in files:
            if file.kind not in _COMPILED_KINDS:
                continue
            if file.role is FileRole.GENERATED and not file.path.is_relative_to(build_directory):
                continue
            if _is_excluded(exclude, file.path, project.root):
                continue
            core = Core.CLA if file.kind is FileKind.CLA_SOURCE else configuration.core
            jobs.append(CompileJob(project.name, configuration, file.path, core))
    return jobs


def _candidate_paths(project: ProjectConfig) -> set[Path]:
    build_names = {configuration.name.casefold() for configuration in project.configurations}
    skipped_names = build_names | {name.casefold() for name in _EXTRA_BUILD_DIRECTORY_NAMES}

    def skip_build_output(directory: Path) -> bool:
        return directory.parent == project.root and directory.name.casefold() in skipped_names

    candidates: set[Path] = set()
    relative = [
        compile_glob(pattern) for pattern in project.sources if not is_absolute_pattern(pattern)
    ]
    if relative:
        for path in _walk(project.root, None, skip_build_output):
            if _matches_any(relative, path.relative_to(project.root).as_posix()):
                candidates.add(path.resolve())
    for pattern in project.sources:
        if is_absolute_pattern(pattern):
            candidates.update(_absolute_matches(pattern, skip_build_output))
    for configuration in project.configurations:
        sysconfig_output = project.root / configuration.name / _SYSCONFIG_DIRECTORY
        candidates.update(
            path.resolve() for path in _walk(sysconfig_output, None, lambda _directory: False)
        )
    return candidates


def _absolute_matches(pattern: str, skip: DirectoryFilter) -> Iterator[Path]:
    glob = compile_glob(pattern)
    segments = pattern.split("/")
    static_count = next(
        (index for index, segment in enumerate(segments) if _GLOB_CHARACTERS & set(segment)),
        len(segments),
    )
    base = Path("/".join(segments[:static_count]) or "/")
    if base.is_file():
        yield base.resolve()
        return
    remaining = segments[static_count:]
    max_depth = None if _DOUBLE_STAR in remaining else max(len(remaining) - 1, 0)
    for path in _walk(base, max_depth, skip):
        if glob.matches(path.as_posix()):
            yield path.resolve()


def _walk(directory: Path, max_depth: int | None, skip: DirectoryFilter) -> Iterator[Path]:
    """Yield files below ``directory`` in sorted order, skipping hidden directories."""
    for current, directory_names, file_names in os.walk(directory):
        current_path = Path(current)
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


def _is_excluded(globs: Sequence[Glob], path: Path, project_root: Path) -> bool:
    for glob in globs:
        if is_absolute_pattern(glob.pattern):
            if glob.matches(path.as_posix()):
                return True
        elif path.is_relative_to(project_root) and glob.matches(
            path.relative_to(project_root).as_posix()
        ):
            return True
    return False


def _matches_any(globs: Iterable[Glob], text: str) -> bool:
    return any(glob.matches(text) for glob in globs)


def _compile_all(patterns: Iterable[str]) -> tuple[Glob, ...]:
    return tuple(compile_glob(pattern) for pattern in patterns)


def _sort_key(path: Path) -> str:
    return os.path.normcase(str(path))
