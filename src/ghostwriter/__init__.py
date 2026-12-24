from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .app import GhostwriterApp

__all__ = [
    "GhostwriterApp",
    "main",
    "main_antigravity_edit",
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
            "mode for Pi and Antigravity CLI, plus standalone clipboard copy."
        ),
    )
    parser.add_argument(
        "--edit",
        type=Path,
        default=None,
        metavar="FILE",
        help="Edit FILE as an external $EDITOR (via Ctrl+G in Pi, Antigravity CLI, or other CLIs)",
    )
    parser.add_argument(
        "--caller",
        type=str,
        default=None,
        metavar="NAME",
        help="Identify the calling CLI in $EDITOR mode (for example: pi, antigravity)",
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


def main_antigravity_edit() -> None:
    _run_editor_wrapper("ghostwriter-agy", "antigravity")


def main_pi_edit() -> None:
    _run_editor_wrapper("ghostwriter-pi", "pi")
