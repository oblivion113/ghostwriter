# Changelog

All notable changes to Wellspring will be documented here. The project follows semantic versioning once releases are tagged.

## Unreleased

- Renamed the project, package, and CLI commands from Ghostwriter (`ghostwriter*`) to Wellspring (`wellspring*`), moving configuration to `user_config_path("wellspring")` and environment variables to `WELLSPRING_API_KEY` / `WELLSPRING_IMAGE_PROTOCOL`.
- Consolidated the codebase into deeper modules (`widgets.py`, `screens.py`, `delivery.py`, `library.py`, unified `model.py` and `files.py`), removed external `fzf` delegation and obsolete pre-Wellspring migrations, rewrote CJK wrapping to run in a single pass without double-wrapping edits, fixed prefix-overlapping attachment replacement and reconciliation, and parallelized the test suite with `pytest-xdist`.
- Scoped Pi's `Ctrl+G` integration to the main prompt via `~/.pi/agent/extensions/wellspring-prompt.ts`.
- Scoped `wellspring-agy` to Antigravity CLI prompt buffers (`antigravity-prompt-*` / `jetski-prompt-*`) and forwarded all other files (artifacts, `/open`, `/keybindings`, project setup scripts) to `$EDITOR` (or `vim`/`vi`).
- Added an opt-in Claude Code integration that binds `Ctrl+G` through `env.VISUAL` in its user settings, converts `/skill:<name>` to `/<name>` in prompt buffers, passes everything else (plans, `/memory` files) to the regular editor, and discovers `.claude/skills`.
- Fixed `./scripts/setup` so configuring Pi, Antigravity, or Claude Code reuses installed Wellspring commands without creating a project `.venv` or installing development dependencies.
- Fixed long dictation/paste crashes caused by probing prose as a filesystem path; invalid path input remains untruncated editor text.
- Replaced Pi RPC rewriting with a direct asynchronous Chat Completions client, DeepSeek defaults, configurable system prompts, and workflow-local multi-turn history.
- Added masked API configuration under Settings, with a dedicated `WELLSPRING_API_KEY` environment variable and no automatic reuse of shared provider credentials.
- Refined translation and dictation prompts: English by default, precise proper names, preserved requirements, no execution of the input, and no clarification requests for missing context.
- Separated target discovery and delivery behind small protocols, renamed the session selector, and retained Pi as the current implementation without adding Antigravity transport.
- Fixed Ctrl+Enter precedence so modal run/save actions do not trigger target injection.
- Preserved drafts on API errors, timeouts, and truncated output; retained review candidates when revision requests fail.
- Added a Clear button that empties input and attachment references without deleting source files, and fixed action-row overlap in short stacked layouts.
- Migrated legacy rewrite settings with a pre-API configuration backup and documented standalone installation, the existing Pi integration, and planned Antigravity support.

- Added a `/` completion menu that routes `/s` to `/skill:` and `/p` to `/prompt:`, then opens the corresponding Skill or Prompt list after Tab completion.
- Separated completion grammar and filtering from Textual rendering, added focused unit coverage, and aligned model and storage tests with their source-module boundaries.
- Changed in-project attachment markers from ambiguous basenames to paths relative to the selected Pi working directory.
- Added simple Prompt templates from a configurable, separately defaulted directory, with optional descriptions, a compact insert/expand picker, Settings-based folder refresh, `/prompt:<name>` completion aligned with Skills, direct `F3` expansion, and preserved line breaks.
- Prevented the horizontal split from pushing the side pane beyond the viewport, removed the redundant app-name header, and renamed **Reload config** to **Refresh**; the broader command also refreshes targets, Prompt templates, Skills, and file indexes.
- Expanded `@` completion to the operating system's file index, with selected-project matches first plus debounced, bounded, and cancellable background searches.
- Added configurable attachment path display: compact names inside Pi's working directory and absolute paths outside by default, or full paths everywhere.
- Fixed crashes from incomplete `~` path expressions and restored additional `@` completions on the same prompt line.
- Added folder attachments with trailing-slash markers to `@` completion and kept Git-locally-excluded paths searchable.
- Persisted Theme palette choices through a validated `ui.theme` configuration field.
- Replaced the auto-loaded `AGENTS.md` with an opt-in agent reference page.
- Added target-aware `/skill:<name>` completion anywhere in the prompt, with Tab insertion, one-line descriptions, and highlighted skill tokens.
- Reserved visible space for prompt actions in compact and stacked layouts.
- Consolidated Pi target identity into one concise scrollable list.
- Added unified JSON configuration for provider/model rewrite agents, languages, extra instructions, RPC warm-up, and custom prompts, with default-editor and live-reload controls.
- Kept one isolated rewrite RPC process warm across workflows while resetting conversation state and cleaning it up on exit.
- Prevented the default rewrite prompt from adding headings to short, single-section drafts.
- Added optional `fd` indexing and `fzf` fuzzy ranking for `@` completion, with configurable exclusions and a hidden/cache-free Python fallback.
- Fixed duplicate terminal paste and speech-recognition insertion caused by re-running Textual's default handlers.
- Soft-wrapped prompt text without horizontal scrolling and replaced the expanded Pi target list with a dropdown that has no selectable empty entry.
- Removed SVG screenshot export, limited themes to comfortable dark palettes, kept prompt prose white, and highlighted attachment markers in the editor.
- Forced a full Pi repaint after injection so changed line prefixes and wrapping no longer leave stale editor cells.
- Kept attachment markers highlighted on the active line and added natural wrapping for mixed CJK prose without changing the saved text.
- Removed the top bar, duplicate API entry, and widget Maximize/Minimize commands. Settings (`F2`) moves with the Prompt toolbar. Its dialogs resize with the terminal pane, and Back returns to the previous menu without clearing the search.
- Switch to a stacked layout in narrower terminal splits. Removed the prompt Save action and `Ctrl+S`; standalone drafts still save on normal exit, and `$EDITOR` mode writes on Return.

## 0.2.0 - 2026-08-29

- Added protected translation and tidying through isolated Pi RPC sessions.
- Unified drag, native picker, and `@` autocomplete attachment workflows.
- Added raw text and image previews with atomic attachment removal.
- Added responsive, scrollable panes with independent mouse-draggable dividers.
- Replaced the generic adapter layer with a focused Pi bridge client and extension.
- Added reproducible Python and TypeScript builds, Pi package metadata, setup automation, and contributor documentation.

## 0.1.0 - 2026-08-28

- Added the initial Textual composer, persistent drafts, Pi target discovery, and non-submitting editor injection.
