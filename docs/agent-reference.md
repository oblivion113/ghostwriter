# Agent Reference

Wellspring is a terminal prompt composer with direct API rewriting. It integrates with coding CLIs (Claude Code, Pi, Antigravity CLI, and other `$EDITOR`-capable tools) through standard `Ctrl+G` external editor handoff (`--edit`), and works standalone via clipboard copy (`F5`). This page is a repository map, not automatically loaded harness context.

Agents may edit the local `settings.js` directly when the user asks for a settings change. See [configuration](configuration.md) for field names and validation rules. Do not print API keys or check in user settings.

## Code

- `__init__.py`: CLI entry points (`wellspring`, `wellspring-edit`, `wellspring-agy`, `wellspring-claude`, `wellspring-pi`), TTY stdio rebinding, and lazy `WellspringApp` export
- `app.py`: `WellspringApp` UI orchestration, background workers, attachment preview coordination, and responsive splits
- `widgets.py`: workspace widgets (`PromptTextArea`, `PromptPane`, `WritingArea`, `DragHandle`, `FolderInput`, `SessionBanner`) and layout breakpoints
- `screens.py`: centered modal dialogs (`SettingsPopup`, `SettingsMenu`, `KeymapScreen`, `IntegrationsScreen`, `FolderSettingsScreen`, `FileTreeScreen`, `PromptTemplateScreen`)
- `draft_tabs.py`: responsive draft tabs (`DraftTabs`) and `TabOptions` dialog
- `image_preview.py`: local Kitty graphics thumbnail preview panel (`PreviewPanel`)
- `themes.py`: signature color palettes (`obsidian-ink`, `sumi-jade`, `velvet-plum`, `parchment`), CSS variable generation, and `TextAreaTheme` builder
- `wellspring.tcss`: theme-driven stylesheet with zero hardcoded colors
- `model.py`: `Attachment`, `Draft`, `DraftWorkspace`, `DraftStore`, longest-first token counting/mutation, `@path` serialization, and shared atomic writes
- `delivery.py`: native OS clipboard copy (`pbcopy`, `wl-copy`, `xclip`, `xsel`, `clip`) and `$EDITOR` (`Ctrl+G`) session handoff (`EditorSession`)
- `config.py`: validated settings (`WellspringConfig`, `ConfigStore`) and desktop file opener
- `library.py`: shared Markdown frontmatter parser, `Skill` discovery (project ancestors + global folders), and `PromptTemplate` loading/expansion
- `files.py`: multi-root `fd`/`rg`/Python file indexing, platform system search (`mdfind`/`locate`), in-memory fuzzy ranking, and text previews
- `completions.py`: `@` and `/` completion grammar, filtering, and `CompletionController`
- `integrations.py`: stdlib-only harness detection and opt-in setup (shared by `./scripts/setup` and Settings UI)
- `wellspring-prompt.ts`: Pi extension for the main prompt only. Pi dialogs use the same temporary filenames, so the extension handles the key in the prompt instead of changing Pi's editor settings.
- `rewrite/`: streaming Chat Completions client (`api.py`), attachment protection and session logic (`service.py`), and config/review/API screens (`screens.py`)
- `wrapping.py`: single-pass CJK-aware soft wrapping (`natural_wrap_offsets`, `NaturalWrappedDocument`)

Paths above are under `src/wellspring/` unless stated otherwise. Read [architecture.md](architecture.md) for module boundaries.

## Verify

```bash
./scripts/check
./scripts/build
```

Tests run in parallel via `pytest-xdist` with isolated app state and must not use real keys or modify user configuration. `./scripts/setup` changes user-level installation and external harness settings; it is not a test prerequisite. `integrations.py` must stay stdlib-only because `./scripts/setup` runs it without syncing the project environment.

## Preserve

- `$EDITOR` mode writes back to the temporary file on Return (`Ctrl+Enter`) and leaves it untouched on Quit (`Ctrl+Q`); Wellspring never submits prompts.
- Rewrite APIs and delivery remain independent.
- Attachment markers are protected before API calls; file contents stay local.
- Failed or incomplete API results preserve the draft; history is workflow-local.
- Pasting always inserts literal text with no character cutoff.
- Keep all UI colors theme-driven via `themes.py` variables rather than hardcoded hex values in stylesheets or widgets.
