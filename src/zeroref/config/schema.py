"""Schema of the ``zeroref.toml`` workspace configuration."""

import codecs
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from zeroref.globs import GlobError, compile_glob
from zeroref.model import Core, Language, RuleId

SUPPORTED_SCHEMA_VERSION = 1
DEFAULT_FALLBACK_ENCODING = "cp1254"
DEFAULT_C_STANDARD = "gnu99"
DEFAULT_SOURCE_GLOBS = ("**",)
DEFAULT_VENDOR_GLOBS = ("**/device_support/**", "**/driverlib/**")
DEFAULT_KEEP_NAMES = ("rsvd*", "reserved*")
DEFAULT_ENTRY_POINTS = ("main", "c_int00", "_c_int00", "_system_pre_init", "code_start")

VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _valid_glob(pattern: str) -> str:
    try:
        compile_glob(pattern)
    except GlobError as error:
        raise ValueError(str(error)) from error
    return pattern


def _check_names(names: Iterable[str], kind: str) -> None:
    # Emptiness is checked here, in an after-validator, rather than with
    # min_length: pydantic would otherwise add a misleading length error
    # whenever one of the items is invalid.
    seen: set[str] = set()
    for name in names:
        if name in seen:
            raise ValueError(f"duplicate {kind} name '{name}'")
        seen.add(name)
    if not seen:
        raise ValueError(f"at least one {kind} is required")


def _check_variable_names(variables: dict[str, str]) -> dict[str, str]:
    for name in variables:
        if not VARIABLE_NAME.fullmatch(name):
            raise ValueError(f"invalid variable name '{name}'")
    return variables


def _valid_name_glob(pattern: str) -> str:
    if "${" in pattern:
        raise ValueError("variables are not supported in symbol name patterns")
    return _valid_glob(pattern)


NonEmptyStr = Annotated[str, Field(min_length=1)]
Glob = Annotated[str, AfterValidator(_valid_glob)]
NameGlob = Annotated[str, AfterValidator(_valid_name_glob)]

_SCHEMA = ConfigDict(extra="forbid", frozen=True)


class GeneralConfig(BaseModel):
    model_config = _SCHEMA

    language: Language = Language.EN
    fallback_encoding: str = DEFAULT_FALLBACK_ENCODING
    jobs: int = Field(default=0, ge=0, description="worker processes; 0 means one per CPU core")

    @field_validator("fallback_encoding")
    @classmethod
    def _known_encoding(cls, value: str) -> str:
        try:
            codecs.lookup(value)
        except LookupError as error:
            raise ValueError(f"unknown encoding '{value}'") from error
        return value


class KeepConfig(BaseModel):
    model_config = _SCHEMA

    names: tuple[NameGlob, ...] = DEFAULT_KEEP_NAMES


class BuildConfiguration(BaseModel):
    model_config = _SCHEMA

    name: NonEmptyStr
    core: Core
    defines: tuple[NonEmptyStr, ...] = ()
    include_dirs: tuple[Path, ...] = ()
    exclude: tuple[NonEmptyStr, ...] = Field(
        default=(), description="sources not built in this configuration"
    )
    compiler_options: tuple[NonEmptyStr, ...] = Field(
        default=(), description="TI compiler options used to derive predefined macros"
    )
    extra_args: tuple[str, ...] = ()
    target: str | None = None
    std: NonEmptyStr = DEFAULT_C_STANDARD

    @field_validator("name")
    @classmethod
    def _single_folder_name(cls, value: str) -> str:
        # The name is also the build directory below the project root.
        if value in {".", ".."} or "/" in value or "\\" in value:
            raise ValueError("must be a single folder name, as it names the build directory")
        return value


class ProjectConfig(BaseModel):
    model_config = _SCHEMA

    name: NonEmptyStr
    root: Path
    sources: tuple[NonEmptyStr, ...] = DEFAULT_SOURCE_GLOBS
    exclude: tuple[NonEmptyStr, ...] = ()
    # CCS path and build variables belong to a project, so the same name can
    # mean a different folder in each project.
    variables: dict[str, str] = Field(default_factory=dict)
    configurations: tuple[BuildConfiguration, ...]
    # Declared after the configurations, so that its validator sees them.
    configuration: NonEmptyStr | None = Field(
        default=None, description="the build configuration to analyze; the others are not built"
    )

    @field_validator("variables")
    @classmethod
    def _valid_variable_names(cls, value: dict[str, str]) -> dict[str, str]:
        return _check_variable_names(value)

    @field_validator("configurations")
    @classmethod
    def _unique_configuration_names(
        cls, value: tuple[BuildConfiguration, ...]
    ) -> tuple[BuildConfiguration, ...]:
        _check_names((configuration.name for configuration in value), "configuration")
        return value

    @field_validator("configuration")
    @classmethod
    def _defined_configuration(cls, value: str | None, info: ValidationInfo) -> str | None:
        configurations: tuple[BuildConfiguration, ...] = info.data.get("configurations", ())
        names = [configuration.name for configuration in configurations]
        if value is None or not names or value in names:
            return value
        project = info.data.get("name", "the project")
        raise ValueError(
            f"'{value}' is not a build configuration of {project} ({', '.join(names)})"
        )

    @property
    def analyzed_configuration(self) -> BuildConfiguration:
        """The configuration that is compiled: the chosen one, else the first."""
        return next(
            (item for item in self.configurations if item.name == self.configuration),
            self.configurations[0],
        )


class WorkspaceConfig(BaseModel):
    model_config = _SCHEMA

    schema_version: int
    root: Path = Path()
    general: GeneralConfig = GeneralConfig()
    variables: dict[str, str] = Field(default_factory=dict)
    projects: tuple[ProjectConfig, ...]
    vendor: tuple[Glob, ...] = DEFAULT_VENDOR_GLOBS
    exclude: tuple[Glob, ...] = ()
    public_api: tuple[Glob, ...] = ()
    layout_sensitive: tuple[NameGlob, ...] = ()
    keep: KeepConfig = KeepConfig()
    entry_points: tuple[NonEmptyStr, ...] = DEFAULT_ENTRY_POINTS
    rules: dict[RuleId, bool] = Field(default_factory=dict)
    baseline: Path | None = None

    @field_validator("schema_version")
    @classmethod
    def _supported_version(cls, value: int) -> int:
        if value != SUPPORTED_SCHEMA_VERSION:
            raise ValueError(
                f"unsupported schema version {value}; "
                f"this version of zeroref reads version {SUPPORTED_SCHEMA_VERSION}"
            )
        return value

    @field_validator("variables")
    @classmethod
    def _valid_variable_names(cls, value: dict[str, str]) -> dict[str, str]:
        return _check_variable_names(value)

    @field_validator("projects")
    @classmethod
    def _unique_project_names(cls, value: tuple[ProjectConfig, ...]) -> tuple[ProjectConfig, ...]:
        _check_names((project.name for project in value), "project")
        return value
