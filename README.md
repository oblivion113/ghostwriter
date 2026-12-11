# Ghostwriter

A fast terminal prompt composer for coding CLIs.

Built-in CLI input boxes get in the way once prompts grow past a couple of lines: mouse selection is awkward, slash commands only expand at position zero and cannot be stacked, referencing the same file twice is clumsy, and `@` file pickers crawl through virtual environments and build folders. Ghostwriter moves prompt composition into a dedicated editor with fast scoped file search, reusable attachments, mid-prompt slash completions, and streaming translation or dictation cleanup.

## Delivery: Pi, Antigravity, and any CLI

Ghostwriter separates editing and rewriting from delivery, and **never auto-submits** a prompt:

- **Pi live injection (`Ctrl+Enter`):** Discovers running Pi sessions over a local Unix socket and replaces Pi's unsent editor buffer directly.
- **Clipboard copy (`F5` / Copy):** Copies the formatted prompt—preserving line breaks, indentation, and resolved `@path` references—straight to your system clipboard. Works with **Antigravity 2.0**, **Antigravity IDE**, **`agy` CLI**, Claude Code, or any other tool.
- **Native `$EDITOR` mode (`ghostwriter --edit <file>`):** Works directly with **Antigravity CLI (`agy`)** via `Ctrl+G` (and any CLI that honors `$EDITOR`). Press `Ctrl+G` in `agy` to compose in Ghostwriter, then press `Ctrl+Enter` (**Return**) to write the formatted prompt back into `agy`'s unsent input buffer:
  ```bash
  export EDITOR="ghostwriter --edit"
  ```

> **Why there is no separate Antigravity socket plugin:** Unlike Pi's TypeScript extension API (`ctx.ui.setEditorText`), Antigravity's plugin and hook system does not expose an API to replace an active session's unsent composer text without submitting. Clipboard **Copy** (`F5`) and **`$EDITOR` mode (`Ctrl+G`)** cover Antigravity reliably without brittle workarounds.

## What makes it faster to write prompts

- **Real text editing for long dictation:** Mouse drag-selection, bulk deletion, CJK-aware soft wrapping, and untruncated paste—long prose is never misread as an invalid file path.
- **Reusable attachments with bulk controls:** Attach files, folders, or images via `@` completion, drag-and-drop, or `Ctrl+O`. Reference the same file as many times as needed in prose (with live reference counts in the side pane), **Insert** another reference at the cursor, **Replace** every occurrence across the prompt with another file in one step, or **Remove** all occurrences at once. Source files on disk are never copied or deleted.
- **Fast, scoped `@` file search:** Indexes your project in the background using `fd` or `rg --files` (with a fast `os.scandir` fallback) and ranks matches in memory in milliseconds. Configure `searchRoots`, `priorityDirectories`, `skipDirectories`, `excludePatterns`, `excludePaths`, `maxDepth`, and `systemSearch` so virtualenvs, caches, and unrelated folders stay out of your results.
- **Slash commands anywhere:** Insert `/prompt:<name>` templates and target `/skill:<name>` invocations mid-sentence or stacked at the top of a prompt. Press `F3` to expand `/prompt:` references in place.
- **Fast streaming translation and dictation cleanup:** Press `F4` (or `F8` to run immediately with your last settings) to translate, tidy dictated speech, or both over a pooled Chat Completions connection with live streaming progress. Registered attachment markers are protected with opaque placeholders before anything leaves your machine, and results are always reviewed before replacing your draft.

## Install

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). Installing [`fd`](https://github.com/sharkdp/fd) or [`ripgrep`](https://github.com/BurntSushi/ripgrep) (`rg`) speeds up large-directory indexing.

```bash
git clone https://github.com/oblivion113/ghostwriter.git
cd ghostwriter
uv tool install --force --editable .
ghostwriter
```

For Pi live injection, install Node.js/npm and a compatible Pi release, then run `./scripts/setup` to register the Pi extension in user settings. Restart Pi or run `/reload`.

## Quick configuration

### Rewrite API (`F2`)

Click **API** or press `F2` to enter a base URL, model, and API key (DeepSeek is preconfigured with thinking disabled for low latency). The key is masked in the form and stored locally with `0600` permissions. To keep keys out of config files, leave the key blank and set:

```bash
export GHOSTWRITER_API_KEY="your-key"
```

Ghostwriter does not read `DEEPSEEK_API_KEY` or other tools' credentials.

### Scoped and prioritized file search

Open **Settings → Open config** (`config.json`) to tailor search scope and ranking, then choose **Refresh** (`Ctrl+R`):

```json
{
  "fileSearch": {
    "searchRoots": ["~/code/shared", "~/Documents/notes"],
    "priorityDirectories": ["src", "docs"],
    "excludePatterns": ["*.pyc", "*.min.js", "*.lock"],
    "excludePaths": ["~/Library"],
    "respectGitignore": false,
    "maxDepth": 8,
    "indexer": "auto",
    "systemSearch": false
  }
}
```

Current project files rank first, followed by `searchRoots` in the order listed, with `priorityDirectories` boosted within each scope. Set `"systemSearch": false` to skip OS-wide Spotlight/`locate` lookups entirely, or restrict them with `systemSearchRoots`. See [Configuration](docs/configuration.md) for all options.

## Shortcuts

| Key | Action |
| --- | --- |
| `Ctrl+Enter` | Inject into target (or **Return** in `--edit` mode; run/accept inside dialogs) |
| `F5` | Copy formatted prompt to clipboard |
| `Ctrl+O` | Attach files |
| `Ctrl+R` | Refresh targets, skills, templates, and file index |
| `Ctrl+S` | Save draft |
| `F2` | Configure rewrite API |
| `F3` | Expand `/prompt:` references |
| `F4` | Translate / tidy (open options) |
| `F8` | Quick translate / tidy (use last options) |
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
