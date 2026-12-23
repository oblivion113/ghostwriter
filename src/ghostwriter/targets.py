from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .model import Draft


@dataclass(frozen=True, slots=True)
class Skill:
    name: str
    description: str = ""
    scope: str = "Session"
    path: Path | None = None
    frontmatter: str = ""
    user_invocable: bool = True
    model_invocable: bool = True

    @property
    def token(self) -> str:
        return f"/skill:{self.name}"


class Target(Protocol):
    """A live destination that can replace unsent input, never submit it."""

    @property
    def selection_id(self) -> str:
        """Return a stable ID prefixed with the integration name to avoid collisions."""
        ...

    @property
    def integration_name(self) -> str: ...

    @property
    def summary(self) -> str: ...

    @property
    def cwd(self) -> Path: ...

    @property
    def skills(self) -> Sequence[Skill]: ...

    def serialize(self, draft: Draft) -> str: ...

    async def inject(self, *, text: str, draft_id: str, revision: int) -> dict[str, Any]: ...


class TargetProvider(Protocol):
    """Discover sessions for one integration; transport belongs to each target."""

    def discover_targets(self) -> Sequence[Target]: ...
