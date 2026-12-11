from __future__ import annotations

import argparse
from pathlib import Path

from .app import GhostwriterApp

__all__ = ["GhostwriterApp", "main"]


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="ghostwriter",
        description="Compose and rewrite prompts for coding CLIs; optional Pi editor injection.",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        help="Files, folders, or images to attach when the composer opens",
    )
    args = parser.parse_args()
    GhostwriterApp(initial_paths=args.paths).run()
