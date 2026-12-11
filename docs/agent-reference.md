# Agent Reference

Ghostwriter is a terminal input editor with direct API rewriting. Pi delivery is implemented; Antigravity is not. This page is a repository map, not automatically loaded harness context.

## Code

- `app.py`: Textual UI and orchestration
- `model.py`, `storage.py`, `config.py`: draft state, persistence, settings
- `targets.py`: target/provider contracts; `pi.py`: current implementation
- `rewrite/`: API client, prompts, attachment protection, review, key configuration
- `files.py`, `system_search.py`, `completions.py`: bounded search and completions
- `prompt_templates.py`, `prompt_screens.py`: reusable prompts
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
- Long pasted prose falls back to text when path probing fails.
- Keep documentation short; detailed contracts belong beside their implementation or in focused references.
