from __future__ import annotations

import fnmatch
import heapq
import os
import shlex
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlparse

from .system_search import search_system_file_index

FileIndexer = Literal["auto", "fd", "rg", "python"]
FILE_INDEXERS: tuple[FileIndexer, ...] = ("auto", "fd", "rg", "python")

IMAGE_SUFFIXES = {".bmp", ".gif", ".jpeg", ".jpg", ".png", ".webp"}
MAX_PREVIEW_BYTES = 128 * 1024
MAX_PREVIEW_LINES = 2_000
MAX_INDEXED_FILES = 20_000
MAX_SYSTEM_CANDIDATES = 10_000
SYSTEM_SEARCH_MIN_CHARACTERS = 3
DEFAULT_SKIPPED_DIRECTORIES = (
    ".bun",
    ".cache",
    ".conda",
    ".git",
    ".gradle",
    ".hg",
    ".idea",
    ".mypy_cache",
    ".next",
    ".nox",
    ".parcel-cache",
    ".pnpm-store",
    ".pytest_cache",
    ".ruff_cache",
    ".svelte-kit",
    ".svn",
    ".swiftpm",
    ".tox",
    ".turbo",
    ".venv",
    ".yarn",
    "__pycache__",
    "bower_components",
    "build",
    "coverage",
    "DerivedData",
    "dist",
    "env",
    "node_modules",
    "Pods",
    "site-packages",
    "target",
    "vendor",
    "venv",
)
_BOUNDARY_CHARS = frozenset("/_- .\\")


@dataclass(frozen=True, slots=True)
class FileCompletion:
    path: Path
    label: str
    is_directory: bool = False


@dataclass(frozen=True, slots=True)
class IndexedFileEntry:
    """Compact pre-lowercased entry for sub-millisecond in-memory fuzzy ranking."""

    root: Path
    relative: str
    label: str
    lower_label: str
    lower_name: str
    is_directory: bool
    scope_priority: int
    directory_priority: int


def looks_like_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_SUFFIXES


def parse_paths(value: str) -> list[Path]:
    value = value.strip()
    if not value:
        return []
    try:
        parts = shlex.split(value)
    except ValueError:
        parts = [value]

    paths: list[Path] = []
    for part in parts:
        if part.startswith("file://"):
            part = unquote(urlparse(part).path)
        paths.append(Path(part).expanduser())
    return paths


def _is_attachable_path(path: Path) -> bool:
    try:
        mode = path.stat().st_mode
    except (OSError, ValueError):
        # Pasted prose may exceed filesystem limits or contain invalid path characters.
        return False
    return stat.S_ISREG(mode) or stat.S_ISDIR(mode)


def existing_paths(value: str) -> list[Path]:
    """Recognize pasted paths without rejecting ordinary text of any length."""
    if not value.strip() or "\0" in value:
        return []
    try:
        paths = parse_paths(value)
        if paths and all(_is_attachable_path(path) for path in paths):
            return paths

        # Some terminals paste an unescaped path containing spaces.
        whole = value.strip()
        if whole.startswith("file://"):
            whole = unquote(urlparse(whole).path)
        whole_path = Path(whole).expanduser()
        return [whole_path] if _is_attachable_path(whole_path) else []
    except (OSError, RuntimeError, ValueError):
        return []


def choose_native_paths(*, multiple: bool = True, title: str = "Attach files") -> list[Path]:
    if sys.platform == "darwin":
        if multiple:
            script = f'''
set chosenFiles to choose file with prompt "{title}" with multiple selections allowed
set chosenPaths to {{}}
repeat with chosenFile in chosenFiles
    set end of chosenPaths to POSIX path of chosenFile
end repeat
set AppleScript's text item delimiters to linefeed
return chosenPaths as text
'''
        else:
            script = f'''
set chosenFile to choose file with prompt "{title}"
return POSIX path of chosenFile
'''
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode:
            if "-128" in result.stderr or "User canceled" in result.stderr:
                return []
            raise OSError(result.stderr.strip() or "The file picker failed")
        return [Path(line) for line in result.stdout.splitlines() if line]

    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as error:
        raise OSError("No native file picker is available on this system") from error

    try:
        root = tk.Tk()
        root.withdraw()
        try:
            if multiple:
                selected = filedialog.askopenfilenames(title=title)
                return [Path(path) for path in selected]
            selected_one = filedialog.askopenfilename(title=title)
            return [Path(selected_one)] if selected_one else []
        finally:
            root.destroy()
    except tk.TclError as error:
        raise OSError("The native file picker could not be opened") from error


def _resolve_excluded_paths(exclude_paths: Iterable[Path]) -> tuple[Path, ...]:
    resolved: list[Path] = []
    for raw in exclude_paths:
        try:
            resolved.append(raw.expanduser().resolve())
        except OSError:
            continue
    return tuple(resolved)


def _is_path_excluded(candidate: Path, excluded_paths: Sequence[Path]) -> bool:
    for excluded in excluded_paths:
        if candidate == excluded or candidate.is_relative_to(excluded):
            return True
    return False


def _matches_exclude_patterns(relative: str, patterns: Sequence[str]) -> bool:
    if not patterns:
        return False
    stripped = relative.rstrip("/")
    basename = stripped.rsplit("/", 1)[-1]
    for pattern in patterns:
        if fnmatch.fnmatchcase(stripped, pattern) or fnmatch.fnmatchcase(basename, pattern):
            return True
    return False


def _directory_priority_rank(relative: str, priority_directories: Sequence[str]) -> int:
    if not priority_directories:
        return 0
    lowered = relative.lower().rstrip("/")
    parts = lowered.split("/")
    for rank, rule in enumerate(priority_directories):
        normalized = rule.strip("/").lower()
        if not normalized:
            continue
        if "/" in normalized:
            if lowered == normalized or lowered.startswith(normalized + "/"):
                return rank
        elif normalized in parts:
            return rank
    return len(priority_directories)


def _format_scoped_label(root: Path, relative: str, *, is_primary: bool) -> str:
    if is_primary:
        return relative
    try:
        home = Path.home().resolve()
        resolved_root = root.expanduser().resolve()
        if resolved_root.is_relative_to(home):
            prefix = "~/" + resolved_root.relative_to(home).as_posix()
        else:
            prefix = resolved_root.as_posix()
    except (OSError, ValueError):
        prefix = root.as_posix()
    prefix = prefix.rstrip("/")
    return f"{prefix}/{relative}"


def build_file_index(
    root: Path,
    *,
    include_hidden: bool = False,
    skipped_directories: Sequence[str] = DEFAULT_SKIPPED_DIRECTORIES,
    ignore_files: Iterable[Path] = (),
    exclude_patterns: Sequence[str] = (),
    exclude_paths: Iterable[Path] = (),
    respect_gitignore: bool = False,
    max_depth: int | None = None,
    max_results: int = MAX_INDEXED_FILES,
    indexer: FileIndexer = "auto",
) -> list[str]:
    """Index project files with fd or rg, falling back to a fast os.scandir walk."""
    skipped = frozenset(skipped_directories)
    excluded_paths = _resolve_excluded_paths(exclude_paths)
    try:
        resolved_root = root.expanduser().resolve()
    except OSError:
        return []
    if not resolved_root.is_dir() or _is_path_excluded(resolved_root, excluded_paths):
        return []

    if indexer in {"auto", "fd"}:
        files = _build_fd_index(
            resolved_root,
            include_hidden,
            skipped,
            ignore_files,
            exclude_patterns=exclude_patterns,
            excluded_paths=excluded_paths,
            respect_gitignore=respect_gitignore,
            max_depth=max_depth,
            max_results=max_results,
        )
        if files is not None:
            return files

    if indexer in {"auto", "rg"}:
        files = _build_rg_index(
            resolved_root,
            include_hidden,
            skipped,
            ignore_files,
            exclude_patterns=exclude_patterns,
            excluded_paths=excluded_paths,
            respect_gitignore=respect_gitignore,
            max_depth=max_depth,
            max_results=max_results,
        )
        if files is not None:
            return files

    return _build_python_index(
        resolved_root,
        include_hidden,
        skipped,
        exclude_patterns=exclude_patterns,
        excluded_paths=excluded_paths,
        max_depth=max_depth,
        max_results=max_results,
    )


def _relative_excludes_for_root(root: Path, excluded_paths: Sequence[Path]) -> list[str]:
    relatives: list[str] = []
    for excluded in excluded_paths:
        if excluded.is_relative_to(root) and excluded != root:
            relatives.append(excluded.relative_to(root).as_posix())
    return relatives


def _build_fd_index(
    root: Path,
    include_hidden: bool,
    skipped_directories: frozenset[str],
    ignore_files: Iterable[Path],
    *,
    exclude_patterns: Sequence[str] = (),
    excluded_paths: Sequence[Path] = (),
    respect_gitignore: bool = False,
    max_depth: int | None = None,
    max_results: int = MAX_INDEXED_FILES,
) -> list[str] | None:
    fd = shutil.which("fd")
    if fd is None:
        return None

    command = [
        fd,
        "--type=file",
        "--type=directory",
        "--color=never",
        "--print0",
        "--strip-cwd-prefix=always",
        f"--max-results={max_results}",
    ]
    if not respect_gitignore:
        command.append("--no-ignore-vcs")
    if include_hidden:
        command.append("--hidden")
    if max_depth is not None:
        command.extend(("--max-depth", str(max_depth)))
    for directory in sorted(skipped_directories):
        command.extend(("--exclude", directory))
    for pattern in exclude_patterns:
        command.extend(("--exclude", pattern))
    for rel_excluded in _relative_excludes_for_root(root, excluded_paths):
        command.extend(("--exclude", rel_excluded))
    for ignore_file in ignore_files:
        path = ignore_file.expanduser().resolve()
        if path.is_file():
            command.extend(("--ignore-file", str(path)))
    command.append(".")

    try:
        result = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return None
    items = [os.fsdecode(item) for item in result.stdout.split(b"\0") if item]
    if exclude_patterns:
        items = [item for item in items if not _matches_exclude_patterns(item, exclude_patterns)]
    return items


def _build_rg_index(
    root: Path,
    include_hidden: bool,
    skipped_directories: frozenset[str],
    ignore_files: Iterable[Path],
    *,
    exclude_patterns: Sequence[str] = (),
    excluded_paths: Sequence[Path] = (),
    respect_gitignore: bool = False,
    max_depth: int | None = None,
    max_results: int = MAX_INDEXED_FILES,
) -> list[str] | None:
    rg = shutil.which("rg")
    if rg is None:
        return None

    command = [rg, "--files", "--null", "--color=never"]
    if not respect_gitignore:
        command.append("--no-ignore-vcs")
    if include_hidden:
        command.append("--hidden")
    if max_depth is not None:
        command.extend(("--max-depth", str(max_depth)))
    for directory in sorted(skipped_directories):
        command.extend(("--glob", f"!{directory}/**", "--glob", f"!**/{directory}/**"))
    for pattern in exclude_patterns:
        command.extend(("--glob", f"!{pattern}"))
    for rel_excluded in _relative_excludes_for_root(root, excluded_paths):
        command.extend(("--glob", f"!{rel_excluded}/**", "--glob", f"!{rel_excluded}"))
    for ignore_file in ignore_files:
        path = ignore_file.expanduser().resolve()
        if path.is_file():
            command.extend(("--ignore-file", str(path)))

    try:
        result = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode not in {0, 1}:
        return None

    raw_files = [
        os.fsdecode(item).removeprefix("./")
        for item in result.stdout.split(b"\0")
        if item
    ]
    seen_dirs: set[str] = set()
    entries: list[str] = []
    for rel in raw_files:
        if exclude_patterns and _matches_exclude_patterns(rel, exclude_patterns):
            continue
        # Synthesize parent directories so folder attachments work identically to fd.
        parts = rel.split("/")
        for depth in range(1, len(parts)):
            dir_entry = "/".join(parts[:depth]) + "/"
            if dir_entry not in seen_dirs:
                seen_dirs.add(dir_entry)
                entries.append(dir_entry)
                if len(entries) >= max_results:
                    return entries
        entries.append(rel)
        if len(entries) >= max_results:
            return entries
    return entries


def _build_python_index(
    root: Path,
    include_hidden: bool,
    skipped_directories: frozenset[str],
    *,
    exclude_patterns: Sequence[str] = (),
    excluded_paths: Sequence[Path] = (),
    max_depth: int | None = None,
    max_results: int = MAX_INDEXED_FILES,
) -> list[str]:
    """Iterative os.scandir walker: faster and lower-allocation than os.walk + Path."""
    files: list[str] = []
    root_str = str(root)
    excluded_prefixes = tuple(str(path) for path in excluded_paths)
    stack: list[tuple[str, str, int]] = [(root_str, "", 1)]

    while stack and len(files) < max_results:
        current_dir, rel_prefix, depth = stack.pop()
        if max_depth is not None and depth > max_depth:
            continue
        try:
            with os.scandir(current_dir) as entries:
                dir_entries: list[tuple[str, str, str]] = []
                file_names: list[str] = []
                for entry in entries:
                    name = entry.name
                    if not include_hidden and name.startswith("."):
                        continue
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        continue
                    rel_path = f"{rel_prefix}{name}"
                    if is_dir:
                        if name in skipped_directories:
                            continue
                        if excluded_prefixes and entry.path in excluded_prefixes:
                            continue
                        dir_rel = f"{rel_path}/"
                        if exclude_patterns and _matches_exclude_patterns(dir_rel, exclude_patterns):
                            continue
                        dir_entries.append((name, entry.path, dir_rel))
                    else:
                        if exclude_patterns and _matches_exclude_patterns(rel_path, exclude_patterns):
                            continue
                        file_names.append(rel_path)
        except OSError:
            continue

        dir_entries.sort(key=lambda item: item[0])
        file_names.sort()

        for _, _, dir_rel in dir_entries:
            files.append(dir_rel)
            if len(files) >= max_results:
                return files
        for rel_path in file_names:
            files.append(rel_path)
            if len(files) >= max_results:
                return files

        # Push subdirectories in reverse order so DFS visits them alphabetically.
        for _, full_path, dir_rel in reversed(dir_entries):
            stack.append((full_path, dir_rel, depth + 1))

    return files


def _fuzzy_score(
    needle: str,
    lower_text: str,
    original_text: str,
    lower_name: str,
) -> int | None:
    """Fast fzf-style subsequence scorer; lower score is better, None means no match."""
    nlen = len(needle)
    if nlen == 0:
        return 0

    # Fast C-level subsequence verification.
    first = needle[0]
    pos = lower_text.find(first)
    if pos < 0:
        return None
    if nlen == 1:
        if lower_name.startswith(first):
            return 0
        if first in lower_name:
            return 10
        return 40 + pos

    # Prefer matching entirely inside basename when possible.
    name_start = len(lower_text) - len(lower_name)
    base_pos = lower_name.find(first)
    match_in_base = base_pos >= 0
    if match_in_base:
        idx = base_pos
        for ch in needle[1:]:
            idx = lower_name.find(ch, idx + 1)
            if idx < 0:
                match_in_base = False
                break

    if not match_in_base:
        idx = pos
        for ch in needle[1:]:
            idx = lower_text.find(ch, idx + 1)
            if idx < 0:
                return None

    # Exact / prefix / contiguous substring fast-path bonuses.
    if lower_name == needle:
        return -1000
    if lower_name.startswith(needle):
        return -700 + (len(lower_name) - nlen)
    if (sub := lower_name.find(needle)) >= 0:
        boundary_bonus = -120 if (sub == 0 or lower_name[sub - 1] in _BOUNDARY_CHARS) else 0
        return -450 + boundary_bonus + sub * 2 + (len(lower_name) - nlen)
    if lower_text.startswith(needle):
        return -300 + (len(lower_text) - nlen)
    if (sub := lower_text.find(needle)) >= 0:
        boundary_bonus = -80 if (sub == 0 or lower_text[sub - 1] in _BOUNDARY_CHARS) else 0
        return -200 + boundary_bonus + sub + (len(lower_text) - nlen)

    # Non-contiguous subsequence scoring: reward consecutive runs and word boundaries.
    search_offset = name_start if match_in_base else 0
    cursor = search_offset - 1
    first_match = -1
    last_match = -1
    prev_match = -2
    score = -150 if match_in_base else 0

    for ch in needle:
        found = lower_text.find(ch, cursor + 1)
        if found < 0:
            return None
        if first_match < 0:
            first_match = found
        if found == prev_match + 1:
            score -= 22
        else:
            gap = found - prev_match - 1 if prev_match >= 0 else 0
            score += min(gap, 25) * 2
            if found == 0 or lower_text[found - 1] in _BOUNDARY_CHARS:
                score -= 28
            elif (
                found > 0
                and original_text[found].isupper()
                and original_text[found - 1].islower()
            ):
                score -= 20
        prev_match = found
        last_match = found
        cursor = found

    span = last_match - first_match + 1
    return score + (span - nlen) * 2 + len(lower_text) // 4


class FileSearchIndex:
    """Multi-scope, priority-aware in-memory file index for fast @ completions."""

    __slots__ = ("_encoded_labels", "_label_lookup", "entries", "root")

    def __init__(self, root: Path, entries: Sequence[IndexedFileEntry]) -> None:
        self.root = root
        self.entries = tuple(entries)
        self._encoded_labels: bytes | None = None
        self._label_lookup: dict[str, IndexedFileEntry] | None = None

    @classmethod
    def build(
        cls,
        root: Path,
        *,
        search_roots: Sequence[Path] = (),
        priority_directories: Sequence[str] = (),
        include_hidden: bool = False,
        skipped_directories: Sequence[str] = DEFAULT_SKIPPED_DIRECTORIES,
        ignore_files: Iterable[Path] = (),
        exclude_patterns: Sequence[str] = (),
        exclude_paths: Iterable[Path] = (),
        respect_gitignore: bool = False,
        max_depth: int | None = None,
        max_results: int = MAX_INDEXED_FILES,
        indexer: FileIndexer = "auto",
    ) -> FileSearchIndex:
        primary_root = root.expanduser().resolve()
        ordered_roots: list[Path] = [primary_root]
        seen_roots: set[Path] = {primary_root}
        for extra in search_roots:
            try:
                resolved = extra.expanduser().resolve()
            except OSError:
                continue
            if resolved not in seen_roots and resolved.is_dir():
                seen_roots.add(resolved)
                ordered_roots.append(resolved)

        entries: list[IndexedFileEntry] = []
        seen_paths: set[Path] = set()
        for scope_priority, scope_root in enumerate(ordered_roots):
            is_primary = scope_priority == 0
            relatives = build_file_index(
                scope_root,
                include_hidden=include_hidden,
                skipped_directories=skipped_directories,
                ignore_files=ignore_files,
                exclude_patterns=exclude_patterns,
                exclude_paths=exclude_paths,
                respect_gitignore=respect_gitignore,
                max_depth=max_depth,
                max_results=max_results,
                indexer=indexer,
            )
            for relative in relatives:
                full_path = scope_root / relative
                if not is_primary and full_path in seen_paths:
                    continue
                seen_paths.add(full_path)
                is_dir = relative.endswith("/")
                label = _format_scoped_label(scope_root, relative, is_primary=is_primary)
                trimmed = relative.rstrip("/")
                lower_name = trimmed.rsplit("/", 1)[-1].lower()
                entries.append(
                    IndexedFileEntry(
                        root=scope_root,
                        relative=relative,
                        label=label,
                        lower_label=label.lower(),
                        lower_name=lower_name,
                        is_directory=is_dir,
                        scope_priority=scope_priority,
                        directory_priority=_directory_priority_rank(
                            relative,
                            priority_directories,
                        ),
                    )
                )
        return cls(primary_root, entries)

    @property
    def labels(self) -> list[str]:
        return [entry.label for entry in self.entries]

    def search(
        self,
        query: str,
        *,
        limit: int = 12,
        include_hidden: bool = False,
        fzf_options: Sequence[str] = (),
        use_global_fzf_options: bool = True,
    ) -> list[FileCompletion]:
        expanded = _expand_direct_query(query)
        if expanded is not None:
            return _complete_direct_path(expanded, query, limit=limit, include_hidden=include_hidden)

        needle = query.removeprefix("./")
        if fzf_options:
            ranked = self._search_with_fzf(
                needle,
                fzf_options=fzf_options,
                use_global_options=use_global_fzf_options,
                limit=limit,
            )
            if ranked is not None:
                return ranked

        lowered_needle = needle.lower()
        if not lowered_needle:
            ordered = heapq.nsmallest(
                limit,
                self.entries,
                key=lambda entry: (
                    entry.scope_priority,
                    entry.directory_priority,
                    len(entry.relative),
                    entry.lower_label,
                ),
            )
            return [
                FileCompletion(entry.root / entry.relative, entry.label, entry.is_directory)
                for entry in ordered
            ]

        scored: list[tuple[int, int, int, int, str, IndexedFileEntry]] = []
        for entry in self.entries:
            score = _fuzzy_score(
                lowered_needle,
                entry.lower_label,
                entry.label,
                entry.lower_name,
            )
            if score is None:
                continue
            scored.append(
                (
                    entry.scope_priority,
                    entry.directory_priority,
                    score,
                    len(entry.label),
                    entry.lower_label,
                    entry,
                )
            )
        top = heapq.nsmallest(limit, scored, key=lambda item: item[:5])
        return [
            FileCompletion(entry.root / entry.relative, entry.label, entry.is_directory)
            for *_, entry in top
        ]

    def _search_with_fzf(
        self,
        needle: str,
        *,
        fzf_options: Sequence[str],
        use_global_options: bool,
        limit: int,
    ) -> list[FileCompletion] | None:
        if not self.entries:
            return []
        if self._encoded_labels is None:
            self._encoded_labels = (
                b"\0".join(os.fsencode(entry.label) for entry in self.entries) + b"\0"
            )
            self._label_lookup = {entry.label: entry for entry in self.entries}
        matched_labels = _rank_with_fzf_bytes(
            needle,
            self._encoded_labels,
            self._label_lookup or {},
            fzf_options=fzf_options,
            use_global_options=use_global_options,
            limit=limit,
        )
        if matched_labels is None or self._label_lookup is None:
            return None
        return [
            FileCompletion(
                self._label_lookup[label].root / self._label_lookup[label].relative,
                label,
                self._label_lookup[label].is_directory,
            )
            for label in matched_labels
        ]


def _complete_direct_path(
    expanded: Path,
    query: str,
    *,
    limit: int,
    include_hidden: bool,
) -> list[FileCompletion]:
    parent = expanded if query.endswith("/") else expanded.parent
    prefix = "" if query.endswith("/") else expanded.name.lower()
    try:
        children: list[tuple[Path, bool]] = []
        with os.scandir(parent) as entries:
            for entry in entries:
                if not include_hidden and entry.name.startswith("."):
                    continue
                if prefix and not entry.name.lower().startswith(prefix):
                    continue
                try:
                    is_dir = entry.is_dir()
                except OSError:
                    continue
                children.append((Path(entry.path), is_dir))
    except OSError:
        return []
    children.sort(key=lambda item: (not item[1], item[0].name.lower()))
    return [
        FileCompletion(
            child,
            child.as_posix() + ("/" if is_directory else ""),
            is_directory,
        )
        for child, is_directory in children[:limit]
    ]


def find_file_completions(
    root: Path,
    query: str,
    indexed_files: Sequence[str],
    *,
    limit: int = 12,
    include_hidden: bool = False,
    fzf_options: Sequence[str] = (),
    use_global_fzf_options: bool = True,
    priority_directories: Sequence[str] = (),
) -> list[FileCompletion]:
    expanded = _expand_direct_query(query)
    if expanded is not None:
        return _complete_direct_path(expanded, query, limit=limit, include_hidden=include_hidden)

    needle = query.removeprefix("./")
    fuzzy_matches = _rank_with_fzf(
        needle,
        indexed_files,
        fzf_options=fzf_options,
        use_global_options=use_global_fzf_options,
        limit=limit,
    )
    if fuzzy_matches is not None:
        return [
            FileCompletion(root / relative, relative, relative.endswith("/"))
            for relative in fuzzy_matches
        ]

    lowered_needle = needle.lower()

    def ranked_candidates() -> Iterable[tuple[int, int, int, str]]:
        for relative in indexed_files:
            trimmed = relative.rstrip("/")
            name = trimmed.rsplit("/", 1)[-1].lower()
            lowered = relative.lower()
            score = _fuzzy_score(lowered_needle, lowered, relative, name)
            if score is None:
                continue
            dir_rank = _directory_priority_rank(relative, priority_directories)
            yield dir_rank, score, len(relative), relative

    ranked = heapq.nsmallest(
        limit,
        ranked_candidates(),
        key=lambda item: (item[0], item[1], item[2], item[3].lower()),
    )
    return [
        FileCompletion(root / relative, relative, relative.endswith("/"))
        for _, _, _, relative in ranked
    ]


def _expand_direct_query(query: str) -> Path | None:
    if not query.startswith(("/", "~")):
        return None
    try:
        return Path(query).expanduser()
    except (OSError, RuntimeError):
        # An incomplete or mistyped user expression such as `~.` is still editable.
        return None


def can_search_system_files(query: str) -> bool:
    return (
        len(query) >= SYSTEM_SEARCH_MIN_CHARACTERS
        and not query.startswith(("/", "~"))
        and "/" not in query
        and "\\" not in query
    )


def find_system_file_completions(
    root: Path,
    query: str,
    *,
    limit: int = 12,
    include_hidden: bool = False,
    skipped_directories: Sequence[str] = DEFAULT_SKIPPED_DIRECTORIES,
    exclude_patterns: Sequence[str] = (),
    exclude_paths: Iterable[Path] = (),
    system_search_roots: Sequence[Path] = (),
    fzf_options: Sequence[str] = (),
    use_global_fzf_options: bool = True,
    cancelled: Callable[[], bool] | None = None,
) -> list[FileCompletion]:
    """Find paths outside the project through the operating system's file index."""
    if not can_search_system_files(query) or (cancelled is not None and cancelled()):
        return []

    root = root.expanduser().resolve()
    excluded_paths = _resolve_excluded_paths(exclude_paths)
    raw_paths = search_system_file_index(
        query,
        limit=MAX_SYSTEM_CANDIDATES,
        timeout=1,
        roots=system_search_roots,
        cancelled=cancelled,
    )
    skipped = frozenset(skipped_directories)
    candidates: list[str] = []
    seen: set[str] = set()
    root_prefix = str(root).rstrip("/") + "/"
    for raw_path in raw_paths:
        if not raw_path.startswith("/") or raw_path in seen:
            continue
        seen.add(raw_path)
        if raw_path == str(root) or raw_path.startswith(root_prefix):
            continue
        parts = raw_path.split("/")[1:]
        if any(part in skipped for part in parts):
            continue
        if not include_hidden and any(part.startswith(".") for part in parts):
            continue
        if exclude_patterns and _matches_exclude_patterns(raw_path, exclude_patterns):
            continue
        if excluded_paths and _is_path_excluded(Path(raw_path), excluded_paths):
            continue
        candidates.append(raw_path)
        if len(candidates) >= MAX_SYSTEM_CANDIDATES:
            break

    if cancelled is not None and cancelled():
        return []
    if fzf_options:
        ranked = _rank_with_fzf(
            query,
            candidates,
            fzf_options=fzf_options,
            use_global_options=use_global_fzf_options,
            limit=limit * 4,
        )
    else:
        ranked = None
    if ranked is None:
        lowered_query = query.lower()
        scored_system: list[tuple[int, int, str]] = []
        for raw_path in candidates:
            trimmed = raw_path.rstrip("/")
            name = trimmed.rsplit("/", 1)[-1].lower()
            score = _fuzzy_score(lowered_query, raw_path.lower(), raw_path, name)
            if score is not None:
                scored_system.append((score, len(raw_path), raw_path))
        ranked = [
            item[2]
            for item in heapq.nsmallest(limit * 4, scored_system, key=lambda item: (item[0], item[1]))
        ]
    paths = candidates if not ranked else ranked
    completions: list[FileCompletion] = []
    for raw_path in paths:
        path = Path(raw_path)
        try:
            mode = path.stat().st_mode
        except OSError:
            continue
        is_directory = stat.S_ISDIR(mode)
        if not is_directory and not stat.S_ISREG(mode):
            continue
        completions.append(
            FileCompletion(
                path,
                path.as_posix() + ("/" if is_directory else ""),
                is_directory,
            )
        )
        if len(completions) >= limit:
            break
    return completions


def _rank_with_fzf_bytes(
    query: str,
    source: bytes,
    allowed: Iterable[str],
    *,
    fzf_options: Sequence[str],
    use_global_options: bool,
    limit: int,
) -> list[str] | None:
    fzf = shutil.which("fzf")
    if fzf is None:
        return None
    if not source:
        return []

    command = [
        fzf,
        *fzf_options,
        f"--filter={query}",
        "--scheme=path",
        "--tiebreak=pathname,index",
        "--read0",
        "--print0",
        "--no-multi-line",
    ]
    environment = os.environ.copy()
    if not use_global_options:
        environment.pop("FZF_DEFAULT_OPTS", None)
        environment.pop("FZF_DEFAULT_OPTS_FILE", None)
    try:
        result = subprocess.run(
            command,
            input=source,
            capture_output=True,
            check=False,
            env=environment,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode not in {0, 1}:
        return None

    allowed_set = allowed if isinstance(allowed, (frozenset, set, dict)) else frozenset(allowed)
    matches: list[str] = []
    start = 0
    while len(matches) < limit:
        end = result.stdout.find(b"\0", start)
        if end < 0:
            break
        raw_match = result.stdout[start:end]
        start = end + 1
        if not raw_match:
            continue
        relative = os.fsdecode(raw_match)
        if relative in allowed_set:
            matches.append(relative)
    return matches


def _rank_with_fzf(
    query: str,
    relative_paths: Sequence[str],
    *,
    fzf_options: Sequence[str],
    use_global_options: bool,
    limit: int,
) -> list[str] | None:
    if not relative_paths:
        return [] if shutil.which("fzf") is not None else None
    source = b"\0".join(os.fsencode(relative) for relative in relative_paths) + b"\0"
    return _rank_with_fzf_bytes(
        query,
        source,
        frozenset(relative_paths),
        fzf_options=fzf_options,
        use_global_options=use_global_options,
        limit=limit,
    )


def read_text_preview(path: Path) -> str | None:
    with path.open("rb") as file:
        data = file.read(MAX_PREVIEW_BYTES + 1)
    if b"\0" in data:
        return None

    truncated = len(data) > MAX_PREVIEW_BYTES
    try:
        text = data[:MAX_PREVIEW_BYTES].decode("utf-8")
    except UnicodeDecodeError:
        return None

    lines = text.splitlines(keepends=True)
    if len(lines) > MAX_PREVIEW_LINES:
        text = "".join(lines[:MAX_PREVIEW_LINES])
        truncated = True
    if truncated:
        text = text.rstrip() + "\n\n[Preview truncated]"
    return text
