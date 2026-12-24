# Ghostwriter

Agents may edit the user's `settings.js` directly when asked to change preferences. On macOS it lives at `~/Library/Application Support/ghostwriter/settings.js`. On other platforms use `platformdirs.user_config_path("ghostwriter") / "settings.js"`. The app imports `config.json` once, so editing that older file will not update an existing installation.

Keep the `export default { ... };` wrapper and use strict JSON inside it. Ghostwriter reads data, not executable code. Change only the requested keys and preserve unrelated settings. Never print API keys or commit user configuration. See [configuration](docs/configuration.md) for field names. **Settings → Refresh** applies manual edits.

For code changes, start with [the repository map](docs/agent-reference.md). Run `./scripts/check` with isolated test state. Do not use live API credentials for tests. Returning from `$EDITOR` mode must write only to the supplied temporary file and never submit a prompt.
