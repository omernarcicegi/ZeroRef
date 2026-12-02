"""Load ``zeroref.toml``, then resolve variables and paths."""

import os
import posixpath
import re
import tomllib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from zeroref.config.schema import BuildConfiguration, ProjectConfig, WorkspaceConfig
from zeroref.errors import ConfigError
from zeroref.globs import GlobError, compile_glob, escape_glob, is_absolute_pattern

CONFIG_FILE_NAME = "zeroref.toml"

_VARIABLE_REFERENCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
# pydantic marks the key (not the value) of an invalid dict entry with this location part.
_DICT_KEY_LOCATION = "[key]"
# pydantic prepends this to messages raised by validators as ValueError.
_VALUE_ERROR_PREFIX = "Value error, "
_PARENT_SEGMENT = ".."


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


class _Resolver:
    """Expands ``${VAR}`` references and makes every path absolute.

    Lookup order: project built-ins, the ``[variables]`` table (whose values may
    reference other variables), then the environment. Relative paths are taken
    relative to the directory of the configuration file.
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
        root = self._path(str(config.root), {}, "root")
        self._root = root
        projects = tuple(
            self._project(f"projects[{index}]", project)
            for index, project in enumerate(config.projects)
        )
        baseline = (
            None if config.baseline is None else self._path(str(config.baseline), {}, "baseline")
        )
        workspace_globs = {
            field: self._patterns(getattr(config, field), {}, field, root)
            for field in ("vendor", "exclude", "public_api")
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
        root = self._path(str(project.root), {}, f"{where}.root")
        if len(self._unresolved) == unresolved_before:
            if not root.is_dir():
                self._problems.append(f"{where}.root: directory not found: {root}")
            elif not root.is_relative_to(self._root):
                self._problems.append(f"{where}.root: outside the workspace root {self._root}")
        builtins = {"PROJECT_ROOT": str(root), "PROJECT_LOC": str(root)}
        configurations = tuple(
            self._configuration(f"{where}.configurations[{index}]", configuration, root, builtins)
            for index, configuration in enumerate(project.configurations)
        )
        return project.model_copy(
            update={
                "root": root,
                "sources": self._patterns(project.sources, builtins, f"{where}.sources", root),
                "exclude": self._patterns(project.exclude, builtins, f"{where}.exclude", root),
                "configurations": configurations,
            }
        )

    def _configuration(
        self,
        where: str,
        configuration: BuildConfiguration,
        project_root: Path,
        project_builtins: Mapping[str, str],
    ) -> BuildConfiguration:
        builtins = {
            **project_builtins,
            "PROJECT_BUILD_DIR": str(project_root / configuration.name),
        }
        include_dirs = tuple(
            self._path(str(directory), builtins, f"{where}.include_dirs[{index}]")
            for index, directory in enumerate(configuration.include_dirs)
        )
        exclude = self._patterns(configuration.exclude, builtins, f"{where}.exclude", project_root)
        return configuration.model_copy(
            update={
                "include_dirs": include_dirs,
                "exclude": exclude,
                "defines": self._texts(configuration.defines, builtins, f"{where}.defines"),
                "compiler_options": self._texts(
                    configuration.compiler_options, builtins, f"{where}.compiler_options"
                ),
                "extra_args": self._texts(
                    configuration.extra_args, builtins, f"{where}.extra_args"
                ),
            }
        )

    def _texts(
        self, texts: tuple[str, ...], builtins: Mapping[str, str], where: str
    ) -> tuple[str, ...]:
        return tuple(
            self._expand(text, builtins, f"{where}[{index}]", ())
            for index, text in enumerate(texts)
        )

    def _patterns(
        self, patterns: tuple[str, ...], builtins: Mapping[str, str], where: str, base: Path
    ) -> tuple[str, ...]:
        """Expand variables in glob patterns; ``..`` segments make a pattern absolute."""
        expanded_patterns: list[str] = []
        for index, pattern in enumerate(patterns):
            location = f"{where}[{index}]"
            # Variable values are paths, so their characters must match literally.
            # They also carry native separators, while globs always use '/'.
            expanded = self._expand(pattern, builtins, location, (), escape_glob)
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

    def _path(self, text: str, builtins: Mapping[str, str], where: str) -> Path:
        path = Path(self._expand(text, builtins, where, ()))
        if not path.is_absolute():
            path = self._base_dir / path
        return path.resolve()

    def _expand(
        self,
        text: str,
        builtins: Mapping[str, str],
        where: str,
        chain: tuple[str, ...],
        quote: Callable[[str], str] = str,
    ) -> str:
        def substitute(match: re.Match[str]) -> str:
            value = self._lookup(match.group(1), builtins, where, chain)
            return match.group(0) if value is None else quote(value)

        return _VARIABLE_REFERENCE.sub(substitute, text)

    def _lookup(
        self, name: str, builtins: Mapping[str, str], where: str, chain: tuple[str, ...]
    ) -> str | None:
        if name in builtins:
            return builtins[name]
        if name in self._config.variables:
            if name in chain:
                cycle = " -> ".join((*chain, name))
                raise ConfigError(f"variable cycle {cycle} (used by {where})")
            return self._expand(self._config.variables[name], builtins, where, (*chain, name))
        if name in self._environment:
            return self._environment[name]
        self._unresolved[f"{name} ({where})"] = None
        return None
