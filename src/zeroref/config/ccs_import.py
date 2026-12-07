"""Import build settings from Code Composer Studio projects.

Two formats are read: an Eclipse project (``.cproject`` and ``.project``) as it
lives in a CCS workspace, and a ``.projectspec`` as shipped with C2000Ware
examples. XML is parsed with defusedxml, so entity declarations and external
references are rejected.

CCS variables are kept as ``${NAME}`` references instead of being replaced by
their values, so the generated configuration keeps working when an SDK is
installed somewhere else.
"""

import posixpath
import re
import shlex
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from pathlib import Path, PurePath, PurePosixPath
from typing import Protocol
from urllib.parse import unquote, urlsplit
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from zeroref.config.loader import (
    PROJECT_BUILD_DIR_VARIABLE,
    PROJECT_LOC_VARIABLE,
    PROJECT_ROOT_VARIABLE,
)
from zeroref.config.products import (
    InstalledProduct,
    ProductRequirement,
    install_dir_variable,
    matching_products,
    parse_products,
    same_version,
)
from zeroref.config.schema import DEFAULT_SOURCE_GLOBS, VARIABLE_NAME
from zeroref.discovery import file_kind
from zeroref.errors import CcsImportError
from zeroref.globs import escape_glob
from zeroref.model import Core, FileKind

_CPROJECT_FILE = ".cproject"
_PROJECT_FILE = ".project"
_PROJECTSPEC_SUFFIX = ".projectspec"
_SETTINGS_MODULE = "org.eclipse.cdt.core.settings"
_BUILD_MODULE = "cdtBuildSystem"
_OPTION_TAGS_SUFFIX = ".OPT_TAGS"
_OUTPUT_FORMAT_TAG = "OUTPUT_FORMAT"
_PRODUCTS_TAG = "PRODUCTS"
_COMPILER_OPTION = re.compile(r"\.compilerID\.([A-Z0-9_]+)$")
_INCLUDE_PATH_OPTION = "INCLUDE_PATH"
_DEFINE_OPTION = "DEFINE"
_TOOLCHAIN_CORES = {".C2000_": Core.C28X, ".TMS470_": Core.CM}
# Device names such as "Cortex M.TMS320F28388D", "Cortex-M4" and "Generic CortexM4 Device".
_CM_DEVICE = re.compile(r"\bCortex[\s-]?M", re.IGNORECASE)
# Compiler options that change the macros the TI compilers predefine.
_ARCHITECTURE_OPTIONS = frozenset(
    {
        "SILICON_VERSION",
        "LARGE_MEMORY_MODEL",
        "UNIFIED_MEMORY",
        "FLOAT_SUPPORT",
        "CLA_SUPPORT",
        "TMU_SUPPORT",
        "VCU_SUPPORT",
        "IDIV_SUPPORT",
        "ABI",
        "CODE_STATE",
        "LITTLE_ENDIAN",
    }
)
_SHORT_ARCHITECTURE_OPTIONS = {
    "-ml": "--large_memory_model",
    "-mt": "--unified_memory",
    "-me": "--little_endian",
}
_SHORT_SILICON_VERSION = re.compile(r"-m?v(\w+)")
_LONG_OPTION = re.compile(r"--(\w+)(=.*)?")
_ABI_OPTION_PREFIX = "--abi="
_ABI_BY_OUTPUT_FORMAT = {"ELF": "eabi", "COFF": "coffabi"}
_INCLUDE_FLAGS = ("-I", "--include_path")
_DEFINE_FLAGS = ("-D", "--define")
_FOLDER_LINK_TYPE = "2"
_FILE_SCHEME = "file:"
_VIRTUAL_SCHEME = "virtual:"
_PARENT_LOCATION = re.compile(r"PARENT-(\d+)-(\w+)")
_WINDOWS_DRIVE_PATH = re.compile(r"/?[A-Za-z]:(/|$)")
_ANY_REFERENCE = re.compile(r"\$\{([^${}]*)\}")
_PLAIN_REFERENCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_WORKSPACE_LOCATION = re.compile(r"\$\{workspace_loc:/?([^${}]*)\}")
_ENVIRONMENT_REFERENCE = re.compile(r"\$\{env_var:(\w+)\}")
_PARENT_REFERENCE = re.compile(r"\$\{PARENT-(\d+)-(\w+)\}")
# The compiler's own headers are replaced by ZeroRef's, so its paths are dropped.
_COMPILER_VARIABLE_PREFIX = "CG_TOOL_"
# CCS products expand these to several paths or symbols at build time.
_PRODUCT_LIST_VARIABLE = re.compile(r"(?:COM_TI_(\w+)|SYSCONFIG_TOOL)_(?:INCLUDE_PATH|SYMBOLS)")
_PRODUCT_ROOT_ADVICE = "or run init again with --product-root"
_BUILD_DIRECTORY_REFERENCE = f"${{{PROJECT_BUILD_DIR_VARIABLE}}}"
_SYSCONFIG_INCLUDE = f"{_BUILD_DIRECTORY_REFERENCE}/syscfg"
_ECLIPSE_SYSCONFIG_ADVICE = "build the project in CCS once so the generated files can be read"
_PROJECTSPEC_SYSCONFIG_ADVICE = (
    "CCS writes it into the project it creates from the projectspec, so import that project "
    "to include it"
)
_SYSCONFIG_DIRECTORY = "syscfg"
_PROJECT_ROOT_REFERENCE = f"${{{PROJECT_ROOT_VARIABLE}}}"
_PROJECT_LOC_REFERENCE = f"${{{PROJECT_LOC_VARIABLE}}}"
_PROJECT_FOLDER_REFERENCES = (_PROJECT_ROOT_REFERENCE, _PROJECT_LOC_REFERENCE)
_NAME_FIELD = "name"
_CHOICE = 2  # configurations needed for a choice
_WILDCARDS = frozenset("*?")
_TRUE = "true"
_BOOLEAN_VALUE_TYPE = "boolean"
# A backslash before a quote escapes it; any other backslash is a Windows path separator.
_PATH_BACKSLASH = re.compile(r'\\(?!")')


@dataclass(frozen=True, slots=True)
class ImportedConfiguration:
    name: str
    core: Core
    include_dirs: tuple[str, ...] = ()
    defines: tuple[str, ...] = ()
    compiler_options: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()


class ConfigurationChooser(Protocol):
    """Picks the build configuration to analyze of a project with more than one.

    ``alike`` tells whether the configurations build alike. None leaves the
    choice to the import, which takes the first of ones alike that was built
    and chooses none of ones that differ.
    """

    def __call__(self, project: str, names: tuple[str, ...], /, *, alike: bool) -> str | None: ...


@dataclass(frozen=True, slots=True)
class ImportedProject:
    """One CCS project. Paths and patterns keep their ``${NAME}`` references.

    ``configuration`` is the build configuration to analyze, when there is more
    than one and one was chosen. ``product_candidates`` lists, for an install
    folder variable that no single installed product fits, the installed
    products of that name.
    """

    name: str
    root: Path
    configurations: tuple[ImportedConfiguration, ...]
    configuration: str | None = None
    sources: tuple[str, ...] = DEFAULT_SOURCE_GLOBS
    variables: Mapping[str, str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    product_candidates: Mapping[str, tuple[InstalledProduct, ...]] = field(default_factory=dict)

    def used_variables(self) -> set[str]:
        """Names the project's settings refer to, following its own variables."""
        texts = [*self.sources]
        for configuration in self.configurations:
            texts.extend(configuration.include_dirs)
            texts.extend(configuration.defines)
            texts.extend(configuration.compiler_options)
            texts.extend(configuration.exclude)
        pending = [name for text in texts for name in _PLAIN_REFERENCE.findall(text)]
        used: set[str] = set()
        while pending:
            name = pending.pop()
            if name in used:
                continue
            used.add(name)
            if name in self.variables:
                pending.extend(_PLAIN_REFERENCE.findall(self.variables[name]))
        return used


def is_ccs_project_file(path: PurePath) -> bool:
    """True for the files ``import_ccs_projects`` reads a project from."""
    return path.name == _CPROJECT_FILE or path.suffix.lower() == _PROJECTSPEC_SUFFIX


def import_ccs_projects(
    path: Path,
    installed: Sequence[InstalledProduct] = (),
    *,
    choose: ConfigurationChooser | None = None,
) -> tuple[ImportedProject, ...]:
    """Import a CCS project folder, its ``.cproject``/``.project`` or a ``.projectspec``.

    ``installed`` are the TI products found on this computer; the install folders
    of the products a project uses are taken from them. ``choose`` picks the
    configuration to analyze of a project whose configurations differ; without
    it, none is chosen and the configuration does not load until one is.
    """
    path = path.resolve()
    if not path.exists():
        raise CcsImportError(f"CCS project not found: {path}")
    if path.is_file():
        if path.suffix.lower() == _PROJECTSPEC_SUFFIX:
            return _import_projectspec(path, installed, choose)
        if path.name not in {_CPROJECT_FILE, _PROJECT_FILE}:
            raise CcsImportError(f"{path} is not a .cproject, .project or .projectspec file")
        path = path.parent
    if (path / _CPROJECT_FILE).is_file():
        return (_import_eclipse_project(path, installed, choose),)
    specs = sorted(path.glob(f"*{_PROJECTSPEC_SUFFIX}"))
    if not specs:
        raise CcsImportError(f"no CCS project in {path} (expected .cproject or .projectspec)")
    return tuple(
        project for spec in specs for project in _import_projectspec(spec, installed, choose)
    )


def configurations_differ(configurations: Sequence[ImportedConfiguration]) -> bool:
    """True if the configurations build differently; each in its own folder is alike."""
    settings = [_settings(configuration) for configuration in configurations]
    return any(item != settings[0] for item in settings[1:])


def _settings(configuration: ImportedConfiguration) -> dict[str, object]:
    """The settings but the name, with the configuration's own build folder named alike."""
    roots = "|".join(re.escape(root) for root in _PROJECT_FOLDER_REFERENCES)
    # A folder that only starts with the configuration's name is another folder.
    own_folder = re.compile(rf"(?:{roots})[/\\]{re.escape(configuration.name)}(?=[/\\]|$)")
    settings: dict[str, object] = {}
    for item in fields(configuration):
        value = getattr(configuration, item.name)
        if item.name == _NAME_FIELD:
            continue
        if isinstance(value, tuple):
            value = tuple(
                own_folder.sub(lambda _folder: _BUILD_DIRECTORY_REFERENCE, text) for text in value
            )
        settings[item.name] = value
    return settings


@dataclass(slots=True)
class _Context:
    """The project being imported and the warnings collected for it."""

    name: str
    root: Path
    installed: Sequence[InstalledProduct] = ()
    choose: ConfigurationChooser | None = None
    warnings: list[str] = field(default_factory=list)
    # The products the project builds with, by the variable of their install folder.
    # Build configurations may ask for different versions of one product.
    products: dict[str, list[ProductRequirement]] = field(default_factory=dict)

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def require(self, entries: Iterable[str]) -> None:
        for requirement in parse_products(entries):
            known = self.products.setdefault(install_dir_variable(requirement.name), [])
            if not any(_same_release(requirement, other) for other in known):
                known.append(requirement)

    def installed_product(self, variable: str) -> InstalledProduct | None:
        """The installed product for an install folder variable, when exactly one fits.

        None as well when the build configurations ask for different versions, since
        the variable has one value for all of them.
        """
        requirements = self.products.get(variable, [])
        if len(requirements) != 1:
            return None
        matches = matching_products(requirements[0], self.installed)
        return matches[0] if len(matches) == 1 else None


@dataclass(frozen=True, slots=True)
class _Link:
    target: str
    is_folder: bool


def _read_xml(path: Path) -> Element:
    try:
        return fromstring(path.read_bytes())
    except DefusedXmlException as error:
        raise CcsImportError(
            f"{path}: unsafe XML rejected ({type(error).__name__}); "
            "entity declarations and external references are not allowed"
        ) from error
    except ParseError as error:
        raise CcsImportError(f"{path}: invalid XML: {error}") from error
    except OSError as error:
        raise CcsImportError(f"cannot read {path}: {error.strerror}") from error


# --- Eclipse projects (.cproject + .project) ---------------------------------


def _import_eclipse_project(
    directory: Path, installed: Sequence[InstalledProduct], choose: ConfigurationChooser | None
) -> ImportedProject:
    cproject_path = directory / _CPROJECT_FILE
    cproject = _read_xml(cproject_path)
    description_path = directory / _PROJECT_FILE
    description = _read_xml(description_path) if description_path.is_file() else None
    name = (description.findtext("name") if description is not None else None) or directory.name
    context = _Context(name.strip(), directory, installed, choose)
    variables: dict[str, str] = {}
    links: dict[str, _Link] = {}
    if description is not None:
        for variable in description.iterfind("variableList/variable"):
            value = _decode_location(variable.findtext("value", ""))
            _add_variable(variables, variable.findtext("name", ""), value, context)
        links = _links(description)
    elements = list(
        cproject.iterfind(f"storageModule[@moduleId='{_SETTINGS_MODULE}']/cconfiguration")
    )
    if not elements:
        raise CcsImportError(f"{cproject_path}: no build configuration found")
    # Build macros belong to a configuration. One that every configuration sets to
    # the same value stays a variable; the others are written into each configuration.
    macros = [_configuration_macros(element) for element in elements]
    shared_macros = _shared_macros(macros)
    for name, value in shared_macros.items():
        _add_variable(variables, name, value, context)
    configurations: list[ImportedConfiguration] = []
    source_folders: list[str] = []
    for element, own_macros in zip(elements, macros, strict=True):
        configuration_macros = {
            name: value for name, value in own_macros.items() if name not in shared_macros
        }
        configuration, folders = _eclipse_configuration(
            element, cproject_path, context, configuration_macros, links
        )
        configurations.append(configuration)
        source_folders.extend(folder for folder in folders if folder not in source_folders)
    folder_patterns = [
        _pattern(folder, is_folder=True) if folder else "**" for folder in source_folders
    ]
    link_patterns = [_pattern(link.target, is_folder=link.is_folder) for link in links.values()]
    sources = (folder_patterns or ["**"]) + link_patterns
    return _finish(context, configurations, sources, variables, _ECLIPSE_SYSCONFIG_ADVICE)


def _shared_macros(macros: Sequence[Mapping[str, str]]) -> dict[str, str]:
    """Macros with one value in every configuration that use no macro whose value differs."""
    shared = {
        name: value
        for name, value in macros[0].items()
        if all(other.get(name) == value for other in macros[1:])
    }
    differing = {name for own in macros for name in own} - shared.keys()
    while depending := {
        name
        for name, value in shared.items()
        if differing.intersection(_PLAIN_REFERENCE.findall(value))
    }:
        differing |= depending
        shared = {name: value for name, value in shared.items() if name not in depending}
    return shared


def _with_macros(text: str, macros: Mapping[str, str]) -> str:
    """Substitute a configuration's own macros, which may refer to each other."""
    for _ in range(len(macros)):  # Bounded, so that a macro cycle ends.
        expanded = _PLAIN_REFERENCE.sub(
            lambda match: macros.get(match.group(1), match.group(0)), text
        )
        if expanded == text:
            break
        text = expanded
    return text


def _configuration_macros(element: Element) -> dict[str, str]:
    return {
        macro.get("name", "").strip(): macro.get("value", "")
        for macro in element.iterfind(
            f"storageModule[@moduleId='{_SETTINGS_MODULE}']/macros/stringMacro"
        )
    }


def _links(description: Element) -> dict[str, _Link]:
    links: dict[str, _Link] = {}
    for link in description.iterfind("linkedResources/link"):
        uri = link.findtext("locationURI")
        if uri is not None and uri.startswith(_VIRTUAL_SCHEME):
            continue
        location = link.findtext("location")
        target = _decode_location(uri) if uri is not None else location
        if target:
            name = link.findtext("name", "").strip("/")
            links[name] = _Link(
                target.replace("\\", "/"), link.findtext("type") == _FOLDER_LINK_TYPE
            )
    return links


def _eclipse_configuration(
    element: Element,
    cproject_path: Path,
    context: _Context,
    macros: Mapping[str, str],
    links: Mapping[str, _Link],
) -> tuple[ImportedConfiguration, list[str]]:
    settings = element.find(f"storageModule[@moduleId='{_SETTINGS_MODULE}']")
    build = element.find(f"storageModule[@moduleId='{_BUILD_MODULE}']/configuration")
    if settings is None or build is None:
        raise CcsImportError(f"{cproject_path}: incomplete build configuration")
    name = settings.get("name", "") or build.get("name", "")
    toolchain = build.find("folderInfo[@resourcePath='']/toolChain")
    toolchain_name = "" if toolchain is None else toolchain.get("superClass", "")
    core = next((core for key, core in _TOOLCHAIN_CORES.items() if key in toolchain_name), None)
    if toolchain is None or core is None:
        raise CcsImportError(
            f"{cproject_path}: configuration {name} uses an unsupported toolchain "
            f"({toolchain_name or 'none'}); only C2000 and Arm (TMS470) projects are supported"
        )
    tags: dict[str, str] = {}
    includes: list[str] = []
    defines: list[str] = []
    options: list[str] = []
    for option in toolchain.iter("option"):
        super_class = option.get("superClass", "")
        values = [item.get("value", "") for item in option.iterfind("listOptionValue")]
        if super_class.endswith(_OPTION_TAGS_SUFFIX):
            for value in values:
                tag, _, tag_value = value.partition("=")
                tags[tag] = tag_value
            continue
        match = _COMPILER_OPTION.search(super_class)
        if match is None:
            continue
        option_name = match.group(1)
        if option_name == _INCLUDE_PATH_OPTION:
            includes.extend(values)
        elif option_name == _DEFINE_OPTION:
            defines.extend(values)
        elif option_name in _ARCHITECTURE_OPTIONS:
            options.extend(_architecture_option(option_name, option))
    context.require(tags.get(_PRODUCTS_TAG, "").split(";"))
    exclude: list[str] = []
    folders: list[str] = []
    for entry in build.iterfind("sourceEntries/entry"):
        folder = entry.get("name", "").strip("/")
        folders.append(folder)
        for item in filter(None, entry.get("excluding", "").split("|")):
            exclude.append(_excluded_pattern(posixpath.join(folder, item), context, links))
    configuration = ImportedConfiguration(
        name=name,
        core=core,
        include_dirs=_unique(_translated(includes, context, name, macros=macros)),
        defines=_unique(_translated(defines, context, name, macros=macros, is_path=False)),
        compiler_options=_with_abi(options, tags.get(_OUTPUT_FORMAT_TAG, "")),
        exclude=_unique(exclude),
    )
    return configuration, folders


def _architecture_option(name: str, option: Element) -> list[str]:
    flag = f"--{name.lower()}"
    value = option.get("value", "")
    if option.get("valueType") == _BOOLEAN_VALUE_TYPE:
        return [flag] if value == _TRUE else []
    # Enumerated values are stored as an option id followed by the value. The id may
    # name another compiler version than the option itself after a project migration.
    value = value.rpartition(f".{name}.")[2]
    return [f"{flag}={value}"] if value else []


def _excluded_pattern(path: str, context: _Context, links: Mapping[str, _Link]) -> str:
    """Pattern for an excluded project path, following links to their targets."""
    for name in sorted(links, key=len, reverse=True):
        if path == name or path.startswith(f"{name}/"):
            link = links[name]
            remainder = path[len(name) :]
            if not remainder:
                return _pattern(link.target, is_folder=link.is_folder)
            return _pattern(link.target + remainder, is_folder=not PurePosixPath(path).suffix)
    return _pattern(path, is_folder=(context.root / path).is_dir())


def _decode_location(text: str) -> str:
    """Turn an Eclipse location (``file:`` URI, ``PARENT-n-VAR/x``, ``VAR/x``) into a path."""
    text = text.strip()
    if text.startswith(_FILE_SCHEME):
        parts = urlsplit(text)
        path = unquote(parts.path)
        if parts.netloc:
            return f"//{parts.netloc}{path}"
        return path[1:] if _WINDOWS_DRIVE_PATH.match(path) and path.startswith("/") else path
    text = unquote(text).replace("\\", "/")
    if text.startswith("${") or text.startswith("/") or _WINDOWS_DRIVE_PATH.match(text):
        return text
    first, _, rest = text.partition("/")
    parent = _PARENT_LOCATION.fullmatch(first)
    if parent is not None:
        base = f"${{{parent.group(2)}}}" + "/.." * int(parent.group(1))
    elif VARIABLE_NAME.fullmatch(first):
        base = f"${{{first}}}"
    else:
        return text
    return f"{base}/{rest}" if rest else base


# --- Projectspec files -------------------------------------------------------


class _Placement:
    """Where copied or linked files appear in the project CCS creates from a projectspec.

    ZeroRef reads the files where they are, so an include folder below
    ``${PROJECT_ROOT}`` is replaced by the folders its headers come from.
    """

    def __init__(self, context: _Context) -> None:
        self._context = context
        self._header_folders: dict[str, list[str]] = {}
        self._folders: list[tuple[str, str]] = []
        self._files: dict[tuple[str, str], str] = {}

    def add_folder(self, target: str, original: str) -> None:
        self._folders.append((posixpath.join(target, PurePosixPath(original).name), original))

    def add_file(self, target: str, original: str) -> None:
        file_name = PurePosixPath(original).name
        first = self._files.setdefault((target, file_name.casefold()), original)
        if first != original:
            self._context.warn(
                f"two files named {file_name} are placed in {target or 'the project folder'}: "
                f"{first} and {original}; CCS keeps only one of them"
            )
        if file_kind(PurePosixPath(original)) is FileKind.HEADER:
            folders = self._header_folders.setdefault(target, [])
            folder = posixpath.dirname(original)
            if folder not in folders:
                folders.append(folder)

    def include_dirs(self, include: str) -> list[str]:
        if include != _PROJECT_ROOT_REFERENCE and not include.startswith(
            f"{_PROJECT_ROOT_REFERENCE}/"
        ):
            return [include]
        virtual = include.removeprefix(_PROJECT_ROOT_REFERENCE).strip("/")
        found = [_from_project_root(folder) for folder in self._header_folders.get(virtual, [])]
        for folder, original in self._folders:
            if virtual == folder or virtual.startswith(f"{folder}/"):
                found.append(_from_project_root(original + virtual[len(folder) :]))
        return found or [include]


def _import_projectspec(
    spec: Path, installed: Sequence[InstalledProduct], choose: ConfigurationChooser | None
) -> tuple[ImportedProject, ...]:
    document = _read_xml(spec)
    projects = tuple(
        _spec_project(element, spec, installed, choose) for element in document.iter("project")
    )
    if not projects:
        raise CcsImportError(f"{spec}: no project defined in the projectspec")
    return projects


def _spec_project(
    element: Element,
    spec: Path,
    installed: Sequence[InstalledProduct],
    choose: ConfigurationChooser | None,
) -> ImportedProject:
    name = element.get("name", "").strip()
    if not name:
        raise CcsImportError(f"{spec}: a project has no name")
    context = _Context(name, spec.parent, installed, choose)
    variables: dict[str, str] = {}
    for item in element.iterfind("pathVariable"):
        _add_variable(variables, item.get("name", ""), _spec_path(item.get("path", "")), context)
    for item in element.iterfind("buildVariable"):
        _add_variable(variables, item.get("name", ""), item.get("value", ""), context)
    placement = _Placement(context)
    sources: list[str] = []
    # Pattern and the configurations that build it; None means no configuration does.
    build_rules: list[tuple[str, frozenset[str] | None]] = []
    for item in element.iterfind("file"):
        text = item.get("path", "").replace("\\", "/")
        local = context.root / text if "${" not in text else None
        is_folder = text.endswith("/") or (local is not None and local.is_dir())
        text = text.rstrip("/")
        if not is_folder and file_kind(PurePosixPath(text)) is None:
            continue
        target = item.get("targetDirectory", "").replace("\\", "/").strip("/")
        if is_folder:
            placement.add_folder(target, text)
        else:
            placement.add_file(target, text)
        pattern = _pattern(text, is_folder=is_folder)
        sources.append(pattern)
        if item.get("excludeFromBuild", "").lower() == _TRUE:
            build_rules.append((pattern, None))
        elif applicable := item.get("applicableConfigurations"):
            build_rules.append((pattern, frozenset(applicable.replace(" ", "").split(","))))
    context.require(element.get("products", "").split(";"))
    configurations = [
        _spec_configuration(configuration, element, context, placement, build_rules)
        for configuration in element.iterfind("configuration")
    ]
    if not configurations:
        raise CcsImportError(f"{spec}: project {name} has no build configuration")
    return _finish(context, configurations, sources, variables, _PROJECTSPEC_SYSCONFIG_ADVICE)


def _spec_configuration(
    configuration: Element,
    project: Element,
    context: _Context,
    placement: _Placement,
    build_rules: Sequence[tuple[str, frozenset[str] | None]],
) -> ImportedConfiguration:
    name = configuration.get("name", "").strip()
    text = (
        f"{project.get('compilerBuildOptions', '')} {configuration.get('compilerBuildOptions', '')}"
    )
    includes, defines, options = _split_options(text)
    # CCS adds the project folder to the include path of every project it creates.
    includes.insert(0, _PROJECT_ROOT_REFERENCE)
    include_dirs = [
        directory
        for include in _translated(includes, context, name)
        for directory in placement.include_dirs(include)
    ]
    if project.get("enableSysConfigTool", "").lower() == _TRUE:
        include_dirs.append(_SYSCONFIG_INCLUDE)
    return ImportedConfiguration(
        name=name,
        core=Core.CM if _CM_DEVICE.search(project.get("device", "")) else Core.C28X,
        include_dirs=_unique(include_dirs),
        defines=_unique(_translated(defines, context, name, is_path=False)),
        compiler_options=_with_abi(options, project.get("outputFormat", "")),
        exclude=_unique(
            pattern
            for pattern, applicable in build_rules
            if applicable is None or name not in applicable
        ),
    )


def _split_options(text: str) -> tuple[list[str], list[str], list[str]]:
    """Split compiler options into include folders, defines and architecture options."""
    try:
        tokens = shlex.split(_PATH_BACKSLASH.sub("/", text))
    except ValueError:  # An unbalanced quote; plain splitting is the best guess.
        tokens = text.split()
    includes: list[str] = []
    defines: list[str] = []
    options: list[str] = []
    remaining = iter(tokens)
    for token in remaining:
        if (include := _flag_value(token, _INCLUDE_FLAGS, remaining)) is not None:
            includes.append(include)
        elif (define := _flag_value(token, _DEFINE_FLAGS, remaining)) is not None:
            defines.append(define)
        elif token in _SHORT_ARCHITECTURE_OPTIONS:
            options.append(_SHORT_ARCHITECTURE_OPTIONS[token])
        elif (silicon := _SHORT_SILICON_VERSION.fullmatch(token)) is not None:
            options.append(f"--silicon_version={silicon.group(1)}")
        elif (long := _LONG_OPTION.fullmatch(token)) and long.group(
            1
        ).upper() in _ARCHITECTURE_OPTIONS:
            options.append(token)
    return includes, defines, options


def _flag_value(token: str, flags: tuple[str, str], remaining: Iterator[str]) -> str | None:
    short, long = flags
    if token in flags:
        return next(remaining, None)
    if token.startswith(f"{long}="):
        return token.removeprefix(f"{long}=")
    if token.startswith(short) and not token.startswith("--"):
        return token.removeprefix(short)
    return None


def _spec_path(text: str) -> str:
    """A projectspec path variable; relative paths are relative to the projectspec."""
    text = text.replace("\\", "/").rstrip("/")
    if text.startswith("${") or text.startswith("/") or _WINDOWS_DRIVE_PATH.match(text):
        return text
    return f"{_PROJECT_LOC_REFERENCE}/{text}" if text else _PROJECT_LOC_REFERENCE


def _from_project_root(path: str) -> str:
    if not path:
        return _PROJECT_ROOT_REFERENCE
    if path.startswith("${") or path.startswith("/") or _WINDOWS_DRIVE_PATH.match(path):
        return path
    return f"{_PROJECT_ROOT_REFERENCE}/{path}"


# --- Shared steps ------------------------------------------------------------


def _finish(
    context: _Context,
    configurations: Sequence[ImportedConfiguration],
    sources: Sequence[str],
    variables: Mapping[str, str],
    sysconfig_advice: str,
) -> ImportedProject:
    analyzed = _analyzed_configuration(context, configurations)
    project = ImportedProject(
        name=context.name,
        root=context.root,
        configurations=tuple(configurations),
        configuration=analyzed,
        sources=_unique(sources),
        variables=dict(variables),
    )
    project = _with_product_folders(project, context)
    # Only the analyzed configuration is built, so only its output is needed.
    missing_output = [
        configuration.name
        for configuration in configurations
        if analyzed in {None, configuration.name}
        and _lacks_sysconfig_output(context, configuration)
    ]
    if missing_output:
        context.warn(
            f"SysConfig output not found for {', '.join(missing_output)}; {sysconfig_advice}"
        )
    for name in sorted(project.used_variables() & project.variables.keys()):
        value = project.variables[name]
        if "${" not in value and _is_absolute(value) and not Path(value).exists():
            context.warn(
                f"variable {name} points to {value}, which does not exist on this computer"
            )
    return replace(project, warnings=tuple(context.warnings))


def _analyzed_configuration(
    context: _Context, configurations: Sequence[ImportedConfiguration]
) -> str | None:
    """The chosen configuration; without a choice, the first of ones alike that was built."""
    if len(configurations) < _CHOICE:
        return None
    alike = not configurations_differ(configurations)
    names = tuple(item.name for item in configurations)
    chosen = context.choose(context.name, names, alike=alike) if context.choose else None
    if chosen is not None or not alike:
        return chosen
    built = [item.name for item in configurations if not _lacks_sysconfig_output(context, item)]
    return (built or names)[0]


def _lacks_sysconfig_output(context: _Context, configuration: ImportedConfiguration) -> bool:
    return (
        _SYSCONFIG_INCLUDE in configuration.include_dirs
        and not (context.root / configuration.name / _SYSCONFIG_DIRECTORY).is_dir()
    )


def _with_product_folders(project: ImportedProject, context: _Context) -> ImportedProject:
    """Set the install folders the project uses to the installed products that fit."""
    variables = dict(project.variables)
    candidates: dict[str, tuple[InstalledProduct, ...]] = {}
    explained: set[str] = set()
    for variable in sorted((project.used_variables() & context.products.keys()) - variables.keys()):
        product = context.installed_product(variable)
        if product is not None:
            variables[variable] = product.root.as_posix()
            continue
        requirements = context.products[variable]
        any_version = ProductRequirement(requirements[0].name, None)
        same_name = matching_products(any_version, context.installed)
        context.warn(_missing_product(requirements, variable, same_name))
        explained.add(variable)
        if same_name:
            candidates[variable] = same_name
    unresolved = [
        requirements[0].name
        for variable, requirements in context.products.items()
        if variable not in explained and context.installed_product(variable) is None
    ]
    if unresolved:
        context.warn(
            f"the project uses CCS products ({', '.join(unresolved)}); include paths and "
            "symbols they add were not imported"
        )
    return replace(project, variables=variables, product_candidates=candidates)


def _same_release(first: ProductRequirement, second: ProductRequirement) -> bool:
    if first.version is None or second.version is None:
        return first.version is second.version
    return same_version(first.version, second.version)


def _missing_product(
    requirements: Sequence[ProductRequirement],
    variable: str,
    same_name: Sequence[InstalledProduct],
) -> str:
    if len(requirements) > 1:
        return (
            f"the build configurations use different versions of a CCS product "
            f"({', '.join(map(str, requirements))}) and {variable} has one value for all of "
            "them; set it to the one to use"
        )
    requirement = requirements[0]
    matches = matching_products(requirement, same_name)
    if len(matches) > 1:
        return (
            f"CCS product {requirement} is installed in more than one folder "
            f"({_listed(matches)}); set {variable} to the one CCS uses"
        )
    if same_name:
        return (
            f"CCS product {requirement} was not found; installed: {_listed(same_name)}; "
            f"set {variable} to the one to use, {_PRODUCT_ROOT_ADVICE}"
        )
    return (
        f"CCS product {requirement} was not found; set {variable} to its install folder, "
        f"{_PRODUCT_ROOT_ADVICE}"
    )


def _listed(products: Iterable[InstalledProduct]) -> str:
    return ", ".join(
        f"{product.name} {product.version} in {product.root.as_posix()}" for product in products
    )


def _add_variable(variables: dict[str, str], name: str, value: str, context: _Context) -> None:
    name = name.strip()
    if not VARIABLE_NAME.fullmatch(name):
        context.warn(f"variable '{name}' has a name ZeroRef cannot use; it was not imported")
        return
    value = _eclipse_references(value, value, context, configuration="")
    if not all(VARIABLE_NAME.fullmatch(used) for used in _ANY_REFERENCE.findall(value)):
        context.warn(
            f"variable {name} uses an Eclipse variable ZeroRef cannot resolve ({value}); "
            "it was not imported"
        )
        return
    first = variables.setdefault(name, value)
    if first != value:
        context.warn(f"variable {name} has two values ({first} and {value}); the first is used")


def _translated(
    texts: Iterable[str],
    context: _Context,
    configuration: str,
    *,
    macros: Mapping[str, str] | None = None,
    is_path: bool = True,
) -> list[str]:
    translated = (
        _translate(text, context, configuration, macros or {}, is_path=is_path) for text in texts
    )
    return [text for text in translated if text]


def _translate(
    text: str, context: _Context, configuration: str, macros: Mapping[str, str], *, is_path: bool
) -> str | None:
    """Turn a CCS setting into ZeroRef syntax; ``None`` if it cannot be imported."""
    original = text.strip()
    text = original
    if len(text) > 1 and text.startswith('"') and text.endswith('"'):
        text = text[1:-1]
    text = _with_macros(text, macros)
    if is_path:
        text = text.replace("\\", "/")
    text = _eclipse_references(text, original, context, configuration)
    for name in _ANY_REFERENCE.findall(text):
        if name.startswith(_COMPILER_VARIABLE_PREFIX):
            return None
        product_list = _PRODUCT_LIST_VARIABLE.fullmatch(name)
        if product_list is not None:
            product = product_list.group(1)
            # Measured with CCS 21 and C2000Ware: these add nothing to the compiler
            # command, which finds the product's headers through its install folder.
            if product and context.installed_product(install_dir_variable(product)):
                return None
            context.warn(
                f"{original} is set by a CCS product and was not imported; add what it "
                "stands for to include_dirs or defines"
            )
            return None
        if not VARIABLE_NAME.fullmatch(name):
            context.warn(f"{original} uses an Eclipse variable ZeroRef cannot resolve; skipped")
            return None
    if is_path and not text.startswith("${") and not _is_absolute(text):
        # CCS runs the compiler in the configuration's build folder, one level below
        # the project folder.
        inside = posixpath.normpath(posixpath.join(configuration, text))
        text = _from_project_root("" if inside == "." else inside)
    return text


def _eclipse_references(text: str, original: str, context: _Context, configuration: str) -> str:
    """Replace the Eclipse variables that have a ZeroRef equivalent."""
    text = text.replace("${ProjName}", context.name)
    if configuration:
        text = text.replace("${ConfigName}", configuration)
    text = text.replace("${BuildDirectory}", _BUILD_DIRECTORY_REFERENCE)
    text = _WORKSPACE_LOCATION.sub(
        lambda match: _workspace_location(match.group(1), original, context), text
    )
    text = _PARENT_REFERENCE.sub(
        lambda match: f"${{{match.group(2)}}}" + "/.." * int(match.group(1)), text
    )
    return _ENVIRONMENT_REFERENCE.sub(r"${\1}", text)


def _workspace_location(argument: str, original: str, context: _Context) -> str:
    project, _, rest = argument.partition("/")
    if project == context.name:
        base = _PROJECT_LOC_REFERENCE
    else:
        base = f"{_PROJECT_LOC_REFERENCE}/../{project}"
        context.warn(f"{original} refers to project {project}, assumed to be next to this one")
    return f"{base}/{rest}" if rest else base


def _with_abi(options: Sequence[str], output_format: str) -> tuple[str, ...]:
    """Add the ABI the output format implies; it decides whether ``__TI_EABI__`` is set."""
    abi = _ABI_BY_OUTPUT_FORMAT.get(output_format.strip().upper())
    if abi is None or any(option.startswith(_ABI_OPTION_PREFIX) for option in options):
        return _unique(options)
    return _unique([*options, f"{_ABI_OPTION_PREFIX}{abi}"])


def _pattern(path: str, *, is_folder: bool) -> str:
    """A glob for a path from a CCS project; CCS exclusions may already be globs."""
    text = path if _WILDCARDS & set(path) else escape_glob(path)
    return f"{text}/**" if is_folder else text


def _is_absolute(path: str) -> bool:
    return path.startswith("/") or _WINDOWS_DRIVE_PATH.match(path) is not None


def _unique(items: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(items))
