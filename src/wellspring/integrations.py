from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

# Keep this module stdlib-only: ./scripts/setup runs it without syncing the project venv.
_PI_EXTENSION = Path(__file__).with_name("wellspring-prompt.ts")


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
    configured = os.environ.get("PI_CODING_AGENT_DIR", "").strip() or os.environ.get(
        "PI_AGENT_DIR", ""
    ).strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".pi" / "agent"


def default_claude_dir() -> Path:
    configured = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".claude"


def default_skill_directories() -> tuple[Path, ...]:
    return (
        _default_pi_agent_dir() / "skills",
        Path.home() / ".gemini/config/skills",
        default_claude_dir() / "skills",
    )


def _default_antigravity_settings_path() -> Path:
    return Path.home() / ".gemini" / "antigravity-cli" / "settings.json"


def _atomic_write_text(
    path: Path,
    content: str,
    *,
    default_mode: int = 0o600,
    preserve_mode: bool = True,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    mode = default_mode
    if preserve_mode:
        try:
            mode = path.stat().st_mode & 0o777
        except OSError:
            pass
    descriptor, filename = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.tmp-")
    temporary = Path(filename)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
        if mode != 0o600:
            os.chmod(temporary, mode)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _atomic_write_json(path: Path, data: dict[str, object], *, preserve_mode: bool = False) -> None:
    _atomic_write_text(
        path,
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        default_mode=0o600,
        preserve_mode=preserve_mode,
    )


def _read_json_settings(path: Path) -> dict[str, object]:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid JSON in {path}; fix it before updating automatically"
        ) from error
    if not isinstance(data, dict):
        raise TypeError(f"{path} must contain a JSON object")
    return data


class PiIntegration:
    id = "pi"
    name = "Pi (Ctrl+G)"
    summary = "Open Wellspring on Ctrl+G only in Pi's main prompt, leaving other editors unchanged."

    def __init__(self, *, agent_dir: Path | None = None) -> None:
        self.agent_dir = (agent_dir or _default_pi_agent_dir()).expanduser()
        self.extension = self.agent_dir / "extensions" / _PI_EXTENSION.name

    def _owns_extension(self) -> bool:
        return (
            not self.extension.is_symlink()
            and self.extension.is_file()
            and self.extension.read_bytes() == _PI_EXTENSION.read_bytes()
        )

    def detect(self) -> HarnessStatus:
        pi_bin = shutil.which("pi")
        try:
            has_dir = self.agent_dir.is_dir()
        except OSError:
            has_dir = False
        detected = pi_bin is not None or has_dir
        configured = detected and self._owns_extension()
        if not detected:
            detail = "pi not found on PATH"
        elif configured:
            detail = f"Configured in {self.extension}"
        else:
            detail = f"Found {pi_bin or self.agent_dir} (not configured)"
        return HarnessStatus(
            id=self.id,
            name=self.name,
            detected=detected,
            configured=configured,
            summary=self.summary,
            detail=detail,
        )

    def configure(self) -> str:
        if self.extension.is_symlink() or self.extension.exists():
            if not self._owns_extension():
                raise FileExistsError(f"Refusing to overwrite {self.extension}; move it first.")
        else:
            _atomic_write_text(self.extension, _PI_EXTENSION.read_text(encoding="utf-8"))
        return f"Configured Pi Ctrl+G in {self.extension}. Restart Pi."

    def unconfigure(self) -> str:
        if self._owns_extension():
            self.extension.unlink()
            return f"Removed {self.extension}. Restart Pi."
        return "No managed Pi extension found."


class AntigravityIntegration:
    """Bind Antigravity CLI's Ctrl+G through "editor" in ~/.gemini/antigravity-cli/settings.json."""

    id = "antigravity"
    name = "Antigravity CLI (agy)"
    summary = (
        'Set "editor": "wellspring-agy" in ~/.gemini/antigravity-cli/settings.json for Ctrl+G'
    )

    def __init__(
        self,
        *,
        settings_path: Path | None = None,
        editor_command: str = "wellspring-agy",
    ) -> None:
        self.settings_path = (settings_path or _default_antigravity_settings_path()).expanduser()
        self.editor_command = editor_command

    def _is_wellspring_editor(self, value: object) -> bool:
        if not isinstance(value, str):
            return False
        stripped = value.strip()
        return stripped == self.editor_command or stripped.startswith("wellspring")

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
                settings = _read_json_settings(self.settings_path)
                configured = self._is_wellspring_editor(settings.get("editor"))
            except (OSError, TypeError, ValueError):
                configured = False
        if not detected:
            detail = "agy not found on PATH"
        elif configured:
            detail = f"Configured in {self.settings_path}"
        else:
            detail = f"Found {agy_bin or self.settings_path.parent} (not configured)"
        return HarnessStatus(
            id=self.id,
            name=self.name,
            detected=detected,
            configured=configured,
            summary=self.summary,
            detail=detail,
        )

    def configure(self) -> str:
        settings = _read_json_settings(self.settings_path)
        settings["editor"] = self.editor_command
        _atomic_write_json(self.settings_path, settings)
        return (
            f'Set "editor": "{self.editor_command}" in {self.settings_path}. '
            "Restart agy, then press Ctrl+G to compose in Wellspring."
        )

    def unconfigure(self) -> str:
        if not self.settings_path.exists():
            return "Antigravity CLI settings file does not exist; nothing to change."
        settings = _read_json_settings(self.settings_path)
        if self._is_wellspring_editor(settings.get("editor")):
            settings.pop("editor", None)
            _atomic_write_json(self.settings_path, settings)
            return f"Removed Wellspring editor setting from {self.settings_path}."
        return "Antigravity CLI editor setting is managed by another tool; left untouched."


class ClaudeCodeIntegration:
    """Bind Claude Code's Ctrl+G through the "env" block of its user settings."""

    id = "claude"
    name = "Claude Code (Ctrl+G)"

    def __init__(
        self,
        *,
        settings_path: Path | None = None,
        editor_command: str = "wellspring-claude",
    ) -> None:
        self.settings_path = (settings_path or default_claude_dir() / "settings.json").expanduser()
        self.editor_command = editor_command

    @property
    def summary(self) -> str:
        return f'Set "env.VISUAL": "{self.editor_command}" in {self.settings_path} for Ctrl+G'

    def _read(self) -> tuple[dict[str, object], dict[str, object]]:
        settings = _read_json_settings(self.settings_path)
        env = settings.get("env", {})
        if not isinstance(env, dict):
            raise TypeError(f'"env" in {self.settings_path} must be a JSON object')
        return settings, env

    def _write(self, settings: dict[str, object]) -> None:
        # Resolve first so a settings file symlinked from a dotfiles repository stays a symlink.
        _atomic_write_json(self.settings_path.resolve(), settings, preserve_mode=True)

    @staticmethod
    def _is_wellspring_editor(env: dict[str, object]) -> bool:
        return str(env.get("VISUAL", "")).strip().startswith("wellspring")

    def detect(self) -> HarnessStatus:
        claude_bin = shutil.which("claude")
        try:
            has_dir = self.settings_path.parent.is_dir()
        except OSError:
            has_dir = False
        detected = claude_bin is not None or has_dir
        try:
            configured = detected and self._is_wellspring_editor(self._read()[1])
        except (OSError, TypeError, ValueError):
            configured = False
        if not detected:
            detail = "claude not found on PATH"
        elif configured:
            detail = f"Configured in {self.settings_path}"
        else:
            detail = f"Found {claude_bin or self.settings_path.parent} (not configured)"
        return HarnessStatus(
            id=self.id,
            name=self.name,
            detected=detected,
            configured=configured,
            summary=self.summary,
            detail=detail,
        )

    def configure(self) -> str:
        settings, env = self._read()
        settings["env"] = {**env, "VISUAL": self.editor_command}
        self._write(settings)
        return (
            f'Set "env.VISUAL": "{self.editor_command}" in {self.settings_path}. '
            "Restart claude, then press Ctrl+G to compose in Wellspring."
        )

    def unconfigure(self) -> str:
        settings, env = self._read()
        if not self._is_wellspring_editor(env):
            return "Claude Code's VISUAL is not set to Wellspring; left untouched."
        del env["VISUAL"]
        if not env:
            del settings["env"]
        self._write(settings)
        return f"Removed Wellspring editor setting from {self.settings_path}."


def default_integrations() -> tuple[HarnessIntegration, ...]:
    """Return all supported harness integrations in display order."""
    return (
        PiIntegration(),
        AntigravityIntegration(),
        ClaudeCodeIntegration(),
    )


def detect_integrations(
    integrations: Sequence[HarnessIntegration] | None = None,
) -> list[tuple[HarnessIntegration, HarnessStatus]]:
    items = integrations if integrations is not None else default_integrations()
    return [(integration, integration.detect()) for integration in items]


def run_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m wellspring.integrations",
        description="Detect and optionally configure coding-tool integrations for Wellspring.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    list_parser = sub.add_parser("list", help="List detected coding harnesses and status")
    list_parser.add_argument("--json", action="store_true", dest="as_json")
    cfg_parser = sub.add_parser("configure", help="Configure one harness integration")
    cfg_parser.add_argument("harness_id")
    uncfg_parser = sub.add_parser("unconfigure", help="Remove Wellspring from one harness")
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
