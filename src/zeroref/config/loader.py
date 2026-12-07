"""Load ``zeroref.toml``, then resolve variables and paths."""

import os
import posixpath
import re
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from zeroref.config.schema import BuildConfiguration, ProjectConfig, WorkspaceConfig
from zeroref.errors import ConfigError
from zeroref.globs import GlobError, compile_glob, escape_glob, is_absolute_pattern

CONFIG_FILE_NAME = "zeroref.toml"
PROJECT_ROOT_VARIABLE = "PROJECT_ROOT"
# Eclipse's name for the project folder; CCS projects use both.
PROJECT_LOC_VARIABLE = "PROJECT_LOC"
PROJECT_BUILD_DIR_VARIABLE = "PROJECT_BUILD_DIR"
BUILTIN_VARIABLES = frozenset(
    {PROJECT_ROOT_VARIABLE, PROJECT_LOC_VARIABLE, PROJECT_BUILD_DIR_VARIABLE}
)

_VARIABLE_REFERENCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
# pydantic marks the key (not the value) of an invalid dict entry with this location part.
_DICT_KEY_LOCATION = "[key]"
# pydantic prepends this to messages raised by validators as ValueError.
_VALUE_ERROR_PREFIX = "Value error, "
_PARENT_SEGMENT = ".."
# Variable lookup chains name the table each value came from.
_PROJECT_TABLE = "project"
_WORKSPACE_TABLE = "workspace"
_NAME_FIELD = "name"
_BUILD_FOLDER_MARK = "\x00build-folder"


def load_config(path: Path) -> WorkspaceConfig:
    config = _validate(_read_toml(path), path)
    return _Resolver(config, path, os.environ).resolve()


def format_location(location: tuple[int | str, ...]) -> str:
    """Turn a pydantic error location into ``projects[0].configurations[1].core``."""
    text = ""
    for part in location:
        if part == _DICT_KEY_LOCATION:
            continue
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text += f".{part}" if text else part
    return text


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError as error:
        raise ConfigError(f"configuration file not found: {path}") from error
    except OSError as error:
        raise ConfigError(f"cannot read {path}: {error.strerror}") from error
    except UnicodeDecodeError as error:
        raise ConfigError(f"{path} is not valid UTF-8") from error
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path}: invalid TOML: {error}") from error


def _validate(data: dict[str, Any], path: Path) -> WorkspaceConfig:
    try:
        return WorkspaceConfig.model_validate(data)
    except ValidationError as error:
        problems = [
            f"{format_location(item['loc'])}: {item['msg'].removeprefix(_VALUE_ERROR_PREFIX)}"
            for item in error.errors()
        ]
        raise ConfigError(_problem_list(f"invalid configuration in {path}:", problems)) from error


def _problem_list(heading: str, problems: list[str]) -> str:
    return "\n".join([heading, *(f"  {problem}" for problem in problems)])


def _differing_fields(
    configurations: tuple[BuildConfiguration, ...], project_root: Path
) -> list[str]:
    """The settings, other than the name, in which the configurations differ.

    Each configuration builds in its own folder, so paths into that folder are
    compared by where they are inside it.
    """
    fields = [name for name in BuildConfiguration.model_fields if name != _NAME_FIELD]
    comparable = [
        {
            name: _in_build_folder(getattr(configuration, name), project_root / configuration.name)
            for name in fields
        }
        for configuration in configurations
    ]
    return [
        name for name in fields if any(item[name] != comparable[0][name] for item in comparable)
    ]


def _in_build_folder(value: object, build_folder: Path) -> object:
    """``value`` with its paths into ``build_folder`` written relative to it."""
    if isinstance(value, tuple):
        return tuple(_in_build_folder(item, build_folder) for item in value)
    if isinstance(value, Path) and value.is_relative_to(build_folder):
        return (_BUILD_FOLDER_MARK, value.relative_to(build_folder).as_posix())
    if not isinstance(value, str):
        return value
    # A pattern or option names the folder as text, maybe escaped for a glob; a
    # folder that only starts with the same name is another folder.
    forms = {str(build_folder), build_folder.as_posix(), escape_glob(build_folder.as_posix())}
    alternatives = "|".join(re.escape(form) for form in sorted(forms, key=len, reverse=True))
    return re.sub(f"(?:{alternatives})(?=[/\\\\]|$)", _BUILD_FOLDER_MARK, value)


def _cycle_error(chain: tuple[str, ...], name: str, where: str) -> ConfigError:
    names = [link.partition(":")[2] for link in chain]
    cycle = " -> ".join((*names, name))
    return ConfigError(f"variable cycle {cycle} (used by {where})")


@dataclass(frozen=True, slots=True)
class _Scope:
    """The variables visible at one place of the configuration besides ``[variables]``."""

    builtins: Mapping[str, str] = field(default_factory=dict)
    project_variables: Mapping[str, str] = field(default_factory=dict)


_WORKSPACE_SCOPE = _Scope()


class _Resolver:
    """Expands ``${VAR}`` references and makes every path absolute.

    Lookup order: built-ins of the project and configuration, the project's
    ``variables`` table, the workspace ``[variables]`` table (values of both
    tables may reference other variables), then the environment. Relative paths
    are taken relative to the directory of the configuration file.
    """

    def __init__(
        self, config: WorkspaceConfig, config_path: Path, environment: Mapping[str, str]
    ) -> None:
        self._config = config
        self._config_path = config_path
        self._base_dir = config_path.parent.resolve()
        self._environment = environment
        self._unresolved: dict[str, None] = {}
        self._problems: list[str] = []
        self._root = self._base_dir

    def resolve(self) -> WorkspaceConfig:
        config = self._config
        root = self._path(str(config.root), _WORKSPACE_SCOPE, "root")
        self._root = root
        projects = tuple(
            self._project(f"projects[{index}]", project)
            for index, project in enumerate(config.projects)
        )
        baseline = (
            None
            if config.baseline is None
            else self._path(str(config.baseline), _WORKSPACE_SCOPE, "baseline")
        )
        workspace_globs = {
            name: self._patterns(getattr(config, name), _WORKSPACE_SCOPE, name, root)
            for name in ("vendor", "exclude", "public_api")
        }
        self._raise_if_invalid()
        return config.model_copy(
            update={"root": root, "projects": projects, "baseline": baseline, **workspace_globs}
        )

    def _raise_if_invalid(self) -> None:
        sections: list[str] = []
        if self._problems:
            heading = f"invalid configuration in {self._config_path}:"
            sections.append(_problem_list(heading, self._problems))
        if self._unresolved:
            heading = (
                f"unresolved variables in {self._config_path} "
                "(define them in [variables] or in the environment):"
            )
            sections.append(_problem_list(heading, list(self._unresolved)))
        if sections:
            raise ConfigError("\n".join(sections))

    def _project(self, where: str, project: ProjectConfig) -> ProjectConfig:
        unresolved_before = len(self._unresolved)
        root = self._path(str(project.root), _WORKSPACE_SCOPE, f"{where}.root")
        if len(self._unresolved) == unresolved_before:
            if not root.is_dir():
                self._problems.append(f"{where}.root: directory not found: {root}")
            elif not root.is_relative_to(self._root):
                self._problems.append(f"{where}.root: outside the workspace root {self._root}")
        scope = _Scope(
            {PROJECT_ROOT_VARIABLE: str(root), PROJECT_LOC_VARIABLE: str(root)}, project.variables
        )
        problems = len(self._problems) + len(self._unresolved)
        configurations = tuple(
            self._configuration(f"{where}.configurations[{index}]", configuration, root, scope)
            for index, configuration in enumerate(project.configurations)
        )
        # Configurations that failed to expand would differ in what failed.
        failed = len(self._problems) + len(self._unresolved) > problems
        if project.configuration is None and not failed:
            self._check_alike(where, project.name, configurations, root)
        return project.model_copy(
            update={
                "root": root,
                "sources": self._patterns(project.sources, scope, f"{where}.sources", root),
                "exclude": self._patterns(project.exclude, scope, f"{where}.exclude", root),
                "configurations": configurations,
            }
        )

    def _configuration(
        self,
        where: str,
        configuration: BuildConfiguration,
        project_root: Path,
        project_scope: _Scope,
    ) -> BuildConfiguration:
        build_directory = str(project_root / configuration.name)
        scope = _Scope(
            {**project_scope.builtins, PROJECT_BUILD_DIR_VARIABLE: build_directory},
            project_scope.project_variables,
        )
        include_dirs = tuple(
            self._path(str(directory), scope, f"{where}.include_dirs[{index}]")
            for index, directory in enumerate(configuration.include_dirs)
        )
        exclude = self._patterns(configuration.exclude, scope, f"{where}.exclude", project_root)
        return configuration.model_copy(
            update={
                "include_dirs": include_dirs,
                "exclude": exclude,
                "defines": self._texts(configuration.defines, scope, f"{where}.defines"),
                "compiler_options": self._texts(
                    configuration.compiler_options, scope, f"{where}.compiler_options"
                ),
                "extra_args": self._texts(configuration.extra_args, scope, f"{where}.extra_args"),
            }
        )

    def _check_alike(
        self,
        where: str,
        project: str,
        configurations: tuple[BuildConfiguration, ...],
        project_root: Path,
    ) -> None:
        """Without a choice, only configurations that build alike can stand for each other."""
        differing = _differing_fields(configurations, project_root)
        if not differing:
            return
        names = ", ".join(configuration.name for configuration in configurations)
        self._problems.append(
            f"{where}: the build configurations of {project} differ in {', '.join(differing)} "
            f"({names}); choose the one to analyze with a line "
            f'configuration = "{configurations[0].name}" under [[projects]]'
        )

    def _texts(self, texts: tuple[str, ...], scope: _Scope, where: str) -> tuple[str, ...]:
        return tuple(
            self._expand(text, scope, f"{where}[{index}]", ()) for index, text in enumerate(texts)
        )

    def _patterns(
        self, patterns: tuple[str, ...], scope: _Scope, where: str, base: Path
    ) -> tuple[str, ...]:
        """Expand variables in glob patterns; ``..`` segments make a pattern absolute."""
        expanded_patterns: list[str] = []
        for index, pattern in enumerate(patterns):
            location = f"{where}[{index}]"
            # Variable values are paths, so their characters must match literally.
            # They also carry native separators, while globs always use '/'.
            expanded = self._expand(pattern, scope, location, (), escape_glob)
            expanded = expanded.replace("\\", "/")
            if _PARENT_SEGMENT in expanded.split("/"):
                if not is_absolute_pattern(expanded):
                    expanded = f"{escape_glob(base.as_posix())}/{expanded}"
                expanded = posixpath.normpath(expanded)
            try:
                compile_glob(expanded)
            except GlobError as error:
                self._problems.append(f"{location}: {error}")
            expanded_patterns.append(expanded)
        return tuple(expanded_patterns)

    def _path(self, text: str, scope: _Scope, where: str) -> Path:
        path = Path(self._expand(text, scope, where, ()))
        if not path.is_absolute():
            path = self._base_dir / path
        return path.resolve()

    def _expand(
        self,
        text: str,
        scope: _Scope,
        where: str,
        chain: tuple[str, ...],
        quote: Callable[[str], str] = str,
    ) -> str:
        def substitute(match: re.Match[str]) -> str:
            value = self._lookup(match.group(1), scope, where, chain)
            return match.group(0) if value is None else quote(value)

        return _VARIABLE_REFERENCE.sub(substitute, text)

    def _lookup(self, name: str, scope: _Scope, where: str, chain: tuple[str, ...]) -> str | None:
        if name in scope.builtins:
            return scope.builtins[name]
        # Chain entries name the table too, so that a project value like
        # SDK = "${SDK}/f2838x" extends the workspace or environment value it shadows.
        tables = (
            (_PROJECT_TABLE, scope.project_variables),
            (_WORKSPACE_TABLE, self._config.variables),
        )
        shadowed = False
        for table_name, table in tables:
            if name not in table:
                continue
            link = f"{table_name}:{name}"
            if link not in chain:
                return self._expand(table[name], scope, where, (*chain, link))
            if table_name == _WORKSPACE_TABLE:
                raise _cycle_error(chain, name, where)
            shadowed = True
        if name not in self._environment and shadowed:
            raise _cycle_error(chain, name, where)
        if name in self._environment:
            return self._environment[name]
        self._unresolved[f"{name} ({where})"] = None
        return None
