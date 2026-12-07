import json
import sys
from pathlib import Path

import pytest

from zeroref.config.products import (
    InstalledProduct,
    ProductRequirement,
    default_product_roots,
    find_installed_products,
    install_dir_variable,
    matching_products,
    parse_products,
    same_version,
)


def install(
    root: Path,
    folder: str,
    name: str = "C2000WARE",
    version: str = "26.01.00.00",
    *,
    metadata: str = "sdk.json",
) -> Path:
    product = root / folder
    (product / ".metadata").mkdir(parents=True)
    content = json.dumps({"name": name, "version": version, "includePaths": [".."]})
    (product / ".metadata" / metadata).write_text(content, encoding="utf-8")
    return product


def test_products_of_a_project_are_parsed() -> None:
    assert parse_products(["sysconfig:1.20.0", " C2000WARE:5.02.00.00 ", "", "TIRTOS"]) == (
        ProductRequirement("sysconfig", "1.20.0"),
        ProductRequirement("C2000WARE", "5.02.00.00"),
        ProductRequirement("TIRTOS", None),
    )


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("26.1.0.00", "26.01.00.00", True),
        ("5.2", "5.02.00.00", True),
        ("26.1", "26.2", False),
        ("1.20.0.LTS", "1.20.0.lts", True),
        ("1.20.0.LTS", "1.20.0", False),
        ("1.\u00b2", "1.\u00b2", True),
    ],
)
def test_versions_compare_by_their_numbers(first: str, second: str, expected: bool) -> None:
    assert same_version(first, second) is expected


def test_install_folder_variable_is_named_as_ccs_names_it() -> None:
    assert install_dir_variable("C2000WARE") == "COM_TI_C2000WARE_INSTALL_DIR"
    assert install_dir_variable("sysconfig") == "COM_TI_SYSCONFIG_INSTALL_DIR"


def test_products_are_found_directly_and_one_folder_deeper(tmp_path: Path) -> None:
    latest = install(tmp_path, "C2000Ware_26_01_00_00")
    older = install(tmp_path, "c2000/C2000Ware_5_02_00_00", version="5.02.00.00")
    tool = install(tmp_path, "tool_1", name="CMD Tool", version="2.0.0", metadata="product.json")

    assert find_installed_products([tmp_path]) == (
        InstalledProduct("C2000WARE", "26.01.00.00", latest),
        InstalledProduct("C2000WARE", "5.02.00.00", older),
        InstalledProduct("CMD Tool", "2.0.0", tool),
    )


def test_tool_inside_a_product_is_part_of_it(tmp_path: Path) -> None:
    product = install(tmp_path, "C2000Ware_26_01_00_00")
    install(product, "kernel", name="FREERTOS Tool", version="0.0.1", metadata="product.json")

    assert [item.root for item in find_installed_products([tmp_path])] == [product]


def test_root_that_is_a_product_is_found_once_with_its_tools(tmp_path: Path) -> None:
    product = install(tmp_path, "c2000/C2000Ware_26_01_00_00")
    install(product, "kernel", name="FREERTOS Tool", version="0.0.1", metadata="product.json")

    found = find_installed_products([product, tmp_path])

    assert [item.root for item in found] == [product]


@pytest.mark.skipif(sys.platform == "win32", reason="folder permissions are POSIX modes")
def test_folder_that_cannot_be_read_is_skipped(tmp_path: Path) -> None:
    product = install(tmp_path, "C2000Ware_26_01_00_00")
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        found = find_installed_products([tmp_path])
    finally:
        locked.chmod(0o700)

    assert [item.root for item in found] == [product]


@pytest.mark.skipif(sys.platform == "win32", reason="folder permissions are POSIX modes")
def test_root_below_a_folder_that_cannot_be_searched_is_skipped(tmp_path: Path) -> None:
    locked = tmp_path / "locked"
    (locked / "ti").mkdir(parents=True)
    locked.chmod(0)
    try:
        found = find_installed_products([locked / "ti"])
    finally:
        locked.chmod(0o700)

    assert found == ()


def test_sdk_metadata_wins_over_product_metadata(tmp_path: Path) -> None:
    product = install(tmp_path, "C2000Ware_26_01_00_00")
    (product / ".metadata" / "product.json").write_text(
        json.dumps({"name": "OTHER", "version": "1.0"}), encoding="utf-8"
    )

    assert [item.name for item in find_installed_products([tmp_path])] == ["C2000WARE"]


def test_metadata_with_a_byte_order_mark_is_read(tmp_path: Path) -> None:
    product = install(tmp_path, "C2000Ware_26_01_00_00")
    metadata = product / ".metadata" / "sdk.json"
    metadata.write_text(metadata.read_text(encoding="utf-8"), encoding="utf-8-sig")

    assert len(find_installed_products([tmp_path])) == 1


@pytest.mark.parametrize(
    "content",
    ["{not json", json.dumps({"version": "1.0"}), json.dumps({"name": "X"}), "[]", "\xff"],
)
def test_unreadable_or_incomplete_metadata_is_skipped(tmp_path: Path, content: str) -> None:
    product = install(tmp_path, "broken")
    (product / ".metadata" / "sdk.json").write_bytes(content.encode("latin-1"))

    assert find_installed_products([tmp_path]) == ()


def test_a_root_given_twice_or_missing_finds_each_product_once(tmp_path: Path) -> None:
    install(tmp_path, "C2000Ware_26_01_00_00")

    found = find_installed_products([tmp_path, tmp_path / ".", tmp_path / "missing"])

    assert len(found) == 1


def test_matching_products_follow_the_name_and_the_version(tmp_path: Path) -> None:
    latest = InstalledProduct("C2000WARE", "26.01.00.00", tmp_path / "a")
    older = InstalledProduct("C2000WARE", "5.02.00.00", tmp_path / "b")
    other = InstalledProduct("TIRTOS", "5.02.00.00", tmp_path / "c")
    installed = (latest, older, other)

    assert matching_products(ProductRequirement("c2000ware", "26.1.0.00"), installed) == (latest,)
    assert matching_products(ProductRequirement("C2000WARE", None), installed) == (latest, older)
    assert matching_products(ProductRequirement("C2000WARE", "6.00"), installed) == ()


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        ("win32", (Path("C:/ti"),)),
        ("darwin", (Path.home() / "ti", Path("/Applications/ti"))),
        ("linux", (Path.home() / "ti", Path("/Applications/ti"))),
    ],
)
def test_default_roots_are_where_ccs_installs_products(
    monkeypatch: pytest.MonkeyPatch, platform: str, expected: tuple[Path, ...]
) -> None:
    monkeypatch.setattr(sys, "platform", platform)

    assert default_product_roots() == expected
