from __future__ import annotations

import argparse
from pathlib import Path

from .app import GhostwriterApp

__all__ = ["GhostwriterApp", "main"]


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="ghostwriter",
        description="Compose and rewrite prompts for coding CLIs; supports Pi injection, clipboard copy, and $EDITOR mode.",
    )
    parser.add_argument(
        "--edit",
        type=Path,
        default=None,
        metavar="FILE",
        help="Edit FILE as an external $EDITOR (for example via Ctrl+G in Antigravity CLI)",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        help="Files, folders, or images to attach when the composer opens",
    )
    args = parser.parse_args()
    GhostwriterApp(initial_paths=args.paths, edit_path=args.edit).run()
