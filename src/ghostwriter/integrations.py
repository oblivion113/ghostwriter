from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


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


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _default_pi_agent_dir() -> Path:
    configured = os.environ.get("PI_AGENT_DIR", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".pi" / "agent"


def default_skill_directories() -> tuple[Path, ...]:
    return (_default_pi_agent_dir() / "skills", Path.home() / ".gemini/config/skills")


def _default_antigravity_settings_path() -> Path:
    return Path.home() / ".gemini" / "antigravity-cli" / "settings.json"


def _atomic_write_json(path: Path, data: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(f".tmp-{os.getpid()}")
    temporary.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.chmod(temporary, 0o600)
    temporary.replace(path)


class PiIntegration:
    id = "pi"
    name = "Pi"
    summary = "Register Ghostwriter's Pi extension for live unsent-editor injection"

    def __init__(
        self,
        *,
        repo_root: Path | None = None,
        agent_dir: Path | None = None,
    ) -> None:
        self.repo_root = (repo_root or _default_repo_root()).expanduser().resolve()
        self.agent_dir = (agent_dir or _default_pi_agent_dir()).expanduser()

    def _extension_entry(self) -> Path:
        return self.repo_root / "extensions" / "ghostwriter.ts"

    def _legacy_symlink(self) -> Path:
        return self.agent_dir / "extensions" / "ghostwriter.ts"

    def _is_registered_in_settings(self) -> bool:
        settings_path = self.agent_dir / "settings.json"
        try:
            raw = settings_path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, ValueError):
            return False
        if not isinstance(data, dict):
            return False
        packages = data.get("packages", [])
        if not isinstance(packages, list):
            return False
        repo_str = str(self.repo_root)
        for item in packages:
            source = item if isinstance(item, str) else (
                item.get("source") if isinstance(item, dict) else None
            )
            if not isinstance(source, str):
                continue
            try:
                if Path(source).expanduser().resolve() == self.repo_root:
                    return True
            except OSError:
                if source == repo_str:
                    return True
        return False

    def detect(self) -> HarnessStatus:
        pi_bin = shutil.which("pi")
        detected = pi_bin is not None
        legacy = self._legacy_symlink()
        try:
            has_legacy = legacy.is_symlink()
        except OSError:
            has_legacy = False
        configured = detected and (self._is_registered_in_settings() or has_legacy)
        if not detected:
            detail = "pi not found on PATH"
        elif not self._extension_entry().is_file():
            detail = f"Found {pi_bin}; requires a local Ghostwriter repository checkout"
        elif configured:
            detail = f"Registered via {pi_bin}"
        else:
            detail = f"Found {pi_bin} (not configured)"
        return HarnessStatus(
            id=self.id,
            name=self.name,
            detected=detected,
            configured=configured,
            summary=self.summary,
            detail=detail,
        )

    def configure(self) -> str:
        pi_bin = shutil.which("pi")
        if pi_bin is None:
            raise RuntimeError("Pi was not found on PATH")
        if not self._extension_entry().is_file():
            raise RuntimeError(
                f"Pi extension source not found under {self.repo_root}; clone the repo to install it"
            )
        legacy = self._legacy_symlink()
        try:
            if legacy.is_symlink():
                legacy.unlink()
        except OSError:
            pass
        result = subprocess.run(
            [pi_bin, "install", str(self.repo_root)],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
            raise RuntimeError(f"pi install failed: {detail}")
        return "Installed Ghostwriter Pi extension. Restart Pi or run /reload."

    def unconfigure(self) -> str:
        pi_bin = shutil.which("pi")
        if pi_bin is not None:
            result = subprocess.run(
                [pi_bin, "remove", str(self.repo_root)],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
            if result.returncode != 0 and self._is_registered_in_settings():
                detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
                raise RuntimeError(f"pi remove failed: {detail}")
        legacy = self._legacy_symlink()
        try:
            if legacy.is_symlink():
                legacy.unlink()
        except OSError:
            pass
        return "Removed Ghostwriter Pi extension registration."


class AntigravityIntegration:
    id = "antigravity"
    name = "Antigravity CLI (agy)"
    summary = 'Set "editor": "ghostwriter-agy" in ~/.gemini/antigravity-cli/settings.json for Ctrl+G'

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
