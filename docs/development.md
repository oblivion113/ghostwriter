# Development

Python 3.12+ and uv are required.

```bash
uv sync --dev
./scripts/check
./scripts/build
```

`check` runs Ruff and pytest. `build` writes Python distributions to `dist/`. Generated files are ignored by Git.

To launch locally during development:

```bash
uv run wellspring
uv run wellspring --caller pi --edit /tmp/test-prompt.txt
uv run wellspring-agy /tmp/antigravity-prompt-test.txt
```

Tests isolate app state and mock HTTP; they need no real credentials or running coding tool. Coverage includes long paste, All → Delete, API settings, review history and errors, `$EDITOR` handoff for Claude Code, Pi, and Antigravity, and theme consistency across all signature palettes.

## Local installation

`uv tool install --force --editable .` installs `wellspring`, `wellspring-pi`, `wellspring-agy`, `wellspring-claude`, and `wellspring-edit`. Rerun it after runtime dependencies change.

`./scripts/setup` reuses existing CLI commands or installs them if any are missing. It can configure Pi (`~/.pi/agent/extensions/wellspring-prompt.ts`), Antigravity CLI (`~/.gemini/antigravity-cli/settings.json`), and Claude Code (`env.VISUAL` in `~/.claude/settings.json`) without syncing the development environment.

## Troubleshooting

- Rewrite errors: open **Settings → Configure rewrite API**. Check the key, endpoint, model, account balance, and context or output limits.
- External editor not opening on `Ctrl+G`: check that Pi loaded `wellspring-prompt.ts` and can find `wellspring-pi` on `PATH`. For other tools, check `"editor"` in `~/.gemini/antigravity-cli/settings.json`, or `env.VISUAL` in `~/.claude/settings.json`, and restart the calling CLI after changing environment variables.
- Terminal input: use a terminal with mouse reporting and bracketed paste. Multiplexers must pass these events through.

## Changes and releases

Add migration tests before changing persisted data. Keep all colors defined through `src/wellspring/themes.py` variables rather than hardcoded values.

Before release, update package versions and the changelog, run checks and builds, inspect package contents, and verify `Ctrl+G` round-trips in Claude Code, Pi, and Antigravity CLI.

To uninstall:

```bash
uv tool uninstall wellspring
```
