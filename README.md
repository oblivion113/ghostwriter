# Ghostwriter

A terminal input editor for coding tools: long dictation, attachments, reusable prompts, and API-based translation or rewriting.

The editor and rewrite API work independently of the delivery target. Pi injection is implemented; Antigravity integration is not. Injection replaces unsent input and **never submits it**.

## Install

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/oblivion113/ghostwriter.git
cd ghostwriter
uv tool install --force --editable .
ghostwriter
```

For Pi injection, also install Node.js/npm and a compatible Pi release, then run `./scripts/setup`. This registers the extension in Pi's user settings. Restart Pi or run `/reload`.

## Use

- Write or paste text without an application-level character cutoff. Long prose is not mistaken for an invalid file path. Memory and terminal rendering still impose practical limits.
- Choose **Attach**, drag files, or use `@` completion. Attachments reference original files; **Clear** empties input and references without deleting those files.
- Use `/prompt:<name>` for reusable prompts and `/skill:<name>` for skills exposed by the selected target. `F3` expands prompt references.
- Press `F4` to translate, tidy dictation, or both. Both default to English. Review, request revisions, or reject the result; it is not sent to a target automatically.
- Choose a target session and press `Ctrl+Enter` to replace its unsent input.

### Configure the rewrite API

Click **API** or press **F2**. Enter a base URL, model, and API key, then save. DeepSeek is preconfigured. The key is masked in the form but stored locally as plaintext with user-only file permissions.

Alternatively, leave the saved key blank and launch with Ghostwriter's own environment variable:

```bash
export GHOSTWRITER_API_KEY="your-key"
ghostwriter
```

Ghostwriter does not read `DEEPSEEK_API_KEY` or other tools' credentials. A saved key overrides the environment variable. **Settings → Open config** exposes custom system prompts and advanced options.

### Shortcuts

| Key | Action |
| --- | --- |
| `F2` | Configure rewrite API |
| `F3` | Expand prompt references |
| `F4` | Translate / tidy |
| `Ctrl+Enter` | Inject; run or save inside the relevant dialog |
| `Ctrl+O` | Attach files |
| `Ctrl+R` | Refresh targets and file search |
| `Ctrl+S` | Save draft |
| `Ctrl+Q` | Quit |
| `Tab` | Accept completion |
| `Escape` | Dismiss completion or dialog |

## Development

```bash
uv sync --dev
npm ci
./scripts/check
./scripts/build
```

API tests use mocked HTTP; no real key is required. For Python-only checks, run `uv run ruff check .` and `uv run pytest`.

- [Configuration](docs/configuration.md)
- [Rewrite behavior and privacy](docs/rewrite.md)
- [Development](docs/development.md)

## For Agents

Start with [the repository map](docs/agent-reference.md) and [architecture](docs/architecture.md). Read [the Pi bridge reference](docs/pi-bridge.md) before changing its protocol. Keep API rewriting separate from target delivery and preserve explicit review before submission.

[MIT License](LICENSE).
