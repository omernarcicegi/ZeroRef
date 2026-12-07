import shutil
import subprocess
import sys
from pathlib import Path

from zeroref.config.loader import load_config

FIXTURES = Path(__file__).parents[1] / "fixtures" / "ccs"


def test_init_from_ccs_creates_a_loadable_configuration(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    shutil.copytree(FIXTURES / "workspace", workspace)

    result = subprocess.run(
        [
            *(sys.executable, "-m", "zeroref", "init", "--from-ccs", "cpu1_app", "cm_app"),
            *("--configuration", "CPU1_FLASH"),
        ],
        cwd=workspace,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    config = load_config(workspace / "zeroref.toml")
    assert [project.name for project in config.projects] == ["cpu1_app", "cm_app"]


def test_init_and_analyze_a_plain_source_tree(tmp_path: Path) -> None:
    (tmp_path / "main.c").write_text(
        "int g_unused;\nint main(void) { return 0; }\n", encoding="utf-8"
    )

    def zeroref(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "zeroref", *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    init = zeroref("init")
    analyze = zeroref("analyze")

    assert init.returncode == 0, init.stderr
    assert analyze.returncode == 1, analyze.stderr
    assert "main.c:1:5: warning: global variable 'g_unused' is never used" in analyze.stdout
