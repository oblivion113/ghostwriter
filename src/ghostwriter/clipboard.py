from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Sequence


def _clipboard_commands() -> Sequence[list[str]]:
    if sys.platform == "darwin":
        return (["pbcopy"],)
    if sys.platform == "win32":
        return (["clip"],)
    return (
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
    )


def copy_to_system_clipboard(text: str) -> bool:
    """Copy text to the OS clipboard using a native utility; return True on success."""
    data = text.encode("utf-8")
    for command in _clipboard_commands():
        executable = shutil.which(command[0])
        if executable is None:
            continue
        try:
            result = subprocess.run(
                [executable, *command[1:]],
                input=data,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=3,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            return True
    return False
