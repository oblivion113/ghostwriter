# Development

Python 3.12+ and uv are required. Node.js/npm are needed for the Pi extension and combined checks. Pi itself is needed only for manual injection testing.

```bash
uv sync --dev
npm ci
./scripts/check
./scripts/build
```

`check` runs TypeScript checking, Ruff, and pytest. `build` writes the extension to `build/pi/` and Python distributions to `dist/`. Generated files are ignored by Git.

For Python-only work:

```bash
uv run ruff check .
uv run pytest
uv run ghostwriter
```

Tests isolate app state and mock HTTP; they need no real credentials or running coding tool. Coverage includes long paste, All → Delete, API settings, review history/errors, multiple delivery providers, and the Pi socket protocol.

## Local installation

`uv tool install --force --editable .` installs the editor without Pi. Rerun it after runtime dependencies change.

`./scripts/setup` additionally builds the extension and registers this repository through `pi install`, changing user-level Pi settings. Restart Pi or run `/reload` afterward. For temporary testing, use `pi -e ./extensions/ghostwriter.ts`.

## Troubleshooting

- Missing Pi target: check `pi list`, `/ghostwriter-status`, the registry under `<Pi agent dir>/run/ghostwriter/`, and **Ctrl+R**.
- Rejected injection: refresh after a session, working-directory, or process change. Target validation intentionally rejects stale requests.
- Rewrite errors: open **Settings → Configure rewrite API**. Check the key, endpoint, model, account balance, and context/output limits. Pi credentials are not used.
- Terminal input: use a terminal with mouse reporting and bracketed paste. Multiplexers must pass these events through.

## Changes and releases

Keep protocol constants, validation, and tests synchronized between Python and TypeScript. Add migration tests before changing persisted data. New target integrations implement `TargetProvider` and `Target`; do not add transport-specific branches to the editor.

Before release, update package versions and the changelog, run checks/builds, inspect package contents, and manually verify a non-submitting Pi injection. Automated API tests do not replace a real-provider smoke test.

To uninstall:

```bash
./scripts/uninstall-pi-extension
uv tool uninstall ghostwriter
```
