from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from wellspring.delivery import EditorSession, copy_to_system_clipboard, detect_editor_caller
from wellspring.model import Attachment, Draft


@pytest.mark.parametrize(
    ("path", "explicit", "expected"),
    [
        (Path("/tmp/claude-prompt-1.md"), None, "Claude Code"),
        (Path("/tmp/antigravity-prompt-1.txt"), None, "Antigravity"),
        (Path("/tmp/jetski-prompt-2.txt"), None, "Antigravity"),
        (Path("/tmp/pi-editor-abc/prompt.md"), None, "Pi"),
        (Path("/tmp/notes.md"), None, "External Editor"),
        (Path("/tmp/any.txt"), "agy", "Antigravity"),
        (Path("/tmp/any.txt"), "claude-code", "Claude Code"),
        (Path("/tmp/any.txt"), "pi", "Pi"),
        (Path("/tmp/any.txt"), "Custom CLI", "Custom CLI"),
    ],
)
def test_detect_editor_caller(path: Path, explicit: str | None, expected: str) -> None:
    assert detect_editor_caller(path, explicit) == expected


def test_editor_session_formats_skills_by_caller_and_writes_atomically(tmp_path: Path) -> None:
    target = tmp_path / "claude-prompt-1.md"
    attached = tmp_path / "main.py"
    attached.touch()
    draft = Draft(
        text="Use /skill:review on @main.py",
        attachments=[Attachment("file", str(attached), editor_path="main.py")],
    )

    claude = EditorSession.create(target, cwd=tmp_path)
    assert claude.caller == "Claude Code"
    output = claude.serialize(draft)
    assert output == "Use /review on @main.py"

    claude.write(output)
    assert target.read_text(encoding="utf-8") == output

    pi = EditorSession.create(tmp_path / "pi-editor-1" / "prompt.md", cwd=tmp_path)
    assert pi.serialize(draft) == "Use /skill:review on @main.py"


def test_copy_to_system_clipboard_uses_available_native_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[list[str], bytes]] = []
    monkeypatch.setattr("wellspring.delivery.sys.platform", "linux")
    monkeypatch.setattr(
        "wellspring.delivery.shutil.which",
        lambda name: "/usr/bin/xclip" if name == "xclip" else None,
    )

    def fake_run(cmd: list[str], *, input: bytes, **kwargs: object) -> subprocess.CompletedProcess:
        calls.append((cmd, input))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr("wellspring.delivery.subprocess.run", fake_run)

    assert copy_to_system_clipboard("hello") is True
    assert calls == [(["/usr/bin/xclip", "-selection", "clipboard"], b"hello")]
