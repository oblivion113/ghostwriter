# Agent Reference

Ghostwriter is a terminal prompt composer with direct API rewriting. It integrates with coding CLIs (Claude Code, Pi, Antigravity CLI, and other `$EDITOR`-capable tools) through standard `Ctrl+G` external editor handoff (`--edit`), and works standalone via clipboard copy (`F5`). This page is a repository map, not automatically loaded harness context.

Agents may edit the local `settings.js` directly when the user asks for a settings change. See [configuration](docs/configuration.md) for keys and migration rules. Do not print API keys or check in user settings.

## Code

- `app.py`: Textual UI, orchestration, background workers, attachment preview, responsive layout
- `themes.py`: curated signature color palettes (`obsidian-ink`, `sumi-jade`, `velvet-plum`, `parchment`), CSS variable generation, and `TextAreaTheme` builder
- `ghostwriter.tcss`: theme-driven stylesheet with zero hardcoded colors
- `settings_screens.py`: centered Settings, Theme, and standalone Help overlays
- `model.py`, `storage.py`, `config.py`, `clipboard.py`: draft state, `@path` serialization, persistence, settings, clipboard
- `skills.py`: `Skill` metadata and local `SKILL.md` discovery (project ancestors + global folders)
- `editor_session.py`: `$EDITOR` (`Ctrl+G`) session handoff, caller detection (`claude`, `pi`, `antigravity`, generic), and syntax formatting
- `integrations.py`, `integration_screens.py`: opt-in harness configuration (shared by `./scripts/setup` and Settings UI)
- `ghostwriter-prompt.ts`: Pi extension for the main prompt only. Pi dialogs use the same temporary filenames, so the extension handles the key in the prompt instead of changing Pi’s editor settings.
- `rewrite/`: streaming Chat Completions client, prompts, attachment protection, review, key configuration
- `file_screens.py`: folder input and multi-select directory tree
- `files.py`, `system_search.py`, `completions.py`: multi-root `fd`/`rg`/Python indexing, in-memory fuzzy search, completions
- `prompt_templates.py`, `prompt_screens.py`: reusable prompts, the skill browser, and folder settings
- `wrapping.py`: single-pass CJK-aware soft wrapping

Paths above are under `src/ghostwriter/` unless stated otherwise. Read [architecture.md](architecture.md) for module boundaries.

## Verify

```bash
./scripts/check
./scripts/build
```

Tests must not use real keys or modify user configuration. `./scripts/setup` changes user-level installation and external harness settings; it is not a test prerequisite.

## Preserve

- `$EDITOR` mode writes back to the temporary file on Return (`Ctrl+Enter`) and leaves it untouched on Quit (`Ctrl+Q`); Ghostwriter never submits prompts.
- Rewrite APIs and delivery remain independent.
- Attachment markers are protected before API calls; file contents stay local.
- Failed or incomplete API results preserve the draft; history is workflow-local.
- Pasting always inserts literal text with no character cutoff.
- Keep all UI colors theme-driven via `themes.py` variables rather than hardcoded hex values in stylesheets or widgets.
