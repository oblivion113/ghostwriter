from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

from rich.style import Style
from rich.text import Text
from textual.timer import Timer
from textual.widgets import OptionList, TextArea
from textual.widgets.option_list import Option
from textual.worker import get_current_worker

from .files import (
    FileCompletion,
    can_search_system_files,
    complete_direct_path,
    find_system_file_completions,
)
from .library import PromptTemplate, Skill

if TYPE_CHECKING:
    from .app import WellspringApp
    from .config import FileSearchConfig

CompletionKind = Literal["file", "slash", "skill", "template"]
Location = tuple[int, int]

MAX_SYSTEM_COMPLETION_CACHE = 128
SYSTEM_COMPLETION_DEBOUNCE = 0.12
SYSTEM_COMPLETION_WORKER_GROUP = "system-file-completion"


class NamedCompletion(Protocol):
    name: str
    description: str


@dataclass(frozen=True, slots=True)
class CompletionContext:
    query: str
    start: Location
    end: Location


@dataclass(frozen=True, slots=True)
class SlashCompletion:
    name: str
    description: str

    @property
    def token(self) -> str:
        return f"/{self.name}:"


SLASH_COMPLETIONS = (
    SlashCompletion("skill", "Browse project and global Skills"),
    SlashCompletion("prompt", "Browse Prompt templates"),
)

_PATTERNS = {
    "file": re.compile(r"(?<!\S)@([^\s]*)$"),
    "slash": re.compile(r"(?<!\S)/([A-Za-z]*)$"),
    "skill": re.compile(r"(?<!\S)/skill:([^\s]*)$"),
    "template": re.compile(r"(?<!\S)/prompt:([^\s]*)$"),
}


def find_completion_context(
    kind: CompletionKind,
    line: str,
    row: int,
    column: int,
) -> CompletionContext | None:
    """Find the active completion expression immediately before the cursor."""
    match = _PATTERNS[kind].search(line[:column])
    if match is None:
        return None
    return CompletionContext(
        query=match.group(1),
        start=(row, match.start()),
        end=(row, column),
    )


def filter_named_completions[NamedCompletionT: NamedCompletion](
    query: str,
    candidates: Sequence[NamedCompletionT],
    *,
    allow_infix: bool = True,
    limit: int = 12,
) -> list[NamedCompletionT]:
    """Prefer name prefixes, then optionally fall back to infix matches."""
    lowered = query.casefold()
    matches = [
        candidate for candidate in candidates if candidate.name.casefold().startswith(lowered)
    ]
    if not matches and allow_infix:
        matches = [candidate for candidate in candidates if lowered in candidate.name.casefold()]
    return matches[:limit]


class CompletionController:
    """Manage inline @file and /slash completion popups, debounced system search, and acceptance."""

    def __init__(self, app: WellspringApp) -> None:
        self.app = app
        self.candidates: list[FileCompletion | NamedCompletion] = []
        self.kind: CompletionKind | None = None
        self.system_cache: dict[tuple[Path, str], list[FileCompletion]] = {}
        self._system_timer: Timer | None = None

    def clear_cache(self) -> None:
        self.system_cache.clear()

    def cancel_system_search(self) -> None:
        if self._system_timer is not None:
            self._system_timer.stop()
            self._system_timer = None
        self.app.workers.cancel_group(self.app, SYSTEM_COMPLETION_WORKER_GROUP)

    def context(self, kind: CompletionKind) -> CompletionContext | None:
        editor = self.app.query_one("#prompt-editor", TextArea)
        row, column = editor.cursor_location
        if not editor.selection.is_empty or row >= editor.document.line_count:
            return None
        return find_completion_context(kind, editor.document.get_line(row), row, column)

    def update(self) -> None:
        if (ctx := self.context("slash")) is not None:
            self.cancel_system_search()
            candidates = filter_named_completions(ctx.query, SLASH_COMPLETIONS, allow_infix=False)
            self._show_named("slash", candidates, "/", token_suffix=":")
        elif (ctx := self.context("skill")) is not None:
            self.cancel_system_search()
            candidates = filter_named_completions(ctx.query, self.app._available_skills())
            self._show_named("skill", candidates, "/skill:")
        elif (ctx := self.context("template")) is not None:
            self.cancel_system_search()
            candidates = filter_named_completions(ctx.query, self.app.prompt_templates)
            self._show_named("template", candidates, "/prompt:")
        else:
            self.update_files()

    def update_files(self) -> None:
        self.cancel_system_search()
        ctx = self.context("file")
        if ctx is None:
            self.hide()
            return
        query = ctx.query
        if any(attachment.editor_token == f"@{query}" for attachment in self.app.draft.attachments):
            self.hide()
            return

        root = self.app._search_root()
        search = self.app.config.file_search
        search_system = search.system_search and can_search_system_files(query)
        project_limit = 8 if search_system else 12

        if self.app._file_index_root != root:
            if self.app.is_headless:
                index = self.app._build_scoped_index(root, search)
                self.app._file_index_root = root
                self.app._file_search_index = index
            else:
                self.app._start_file_index_build(root)
                direct = complete_direct_path(
                    query, limit=project_limit, include_hidden=search.include_hidden
                )
                self._show_files(direct or [])
                return

        if self.app._file_search_index is not None and self.app._file_search_index.root == root:
            project_candidates = self.app._file_search_index.search(
                query,
                limit=project_limit,
                include_hidden=search.include_hidden,
            )
        else:
            project_candidates = (
                complete_direct_path(
                    query, limit=project_limit, include_hidden=search.include_hidden
                )
                or []
            )

        self._show_files(project_candidates)

        if not search_system:
            return
        cache_key = (root, query)
        if cache_key in self.system_cache:
            self._merge_system_files(query, root, project_candidates, self.system_cache[cache_key])
            return

        self._system_timer = self.app.set_timer(
            SYSTEM_COMPLETION_DEBOUNCE,
            lambda: self._start_system_search(query, root, project_candidates, search),
        )

    def _start_system_search(
        self,
        query: str,
        root: Path,
        project_candidates: list[FileCompletion],
        search: FileSearchConfig,
    ) -> None:
        self._system_timer = None

        def search_outside_project() -> None:
            worker = get_current_worker()
            candidates = find_system_file_completions(
                root,
                query,
                include_hidden=search.include_hidden,
                skipped_directories=search.skipped_directories,
                exclude_patterns=search.exclude_patterns,
                exclude_paths=search.exclude_paths,
                system_search_roots=search.system_search_roots,
                cancelled=lambda: worker.is_cancelled,
            )
            if worker.is_cancelled:
                return
            try:
                self.app.call_from_thread(
                    self._merge_system_files,
                    query,
                    root,
                    project_candidates,
                    candidates,
                )
            except RuntimeError:
                pass

        self.app.run_worker(
            search_outside_project,
            thread=True,
            exclusive=True,
            group=SYSTEM_COMPLETION_WORKER_GROUP,
            exit_on_error=False,
        )

    def _merge_system_files(
        self,
        query: str,
        root: Path,
        project_candidates: list[FileCompletion],
        system_candidates: list[FileCompletion],
    ) -> None:
        cache_key = (root, query)
        if (
            cache_key not in self.system_cache
            and len(self.system_cache) >= MAX_SYSTEM_COMPLETION_CACHE
        ):
            self.system_cache.pop(next(iter(self.system_cache)))
        self.system_cache[cache_key] = system_candidates
        ctx = self.context("file")
        if ctx is None or ctx.query != query or self.app._search_root() != root:
            return
        project_paths = {candidate.path for candidate in project_candidates}
        combined = project_candidates + [
            candidate for candidate in system_candidates if candidate.path not in project_paths
        ]
        self._show_files(combined[:12])

    def _show_files(self, candidates: list[FileCompletion]) -> None:
        if not candidates:
            self.hide()
            return
        self.candidates = candidates
        self.kind = "file"
        options = self.app.query_one("#prompt-completions", OptionList)
        options.clear_options()
        options.add_options(
            Option(candidate.label, id=str(index)) for index, candidate in enumerate(candidates)
        )
        options.styles.height = 8
        options.highlighted = 0
        options.display = True

    def _show_named(
        self,
        kind: Literal["slash", "skill", "template"],
        candidates: Sequence[NamedCompletion],
        token_prefix: str,
        *,
        token_suffix: str = "",
    ) -> None:
        if not candidates:
            self.hide()
            return
        self.candidates = list(candidates)
        self.kind = kind
        options = self.app.query_one("#prompt-completions", OptionList)
        options.clear_options()
        rendered: list[Option] = []
        for index, candidate in enumerate(candidates):
            prompt = Text(no_wrap=True, overflow="ellipsis")
            prompt.append(f"{token_prefix}{candidate.name}{token_suffix}", style=Style(bold=True))
            description = " ".join(candidate.description.split())
            if description:
                prompt.append("\n")
                prompt.append(description, style=Style(dim=True))
            rendered.append(Option(prompt, id=str(index)))
        options.add_options(rendered)
        options.styles.height = 8
        options.highlighted = 0
        options.display = True

    def hide(self) -> None:
        self.cancel_system_search()
        self.candidates = []
        self.kind = None
        self.app.query_one("#prompt-completions", OptionList).display = False

    def handle_key(self, key: str) -> bool:
        options = self.app.query_one("#prompt-completions", OptionList)
        if not options.display or not self.candidates:
            return False
        if key == "tab":
            self.accept(options.highlighted or 0)
        elif key == "down":
            options.highlighted = ((options.highlighted or 0) + 1) % len(self.candidates)
        elif key == "up":
            options.highlighted = ((options.highlighted or 0) - 1) % len(self.candidates)
        elif key == "escape":
            self.hide()
        else:
            return False
        return True

    def accept(self, index: int) -> None:
        if index < 0 or index >= len(self.candidates) or self.kind is None:
            return
        candidate = self.candidates[index]
        ctx = self.context(self.kind)
        if ctx is None:
            self.hide()
            return
        editor = self.app.query_one("#prompt-editor", TextArea)
        start, end = ctx.start, ctx.end

        if self.kind == "slash" and isinstance(candidate, SlashCompletion):
            result = editor.replace(candidate.token, start, end, maintain_selection_offset=False)
            editor.move_cursor(result.end_location)
            self.update()
            editor.focus()
            return

        if self.kind == "file" and isinstance(candidate, FileCompletion):
            result = editor.replace("", start, end, maintain_selection_offset=False)
            editor.move_cursor(result.end_location)
            self.hide()
            try:
                self.app._add_attachment(candidate.path)
            except (OSError, ValueError) as error:
                self.app.notify(str(error), severity="error")
            editor.focus()
            return

        if self.kind == "skill" and isinstance(candidate, Skill):
            token = candidate.token
        elif self.kind == "template" and isinstance(candidate, PromptTemplate):
            token = candidate.reference
        else:
            self.hide()
            return

        row, column = end
        line = editor.document.get_line(row)
        suffix = "" if column < len(line) and line[column].isspace() else " "
        result = editor.replace(f"{token}{suffix}", start, end, maintain_selection_offset=False)
        editor.move_cursor(result.end_location)
        self.hide()
        editor.focus()
