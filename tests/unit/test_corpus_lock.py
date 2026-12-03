import re
import tomllib
from pathlib import Path
from typing import Any

import pytest

LOCK_FILE = Path(__file__).resolve().parents[1] / "corpus" / "corpus.lock.toml"
COMMIT_SHA = re.compile(r"[0-9a-f]{40}")
MINIMUM_EXAMPLE_GROUPS = 10
REQUIRED_CORES = {"c28x", "cla", "cm"}


@pytest.fixture(scope="module")
def lock() -> dict[str, Any]:
    with LOCK_FILE.open("rb") as handle:
        return tomllib.load(handle)


def test_lock_pins_an_exact_commit(lock: dict[str, Any]) -> None:
    assert COMMIT_SHA.fullmatch(lock["commit"])


def test_lock_uses_https_repository(lock: dict[str, Any]) -> None:
    assert lock["repository"].startswith("https://")


def test_lock_carries_a_license_note(lock: dict[str, Any]) -> None:
    assert "never redistributed" in lock["license_note"]


def test_lock_selects_enough_example_groups(lock: dict[str, Any]) -> None:
    assert len(lock["example_group"]) >= MINIMUM_EXAMPLE_GROUPS


def test_every_example_group_is_inside_a_sparse_path(lock: dict[str, Any]) -> None:
    sparse_paths = lock["sparse_paths"]

    outside = [
        group["path"]
        for group in lock["example_group"]
        if not any(group["path"].startswith(f"{sparse}/") for sparse in sparse_paths)
    ]

    assert outside == []


def test_example_groups_cover_every_core(lock: dict[str, Any]) -> None:
    covered = {core for group in lock["example_group"] for core in group["cores"]}

    assert covered >= REQUIRED_CORES


def test_example_groups_are_unique_and_described(lock: dict[str, Any]) -> None:
    paths = [group["path"] for group in lock["example_group"]]

    assert len(paths) == len(set(paths))
    assert all(group["purpose"].strip() for group in lock["example_group"])


def test_groups_no_longer_claim_a_complete_parse(lock: dict[str, Any]) -> None:
    # SysConfig examples sit in every kind of group, so a group-wide flag was wrong.
    assert [
        group["path"] for group in lock["example_group"] if "expect_complete_parse" in group
    ] == []


def test_known_missing_headers_belong_to_example_projects(lock: dict[str, Any]) -> None:
    groups = [group["path"] for group in lock["example_group"]]

    strays = [
        entry["spec"]
        for entry in lock["known_missing"]
        if not entry["spec"].endswith(".projectspec")
        or not any(entry["spec"].startswith(f"{group}/") for group in groups)
    ]

    assert strays == []


def test_known_missing_entries_are_unique_and_name_headers(lock: dict[str, Any]) -> None:
    specs = [entry["spec"] for entry in lock["known_missing"]]

    assert len(specs) == len(set(specs))
    assert all(
        entry["headers"] and len(set(entry["headers"])) == len(entry["headers"])
        for entry in lock["known_missing"]
    )
