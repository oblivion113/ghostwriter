from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .app import GhostwriterApp

__all__ = [
    "GhostwriterApp",
    "main",
    "main_antigravity_edit",
    "main_claude_edit",
    "main_edit",
    "main_pi_edit",
]


def __getattr__(name: str) -> object:
    if name == "GhostwriterApp":
        from .app import GhostwriterApp

        return GhostwriterApp
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _ensure_tty_stdio() -> None:
    """Rebind non-TTY stderr/stdin to the controlling terminal for TUI rendering.

    Textual renders to stderr (fd 2) and reads input from stdin (fd 0). External
    $EDITOR runners (such as Go/Bubble Tea CLIs) often attach stdin/stdout to the
    terminal while capturing stderr in a pipe, causing Textual to render invisibly
    into the pipe and eventually hang.
    """
    if os.name == "nt":
        return
    try:
        stderr_fd = sys.__stderr__.fileno()
        stdout_fd = sys.__stdout__.fileno()
        stdin_fd = sys.__stdin__.fileno()
    except (AttributeError, OSError, ValueError):
        return

    stderr_tty = os.isatty(stderr_fd)
    stdin_tty = os.isatty(stdin_fd)
    if stderr_tty and stdin_tty:
        return

    if not stderr_tty and os.isatty(stdout_fd):
        os.dup2(stdout_fd, stderr_fd)
        stderr_tty = True

    if not stderr_tty or not stdin_tty:
        try:
            tty_fd = os.open("/dev/tty", os.O_RDWR)
        except OSError:
            return
        try:
            if not stderr_tty:
                os.dup2(tty_fd, stderr_fd)
            if not stdin_tty:
                os.dup2(tty_fd, stdin_fd)
        finally:
            os.close(tty_fd)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="ghostwriter",
        description=(
            "Compose and rewrite prompts for coding CLIs; supports $EDITOR (Ctrl+G) "
            "mode for Claude Code, Pi, and Antigravity CLI, plus standalone clipboard copy."
        ),
    )
    parser.add_argument(
        "--edit",
        type=Path,
        default=None,
        metavar="FILE",
        help="Edit FILE as an external $EDITOR (via Ctrl+G in Claude Code, Pi, or other CLIs)",
    )
    parser.add_argument(
        "--caller",
        type=str,
        default=None,
        metavar="NAME",
        help="Identify the calling CLI in $EDITOR mode (for example: claude, pi, antigravity)",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        help="Files, folders, or images to attach when the composer opens",
    )
    args = parser.parse_args()
    _ensure_tty_stdio()
    from .app import GhostwriterApp

    GhostwriterApp(
        initial_paths=args.paths,
        edit_path=args.edit,
        edit_caller=args.caller,
    ).run()


def _run_editor_wrapper(prog: str, caller: str | None) -> None:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Single-command $EDITOR entry point for Ghostwriter.",
    )
    parser.add_argument("file", type=Path, help="Temporary file passed by the calling CLI")
    args = parser.parse_args()
    _ensure_tty_stdio()
    from .app import GhostwriterApp

    GhostwriterApp(edit_path=args.file, edit_caller=caller).run()


def main_edit() -> None:
    _run_editor_wrapper("ghostwriter-edit", None)


def _resolve_regular_editor(fallbacks: Sequence[list[str]]) -> list[str] | None:
    """Return $EDITOR or the first available fallback; never Ghostwriter itself."""
    try:
        env_editor = shlex.split(os.environ.get("EDITOR", ""))
    except ValueError:
        env_editor = []
    for command in (env_editor, *fallbacks):
        if not command or Path(command[0]).name.startswith("ghostwriter"):
            continue
        if executable := shutil.which(command[0]):
            return [executable, *command[1:]]
    return None


def _is_antigravity_prompt(path: Path) -> bool:
    return path.name.lower().startswith(("antigravity-prompt-", "jetski-prompt-"))


def main_antigravity_edit() -> None:
    # Antigravity CLI has a single editor setting, so everything except its prompt is passed on.
    if len(sys.argv) == 2 and not sys.argv[1].startswith("-"):
        path = Path(sys.argv[1])
        if not _is_antigravity_prompt(path):
            fallbacks = (["edit"], ["notepad"]) if os.name == "nt" else (["vim"], ["vi"])
            editor = _resolve_regular_editor(fallbacks)
            if editor is None:
                sys.exit("ghostwriter-agy: no regular editor found; set EDITOR")
            sys.exit(subprocess.run([*editor, str(path)], check=False).returncode)
    _run_editor_wrapper("ghostwriter-agy", None)


def _claude_fallback_editors(path: Path) -> tuple[list[str], ...]:
    from .integrations import default_claude_dir

    # Claude Code reads a plan back when the editor exits, so VS Code must wait for the tab.
    vscode = ["code", "-w"] if path.parent == default_claude_dir() / "plans" else ["code"]
    return (vscode, ["vi"])


def main_claude_edit() -> None:
    # Claude Code has a single editor setting, so everything except its prompt is passed on.
    if len(sys.argv) == 2 and not sys.argv[1].startswith("-"):
        path = Path(sys.argv[1])
        if not path.name.startswith("claude-prompt-"):
            editor = _resolve_regular_editor(_claude_fallback_editors(path))
            if editor is None:
                sys.exit("ghostwriter-claude: no regular editor found; set EDITOR")
            sys.exit(subprocess.run([*editor, str(path)], check=False).returncode)
    _run_editor_wrapper("ghostwriter-claude", None)


def main_pi_edit() -> None:
    # Older Pi shell wrappers also expose this command to child processes such as Git.
    if len(sys.argv) == 2 and not sys.argv[1].startswith("-"):
        path = Path(sys.argv[1])
        if path.name != "prompt.md" or not path.parent.name.startswith("pi-editor-"):
            fallbacks = (["notepad"],) if os.name == "nt" else (["nano"], ["vi"])
            editor = _resolve_regular_editor(fallbacks)
            if editor is None:
                sys.exit("ghostwriter-pi: no regular editor found; set EDITOR")
            sys.exit(subprocess.run([*editor, str(path)], check=False).returncode)
    _run_editor_wrapper("ghostwriter-pi", "pi")
