from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize(
    ("file", "editor", "available", "expected"),
    [
        ("/tmp/antigravity-prompt-1234.txt", "nvim", {"nvim", "vim", "vi"}, None),
        ("/tmp/jetski-prompt-5678.txt", "nvim", {"nvim", "vim", "vi"}, None),
        (
            "/home/u/.gemini/antigravity-cli/keybindings.json",
            "nvim",
            {"nvim", "vim", "vi"},
            ["/bin/nvim", "/home/u/.gemini/antigravity-cli/keybindings.json"],
        ),
        (
            "/home/u/.gemini/antigravity-cli/brain/1/implementation_plan.md",
            "code --wait",
            {"code", "vim", "vi"},
            ["/bin/code", "--wait", "/home/u/.gemini/antigravity-cli/brain/1/implementation_plan.md"],
        ),
        (
            "/tmp/project-setup-1/setup.sh",
            "",
            {"vim", "vi"},
            ["/bin/vim", "/tmp/project-setup-1/setup.sh"],
        ),
        (
            "/repo/README.md",
            "wellspring-agy",
            {"vim", "vi"},
            ["/bin/vim", "/repo/README.md"],
        ),
        (
            "/repo/README.md",
            "",
            {"vi"},
            ["/bin/vi", "/repo/README.md"],
        ),
    ],
)
def test_antigravity_entry_point_sends_only_prompts_to_wellspring(
    monkeypatch: pytest.MonkeyPatch,
    file: str,
    editor: str,
    available: set[str],
    expected: list[str] | None,
) -> None:
    import wellspring

    composed: list[str] = []
    launched: list[list[str]] = []

    def fake_run(command: list[str], *, check: bool) -> SimpleNamespace:
        launched.append(command)
        return SimpleNamespace(returncode=5)

    monkeypatch.setenv("EDITOR", editor)
    monkeypatch.setattr("wellspring.os.name", "posix")
    monkeypatch.setattr("sys.argv", ["wellspring-agy", file])
    monkeypatch.setattr(
        "wellspring.shutil.which",
        lambda name: f"/bin/{name}" if name in available else None,
    )
    monkeypatch.setattr("wellspring.subprocess.run", fake_run)
    monkeypatch.setattr(
        "wellspring._run_editor_wrapper", lambda prog, caller: composed.append(prog)
    )

    if expected is None:
        wellspring.main_antigravity_edit()
        assert composed == ["wellspring-agy"] and launched == []
    else:
        with pytest.raises(SystemExit) as exit_info:
            wellspring.main_antigravity_edit()
        assert exit_info.value.code == 5
        assert composed == [] and launched == [expected]


@pytest.mark.parametrize(
    ("file", "editor", "expected"),
    [
        ("/tmp/claude-prompt-1.md", "nvim", None),
        ("/cfg/plans/plan.md", "nvim", ["/bin/nvim", "/cfg/plans/plan.md"]),
        ("/cfg/plans/plan.md", "", ["/bin/code", "-w", "/cfg/plans/plan.md"]),
        ("/repo/CLAUDE.md", "nvim -p", ["/bin/nvim", "-p", "/repo/CLAUDE.md"]),
        ("/repo/CLAUDE.md", "", ["/bin/code", "/repo/CLAUDE.md"]),
        ("/repo/CLAUDE.md", "wellspring-claude", ["/bin/code", "/repo/CLAUDE.md"]),
    ],
)
def test_claude_entry_point_sends_only_prompts_to_wellspring(
    monkeypatch: pytest.MonkeyPatch, file: str, editor: str, expected: list[str] | None
) -> None:
    import wellspring

    composed: list[str] = []
    launched: list[list[str]] = []

    def fake_run(command: list[str], *, check: bool) -> SimpleNamespace:
        launched.append(command)
        return SimpleNamespace(returncode=3)

    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/cfg")
    monkeypatch.setenv("EDITOR", editor)
    monkeypatch.setattr("sys.argv", ["wellspring-claude", file])
    monkeypatch.setattr("wellspring.shutil.which", lambda name: f"/bin/{name}")
    monkeypatch.setattr("wellspring.subprocess.run", fake_run)
    monkeypatch.setattr(
        "wellspring._run_editor_wrapper", lambda prog, caller: composed.append(prog)
    )

    if expected is None:
        wellspring.main_claude_edit()
        assert composed == ["wellspring-claude"] and launched == []
    else:
        with pytest.raises(SystemExit) as exit_info:
            wellspring.main_claude_edit()
        assert exit_info.value.code == 3
        assert composed == [] and launched == [expected]


@pytest.mark.parametrize(
    ("file", "editor", "expected"),
    [
        ("/tmp/pi-editor-abc123/prompt.md", "nvim", None),
        ("/repo/prompt.md", "code --wait", ["/bin/code", "--wait"]),
        ("/tmp/pi-editor-abc123/other.md", "nvim", ["/bin/nvim"]),
        ("/repo/.git/COMMIT_EDITMSG", "wellspring-pi", ["/bin/nano"]),
    ],
)
def test_pi_entry_point_protects_non_prompt_files(
    monkeypatch: pytest.MonkeyPatch, file: str, editor: str, expected: list[str] | None
) -> None:
    import wellspring

    monkeypatch.setenv("EDITOR", editor)
    monkeypatch.setattr("sys.argv", ["wellspring-pi", file])
    monkeypatch.setattr("wellspring.shutil.which", lambda name: f"/bin/{name}")
    composed = []
    monkeypatch.setattr(
        wellspring, "_run_editor_wrapper", lambda prog, caller: composed.append((prog, caller))
    )

    def fake_run(command: list[str], *, check: bool) -> SimpleNamespace:
        assert expected is not None and command == [*expected, file]
        return SimpleNamespace(returncode=4)

    monkeypatch.setattr("wellspring.subprocess.run", fake_run)
    if expected is None:
        wellspring.main_pi_edit()
        assert composed == [("wellspring-pi", "pi")]
    else:
        with pytest.raises(SystemExit) as exit_info:
            wellspring.main_pi_edit()
        assert exit_info.value.code == 4 and not composed


def test_ensure_tty_stdio_rebinds_piped_stderr_to_stdout_tty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from wellspring import _ensure_tty_stdio

    duped: list[tuple[int, int]] = []
    monkeypatch.setattr("wellspring.os.name", "posix")
    monkeypatch.setattr("wellspring.os.isatty", lambda fd: fd in {0, 1})
    monkeypatch.setattr("wellspring.os.dup2", lambda src, dst: duped.append((src, dst)))

    class FakeStream:
        def __init__(self, fd: int) -> None:
            self._fd = fd

        def fileno(self) -> int:
            return self._fd

    monkeypatch.setattr("wellspring.sys.__stdin__", FakeStream(0))
    monkeypatch.setattr("wellspring.sys.__stdout__", FakeStream(1))
    monkeypatch.setattr("wellspring.sys.__stderr__", FakeStream(2))

    _ensure_tty_stdio()

    assert duped == [(1, 2)]


def test_app_import_defers_heavy_and_modal_modules() -> None:
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, wellspring.config; "
                "assert 'textual' not in sys.modules; "
                "import wellspring.app; "
                "assert 'httpx' not in sys.modules; "
                "assert 'PIL' not in sys.modules; "
                "assert 'wellspring.screens' not in sys.modules; "
                "assert 'wellspring.rewrite.screens' not in sys.modules; "
                "from wellspring import WellspringApp; "
                "assert WellspringApp is wellspring.app.WellspringApp"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr
