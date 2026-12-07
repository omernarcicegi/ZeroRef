"""Find the TI products, such as C2000Ware, that CCS would find on this computer."""

import json
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

# An SDK describes itself in sdk.json; older products and tools use product.json.
_METADATA_FILES = (".metadata/sdk.json", ".metadata/product.json")
# CCS installs products into its product folder or into a folder below it,
# such as C:/ti/c2000/C2000Ware_5_02_00_00.
_PRODUCT_FOLDERS = ("*", "*/*")
_WINDOWS_PLATFORM = "win32"
_WINDOWS_ROOT = Path("C:/ti")
_HOME_ROOT_NAME = "ti"
_APPLICATIONS_ROOT = Path("/Applications/ti")
_VERSION_SEPARATOR = "."
_PRODUCT_SEPARATOR = ":"
_VARIABLE_PREFIX = "COM_TI_"
_INSTALL_DIR_SUFFIX = "_INSTALL_DIR"
_NOT_IN_A_NAME = re.compile(r"[^A-Za-z0-9_]")


@dataclass(frozen=True, slots=True)
class InstalledProduct:
    name: str
    version: str
    root: Path


@dataclass(frozen=True, slots=True)
class ProductRequirement:
    """A product a CCS project builds with; without a version any version will do."""

    name: str
    version: str | None

    def __str__(self) -> str:
        return self.name if self.version is None else f"{self.name} {self.version}"


def parse_products(entries: Iterable[str]) -> tuple[ProductRequirement, ...]:
    """Read ``NAME:VERSION`` or ``NAME`` entries, as CCS lists a project's products."""
    requirements: list[ProductRequirement] = []
    for entry in entries:
        name, separator, version = entry.strip().partition(_PRODUCT_SEPARATOR)
        if name.strip():
            requirements.append(
                ProductRequirement(name.strip(), version.strip() if separator else None)
            )
    return tuple(requirements)


def default_product_roots() -> tuple[Path, ...]:
    """The folders CCS installs products into by default."""
    if sys.platform == _WINDOWS_PLATFORM:
        return (_WINDOWS_ROOT,)
    return (Path.home() / _HOME_ROOT_NAME, _APPLICATIONS_ROOT)


def find_installed_products(roots: Iterable[Path]) -> tuple[InstalledProduct, ...]:
    """Products whose metadata is in a folder of a root or one level deeper.

    A folder inside a product found one level up holds a tool of that product.
    """
    found: dict[Path, InstalledProduct] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for pattern in _PRODUCT_FOLDERS:
            for folder in root.resolve().glob(pattern):
                if folder in found or folder.parent in found:
                    continue
                if (product := _read_product(folder)) is not None:
                    found[folder] = product
    return tuple(sorted(found.values(), key=lambda product: product.root.as_posix()))


def same_version(first: str, second: str) -> bool:
    """True when the versions name the same release, such as ``26.1.0.00`` and ``26.01``."""
    return _version_key(first) == _version_key(second)


def matching_products(
    requirement: ProductRequirement, installed: Iterable[InstalledProduct]
) -> tuple[InstalledProduct, ...]:
    """The installed products a requirement can use."""
    return tuple(
        product
        for product in installed
        if product.name.casefold() == requirement.name.casefold()
        and (requirement.version is None or same_version(product.version, requirement.version))
    )


def install_dir_variable(name: str) -> str:
    """The variable CCS sets to the install folder of a product."""
    return f"{_VARIABLE_PREFIX}{_NOT_IN_A_NAME.sub('_', name).upper()}{_INSTALL_DIR_SUFFIX}"


def _read_product(folder: Path) -> InstalledProduct | None:
    metadata = next((folder / name for name in _METADATA_FILES if (folder / name).is_file()), None)
    if metadata is None:
        return None
    try:
        content = json.loads(metadata.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        # CCS cannot read such a product either, so it is not one the project builds with.
        return None
    if not isinstance(content, dict):
        return None
    name, version = content.get("name"), content.get("version")
    if not isinstance(name, str) or not isinstance(version, str) or not name or not version:
        return None
    return InstalledProduct(name, version, folder)


def _version_key(version: str) -> tuple[int | str, ...]:
    parts: list[int | str] = [
        int(part) if part.isdigit() else part.casefold()
        for part in version.strip().split(_VERSION_SEPARATOR)
    ]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)
