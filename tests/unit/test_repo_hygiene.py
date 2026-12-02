import codecs
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_repo_hygiene.py"

# Forbidden values are built at runtime so this test file passes the scan itself.
FORBIDDEN_WORD = codecs.decode("pynhqr", "rot13")
FORBIDDEN_TRAILER = codecs.decode("Pb-Nhguberq-Ol", "rot13")
LOCAL_ONLY_FILE = codecs.decode("ceq.zq", "rot13")


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def commit_file(repo: Path, name: str, content: str, message: str = "feat: add file") -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", message)


def run_check(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--repo", str(repo)],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.name", "Test User")
    git(tmp_path, "config", "user.email", "test@example.com")
    git(tmp_path, "config", "commit.gpgsign", "false")
    commit_file(tmp_path, "README.md", "# Project\n", message="chore: initial commit")
    return tmp_path


def test_clean_repository_passes(repo: Path) -> None:
    result = run_check(repo)

    assert result.returncode == 0, result.stdout + result.stderr


def test_forbidden_word_in_tracked_file_fails(repo: Path) -> None:
    commit_file(repo, "src/module.py", f"# written with {FORBIDDEN_WORD.upper()}\n")

    result = run_check(repo)

    assert result.returncode == 1
    assert "src/module.py:1" in result.stdout


def test_forbidden_trailer_in_commit_message_fails(repo: Path) -> None:
    message = f"feat: add docs\n\n{FORBIDDEN_TRAILER}: Someone <someone@example.com>"
    commit_file(repo, "docs.md", "text\n", message=message)

    result = run_check(repo)

    assert result.returncode == 1
    assert "commit" in result.stdout


def test_tracked_local_only_file_fails(repo: Path) -> None:
    commit_file(repo, LOCAL_ONLY_FILE, "plan\n")

    result = run_check(repo)

    assert result.returncode == 1
    assert LOCAL_ONLY_FILE in result.stdout


def test_untracked_forbidden_content_is_ignored(repo: Path) -> None:
    (repo / "notes.txt").write_text(f"{FORBIDDEN_WORD}\n", encoding="utf-8")

    result = run_check(repo)

    assert result.returncode == 0, result.stdout + result.stderr


def test_missing_repository_reports_error(tmp_path: Path) -> None:
    result = run_check(tmp_path / "does-not-exist")

    assert result.returncode == 2
    assert "error:" in result.stderr
