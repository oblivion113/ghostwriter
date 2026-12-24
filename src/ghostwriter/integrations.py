from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

_PI_BLOCK_START = "# >>> ghostwriter pi >>>"
_PI_BLOCK_END = "# <<< ghostwriter pi <<<"
_PI_BLOCK_PATTERN = re.compile(
    rf"\n?{re.escape(_PI_BLOCK_START)}\n.*?\n{re.escape(_PI_BLOCK_END)}\n?",
    re.DOTALL,
)


@dataclass(frozen=True, slots=True)
class HarnessStatus:
    id: str
    name: str
    detected: bool
    configured: bool
    summary: str
    detail: str


class HarnessIntegration(Protocol):
    """Contract for optional coding-tool integrations managed from setup or Settings."""

    @property
    def id(self) -> str: ...

    @property
    def name(self) -> str: ...

    @property
    def summary(self) -> str: ...

    def detect(self) -> HarnessStatus: ...

    def configure(self) -> str: ...

    def unconfigure(self) -> str: ...


def _default_pi_agent_dir() -> Path:
    configured = os.environ.get("PI_AGENT_DIR", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".pi" / "agent"


def default_skill_directories() -> tuple[Path, ...]:
    return (_default_pi_agent_dir() / "skills", Path.home() / ".gemini/config/skills")


def _default_antigravity_settings_path() -> Path:
    return Path.home() / ".gemini" / "antigravity-cli" / "settings.json"


def _detect_shell_name(shell: str | None = None) -> str:
    raw = (shell or os.environ.get("SHELL", "")).strip()
    name = Path(raw).name.lower() if raw else ""
    if name in {"zsh", "bash", "fish"}:
        return name
    return "zsh" if sys.platform == "darwin" else "bash"


def _default_shell_profile_path(shell_name: str) -> Path:
    home = Path.home()
    if shell_name == "zsh":
        zdotdir = os.environ.get("ZDOTDIR", "").strip()
        base = Path(zdotdir).expanduser() if zdotdir else home
        return base / ".zshrc"
    if shell_name == "fish":
        return home / ".config" / "fish" / "config.fish"
    if shell_name == "bash":
        if sys.platform == "darwin" and (home / ".bash_profile").exists() and not (home / ".bashrc").exists():
            return home / ".bash_profile"
        return home / ".bashrc"
    return home / ".profile"


def _atomic_write_text(
    path: Path,
    content: str,
    *,
    default_mode: int = 0o600,
    preserve_mode: bool = True,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = default_mode
    if preserve_mode:
        try:
            mode = path.stat().st_mode & 0o777
        except OSError:
            pass
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    temporary.write_text(content, encoding="utf-8")
    os.chmod(temporary, mode)
    temporary.replace(path)


def _atomic_write_json(path: Path, data: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _atomic_write_text(
        path,
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        default_mode=0o600,
        preserve_mode=False,
    )


class PiIntegration:
    id = "pi"
    name = "Pi (Ctrl+G)"

    def __init__(
        self,
        *,
        profile_path: Path | None = None,
        shell: str | None = None,
        agent_dir: Path | None = None,
        editor_command: str = "ghostwriter-pi",
    ) -> None:
        self.shell_name = _detect_shell_name(shell)
        self.profile_path = (
            profile_path.expanduser()
            if profile_path is not None
            else _default_shell_profile_path(self.shell_name)
        )
        self.agent_dir = (agent_dir or _default_pi_agent_dir()).expanduser()
        self.editor_command = editor_command

    @property
    def summary(self) -> str:
        return (
            f"Configure pi to open {self.editor_command} on Ctrl+G via {self.profile_path} "
            "(without changing global $EDITOR)"
        )

    def _managed_block(self) -> str:
        if self.shell_name == "fish":
            body = (
                "function pi --wraps pi\n"
                f"  env VISUAL={self.editor_command} EDITOR={self.editor_command} command pi $argv\n"
                "end"
            )
        else:
            body = (
                "pi() {\n"
                f'  VISUAL="{self.editor_command}" EDITOR="{self.editor_command}" command pi "$@"\n'
                "}"
            )
        return f"{_PI_BLOCK_START}\n{body}\n{_PI_BLOCK_END}\n"

    def _read_profile(self) -> str:
        try:
            return self.profile_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""

    def _is_configured_in_profile(self) -> bool:
        content = self._read_profile()
        return _PI_BLOCK_START in content and _PI_BLOCK_END in content

    def detect(self) -> HarnessStatus:
        pi_bin = shutil.which("pi")
        try:
            has_dir = self.agent_dir.is_dir()
        except OSError:
            has_dir = False
        detected = pi_bin is not None or has_dir
        configured = detected and self._is_configured_in_profile()
        if not detected:
            detail = "pi not found on PATH"
        elif configured:
            detail = f"Configured in {self.profile_path}"
        else:
            location = pi_bin or str(self.agent_dir)
            detail = f"Found {location} (not configured)"
        return HarnessStatus(
            id=self.id,
            name=self.name,
            detected=detected,
            configured=configured,
            summary=self.summary,
            detail=detail,
        )

    def configure(self) -> str:
        existing = self._read_profile()
        block = self._managed_block()
        if _PI_BLOCK_PATTERN.search(existing):
            updated = _PI_BLOCK_PATTERN.sub("\n" + block, existing, count=1).lstrip("\n")
        else:
            if not existing:
                updated = block
            elif existing.endswith("\n\n"):
                updated = existing + block
            elif existing.endswith("\n"):
                updated = existing + "\n" + block
            else:
                updated = existing + "\n\n" + block
        _atomic_write_text(self.profile_path, updated, default_mode=0o644)
        return (
            f"Configured Pi Ctrl+G wrapper in {self.profile_path}. "
            f"Run `source {self.profile_path}` or open a new shell, then press Ctrl+G inside pi."
        )

    def unconfigure(self) -> str:
        if not self.profile_path.exists():
            return f"{self.profile_path} does not exist; nothing to change."
        existing = self._read_profile()
        if not _PI_BLOCK_PATTERN.search(existing):
            return f"No Ghostwriter Pi configuration found in {self.profile_path}."
        cleaned = _PI_BLOCK_PATTERN.sub("\n", existing)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip("\n")
        updated = (cleaned + "\n") if cleaned else ""
        _atomic_write_text(self.profile_path, updated, default_mode=0o644)
        return f"Removed Ghostwriter Pi wrapper from {self.profile_path}."


class AntigravityIntegration:
    id = "antigravity"
    name = "Antigravity CLI (agy)"
    summary = (
        'Set "editor": "ghostwriter-agy" in ~/.gemini/antigravity-cli/settings.json for Ctrl+G'
    )

    def __init__(
        self,
        *,
        settings_path: Path | None = None,
        editor_command: str = "ghostwriter-agy",
    ) -> None:
        self.settings_path = (settings_path or _default_antigravity_settings_path()).expanduser()
        self.editor_command = editor_command

    def _read_settings(self) -> dict[str, object]:
        try:
            raw = self.settings_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ValueError(
                f"Invalid JSON in {self.settings_path}; fix it before updating automatically"
            ) from error
        if not isinstance(data, dict):
            raise TypeError(f"{self.settings_path} must contain a JSON object")
        return data

    def _is_ghostwriter_editor(self, value: object) -> bool:
        if not isinstance(value, str):
            return False
        stripped = value.strip()
        return stripped == self.editor_command or stripped.startswith("ghostwriter")

    def detect(self) -> HarnessStatus:
        agy_bin = shutil.which("agy")
        try:
            has_dir = self.settings_path.parent.is_dir()
        except OSError:
            has_dir = False
        detected = agy_bin is not None or has_dir
        configured = False
        if detected:
            try:
                settings = self._read_settings()
                configured = self._is_ghostwriter_editor(settings.get("editor"))
            except (OSError, TypeError, ValueError):
                configured = False
        if not detected:
            detail = "agy not found on PATH"
        elif configured:
            detail = f"Configured in {self.settings_path}"
        else:
            location = agy_bin or str(self.settings_path.parent)
            detail = f"Found {location} (not configured)"
        return HarnessStatus(
            id=self.id,
            name=self.name,
            detected=detected,
            configured=configured,
            summary=self.summary,
            detail=detail,
        )

    def configure(self) -> str:
        settings = self._read_settings()
        settings["editor"] = self.editor_command
        _atomic_write_json(self.settings_path, settings)
        return (
            f'Set "editor": "{self.editor_command}" in {self.settings_path}. '
            "Restart agy, then press Ctrl+G to compose in Ghostwriter."
        )

    def unconfigure(self) -> str:
        if not self.settings_path.exists():
            return "Antigravity CLI settings file does not exist; nothing to change."
        settings = self._read_settings()
        if self._is_ghostwriter_editor(settings.get("editor")):
            settings.pop("editor", None)
            _atomic_write_json(self.settings_path, settings)
            return f"Removed Ghostwriter editor setting from {self.settings_path}."
        return "Antigravity CLI editor setting is managed by another tool; left untouched."


def default_integrations() -> tuple[HarnessIntegration, ...]:
    """Return all supported harness integrations in display order."""
    return (
        PiIntegration(),
        AntigravityIntegration(),
    )


def detect_integrations(
    integrations: Sequence[HarnessIntegration] | None = None,
) -> list[tuple[HarnessIntegration, HarnessStatus]]:
    items = integrations if integrations is not None else default_integrations()
    return [(integration, integration.detect()) for integration in items]


def run_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ghostwriter.integrations",
        description="Detect and optionally configure coding-tool integrations for Ghostwriter.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    list_parser = sub.add_parser("list", help="List detected coding harnesses and status")
    list_parser.add_argument("--json", action="store_true", dest="as_json")
    cfg_parser = sub.add_parser("configure", help="Configure one harness integration")
    cfg_parser.add_argument("harness_id")
    uncfg_parser = sub.add_parser("unconfigure", help="Remove Ghostwriter from one harness")
    uncfg_parser.add_argument("harness_id")

    args = parser.parse_args(argv)
    by_id = {integration.id: integration for integration in default_integrations()}

    if args.command == "list":
        statuses = [integration.detect() for integration in by_id.values()]
        if args.as_json:
            payload = [
                {
                    "id": status.id,
                    "name": status.name,
                    "detected": status.detected,
                    "configured": status.configured,
                    "summary": status.summary,
                    "detail": status.detail,
                }
                for status in statuses
            ]
            print(json.dumps(payload, indent=2))
            return 0
        for status in statuses:
            state = (
                "detected, configured"
                if status.configured
                else ("detected, not configured" if status.detected else "not installed")
            )
            print(f"{status.id:14s} [{state}]  {status.name} — {status.detail}")
        return 0

    integration = by_id.get(args.harness_id)
    if integration is None:
        print(f"Unknown integration: {args.harness_id}", file=sys.stderr)
        return 2
    try:
        message = (
            integration.configure()
            if args.command == "configure"
            else integration.unconfigure()
        )
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(run_cli())
