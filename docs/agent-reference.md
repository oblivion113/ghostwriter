# Agent Reference

Ghostwriter is a terminal input editor with direct API rewriting. Delivery supports Pi socket injection, clipboard copy (`F5`), and `$EDITOR` mode (`--edit`, compatible with Antigravity CLI `Ctrl+G`). This page is a repository map, not automatically loaded harness context.

Agents may edit the local `settings.js` directly when the user asks for a settings change. See [configuration](configuration.md) for keys and migration rules. Do not print API keys or check in user settings.

## Code

- `app.py`: Textual UI and orchestration
- `settings_screens.py`: Settings, Theme, and standalone Help overlays
- `model.py`, `storage.py`, `config.py`, `clipboard.py`: draft state, `@path` serialization, persistence, settings, clipboard
- `targets.py`: target/provider contracts; `pi.py`: Pi socket implementation; `editor_target.py`: `$EDITOR` mode target and local skill discovery
- `integrations.py`, `integration_screens.py`: extensible harness detection and opt-in configuration (shared by `./scripts/setup` and Settings UI)
- `rewrite/`: streaming Chat Completions client, prompts, attachment protection, review, key configuration
- `file_screens.py`: Files path completion and the multi-select tree
- `files.py`, `system_search.py`, `completions.py`: multi-root `fd`/`rg`/Python indexing, in-memory fuzzy search, completions
- `prompt_templates.py`, `prompt_screens.py`: reusable prompts, the skill browser, and folder settings
- `wrapping.py`: single-pass CJK-aware soft wrapping
- `extensions/ghostwriter.ts`: Pi registry and editor bridge

Paths above are under `src/ghostwriter/` unless stated otherwise. Read [architecture.md](architecture.md) for boundaries and [pi-bridge.md](pi-bridge.md) before changing Pi integration.

## Verify

```bash
./scripts/check
./scripts/build
```

Tests must not use real keys, modify user configuration, or contact live sessions. `./scripts/setup` changes user-level installation and Pi settings; it is not a test prerequisite.

## Preserve

- Delivery replaces unsent input, never submits it.
- Rewrite APIs and delivery targets remain independent.
- Attachment markers are protected before API calls; file contents stay local.
- Failed/incomplete API results preserve the draft; history is workflow-local.
- Pasting always inserts literal text with no character cutoff.
- Keep documentation short; detailed contracts belong beside their implementation or in focused references.
