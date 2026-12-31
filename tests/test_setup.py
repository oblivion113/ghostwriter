from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SETUP = Path(__file__).resolve().parents[1] / "scripts" / "setup"


@pytest.fixture
def setup_env(tmp_path: Path) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uv = bin_dir / "uv"
    uv.write_text(
        """#!/bin/sh
case "$*" in
  'tool dir --bin') echo "$HOME/tools" ;;
  'python find '*) echo "$TEST_PYTHON" ;;
  'tool install --editable '*) echo "$*" >> "$HOME/installs" ;;
  *) echo "Unexpected uv invocation: $*" >&2; exit 1 ;;
esac
""",
        encoding="utf-8",
    )
    uv.chmod(0o755)
    return {
        "HOME": str(tmp_path),
        "SHELL": "/bin/zsh",
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "TEST_PYTHON": sys.executable,
    }


@pytest.mark.parametrize("location", ["bin", "tools"])
def test_setup_reuses_installed_commands(
    tmp_path: Path, setup_env: dict[str, str], location: str
) -> None:
    directory = tmp_path / location
    directory.mkdir(exist_ok=True)
    for name in ("ghostwriter", "ghostwriter-pi", "ghostwriter-agy", "ghostwriter-claude", "ghostwriter-edit"):
        (directory / name).symlink_to(sys.executable)

    for _ in range(2):
        result = subprocess.run(
            [SETUP, "--with", "pi", "--with", "antigravity"],
            env=setup_env,
            check=True,
            capture_output=True,
            text=True,
        )
        assert ("to PATH" in result.stderr) == (location == "tools")

    assert not (tmp_path / "installs").exists()
    assert not (tmp_path / ".zshrc").exists()
    assert (tmp_path / ".pi/agent/extensions/ghostwriter-prompt.ts").is_file()
    settings = tmp_path / ".gemini/antigravity-cli/settings.json"
    assert json.loads(settings.read_text())["editor"] == "ghostwriter-agy"


def test_setup_lists_without_installing_and_installs_on_first_use(
    tmp_path: Path, setup_env: dict[str, str]
) -> None:
    subprocess.run([SETUP, "--list"], env=setup_env, check=True)
    assert not (tmp_path / "installs").exists()
    subprocess.run([SETUP, "--skip-integrations"], env=setup_env, check=True)
    assert len((tmp_path / "installs").read_text().splitlines()) == 1
    assert not (tmp_path / ".zshrc").exists()
    assert not (tmp_path / ".gemini").exists()
