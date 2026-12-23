# Ghostwriter

A fast terminal prompt composer for coding CLIs.

Built-in CLI input boxes break down once prompts get longer: mouse selection and block deletion are awkward, slash commands only expand at position zero and cannot be stacked, referencing the same file twice is tedious, and `@` file pickers crawl through virtual environments and build folders. Ghostwriter moves prompt composition into a dedicated editor with fast scoped file search, reusable attachments, mid-prompt slash completions, and streaming translation or dictation cleanup.

Ghostwriter separates composing and rewriting from delivery, and **never auto-submits** a prompt.

## What makes it faster to write prompts

- **Real text editing for long dictation:** Mouse drag-selection, bulk deletion, CJK-aware soft wrapping, and untruncated literal paste.
- **Reusable attachments with bulk controls:** Insert files, folders, or images via `@` autocomplete or the **Files → Tree** picker (`Ctrl+O`). Reference the same file as many times as needed in prose (with live reference counts in the side pane), **Insert** another reference at the cursor, **Replace** every occurrence across the prompt with another file in one step, or **Remove** all occurrences at once. Source files on disk are never copied or deleted.
- **Fast, scoped `@` file search:** Indexes your project in the background using `fd` or `rg --files` (with a fast `os.scandir` fallback) and ranks matches in memory in milliseconds. Configure `searchRoots`, `priorityDirectories`, `skipDirectories`, `excludePatterns`, `excludePaths`, `maxDepth`, and `systemSearch` so virtualenvs, caches, and unrelated folders stay out of your results.
- **Slash commands anywhere:** Insert `/prompt:<name>` templates and `/skill:<name>` invocations mid-sentence or stacked at the top of a prompt. Press `F3` to expand `/prompt:` references in place.
- **Fast streaming translation and dictation cleanup:** Press `F4` (or `F8` to run immediately with your last settings) to translate, tidy dictated speech, or both over a pooled Chat Completions connection with live streaming progress. Registered attachment markers are protected with opaque placeholders before anything leaves your machine, and results are always reviewed before replacing your draft.

## Install

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). Installing [`fd`](https://github.com/sharkdp/fd) or [`ripgrep`](https://github.com/BurntSushi/ripgrep) (`rg`) speeds up large-directory indexing.

```bash
git clone https://github.com/oblivion113/ghostwriter.git
cd ghostwriter
./scripts/setup
```

`./scripts/setup` installs the CLI commands (`ghostwriter`, `ghostwriter-agy`, `ghostwriter-edit`), detects which coding harnesses are installed on your machine (such as Pi or Antigravity CLI), and asks which ones you want to configure—nothing is modified for external tools unless you opt in.

Useful setup flags:

```bash
./scripts/setup --list                  # Check detected harnesses without changing anything
./scripts/setup --skip-integrations     # Install Ghostwriter CLI only
./scripts/setup --with antigravity      # Non-interactively configure a specific harness
```

You can also detect, enable, or remove harness integrations anytime inside Ghostwriter via **Settings → Configure integrations**.

For a minimal CLI-only install without running the setup script:

```bash
uv tool install --force --editable .
ghostwriter
```

## Files

**Files** starts in the target session's working directory, or the directory where Ghostwriter started if there is no target. Edit the path (`Ctrl+G`), cycle through matching folders with `Tab`, and press `Enter` to apply. Relative paths start at the displayed folder. `Esc` cancels. **↺** restores the target directory. Switching sessions resets the folder; refreshing the same session keeps it.

**Tree** (`Ctrl+O`) opens there. Use the arrows or `hjkl` to move, expand, and collapse. `Backspace` moves the tree root up. **Use folder** (`Ctrl+G`) makes the highlighted directory the first place `@` looks. To insert several files, mark each with `Space` or click its filename, then press `Ctrl+Enter`. Without marks, **Insert** uses the highlighted file or directory. **Replace** uses the same tree in single-selection mode.

## Select, copy, rewrite, and delete

Drag over text, select a line (`F6`), select a paragraph (`F9`, delimited by blank lines), or choose **All** (`Ctrl+A` or `F7`). The toolbar shows **Copy**, **Rewrite**, and **Delete** for the selection. **All → Delete** clears the draft and its references, never the files. Inject and Return always deliver the entire draft.

**Copy** (`F5`) formats references for the target. With no selection, `F5`, `F4`, and `F8` use the entire draft. **Ctrl+C** and **Cmd+C** (when forwarded by the terminal) copy the selected editor text verbatim, without path conversion. A terminal that intercepts Cmd+C controls its own clipboard.

Copied text preserves:

- Line breaks, blank lines, and indentation.
- Resolved `@path` file and folder references (relative to the project root, with `@"path with spaces"` quoting where needed).
- Skill invocations in the target's syntax and any expanded `/prompt:` templates.

## Specific integrations

### Pi (Live editor injection)

Ghostwriter ships a TypeScript Pi extension that connects running Pi TUI sessions over a local Unix socket.

1. Install Node.js/npm and a compatible Pi release, then opt in to Pi during `./scripts/setup` (or run `./scripts/setup --with pi`, or enable **Pi** inside **Settings → Configure integrations**).
2. Restart Pi or run `/reload` inside Pi.
3. Open `ghostwriter`. Live Pi sessions appear in **Target Session**, automatically syncing each session's working directory and loaded `/skill:<name>` list.
4. Press **`Ctrl+Enter`** (or click **Inject**) to replace the selected Pi session's unsent editor input. Ghostwriter never submits it—switch to Pi to review and send.

### Antigravity CLI (`agy`) (`$EDITOR` mode)

Antigravity CLI does not expose a plugin API to push unsent text from a separate window, so Ghostwriter integrates through `agy`'s built-in **`Ctrl+G` external editor** flow. When you press `Ctrl+G`, `agy` pauses its prompt box, opens its configured external editor on a temporary file holding your current unsent text, and reads the saved file right back into `agy`'s unsent input buffer when the editor exits.

#### One-time setup

Installing Ghostwriter installs the single-command wrapper `ghostwriter-agy` (no spaces or flags needed, so it works reliably with both `settings.json` and `$EDITOR`).

**Option A — Automatic opt-in setup (recommended):**

Run `./scripts/setup` and answer `y` when prompted for **Antigravity CLI**, run `./scripts/setup --with antigravity`, or toggle **Antigravity CLI** in Ghostwriter under **Settings → Configure integrations**. This sets `"editor": "ghostwriter-agy"` in `~/.gemini/antigravity-cli/settings.json` while preserving all other settings. Restart `agy` afterward.

**Option B — Manual shell environment:**

Add to `~/.zshrc` (or `~/.bashrc`):

```bash
export EDITOR="ghostwriter-agy"
export VISUAL="ghostwriter-agy"
```

Then reload your shell (`source ~/.zshrc`) and start a new `agy` session (an already-running `agy` process will not pick up environment changes until restarted).

*(For other CLIs that use `$EDITOR`, use `ghostwriter-edit`.)*

#### How to use it day-to-day

1. Start `agy` in your project directory as usual.
2. Whenever you want to compose or edit a prompt (whether `agy`'s input box is empty or already has text), press **`Ctrl+G`**.
3. Ghostwriter opens inside the same terminal with your current unsent text loaded. **Target Session** shows `Antigravity ($EDITOR)` along with your active project directory, `@` file search is scoped to that project, and local Antigravity skills (`.agents/skills/` and `~/.gemini/config/skills/`) are loaded for `/skill:` completion.
4. Compose your prompt: attach files with `@` or `Ctrl+O`, insert `/skill:` or `/prompt:` commands, or press `F4` / `F8` to translate and tidy dictation.
5. Press **`Ctrl+Enter`** (or click **Return**). Ghostwriter writes the formatted prompt—resolving `@path` references and converting `/skill:<name>` to Antigravity's native `/<name>` syntax—back to `agy` and exits automatically.
6. You return immediately to `agy` with the full formatted prompt in the unsent input box. Review it and press `Enter` to send. To cancel without writing your edits, use **`Ctrl+Q`** instead of **Return**.

> For **Antigravity 2.0** (desktop app) and **Antigravity IDE**, run `ghostwriter` standalone and use **Copy (`F5`)** to paste into the chat input.

## Quick configuration

Press **`F2`** or click **Settings** on the right side of the Prompt toolbar. Settings opens over the editor and resizes with the terminal pane. Use **Back** or **Esc** from a settings page to return to the menu without losing your place. **Close** or **Esc** at the menu returns to the prompt.

**Skills & Prompts** (`Ctrl+B`) opens on Skills. Use `↑` / `↓` to move across both lists or `←` / `→` to jump between sections. Hover to preview the source and frontmatter in **Details**. Clicking a row selects it without changing the draft. Press `Enter` or click **Insert** to insert the selected reference.

Use **Settings → Customize folders** to change the Markdown prompt folder or edit the ordered list of global skill folders. This does not install skills in a harness. See [Configuration](docs/configuration.md) for discovery rules.

### Rewrite API

Use **Settings → Configure rewrite API** to enter a base URL, model, and API key. The default is DeepSeek with thinking disabled; other Chat Completions-compatible endpoints can be configured here. The key is masked in the form and stored locally with `0600` permissions. To keep keys out of config files, leave the key blank and set:

```bash
export GHOSTWRITER_API_KEY="your-key"
```

Ghostwriter does not read `DEEPSEEK_API_KEY` or other tools' credentials.

### Scoped and prioritized file search

Open **Settings → Open config** (`settings.js`) to tailor search scope and ranking, then choose **Settings → Refresh**. For example:

```js
export default {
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
};
```

Matches in the **Files** folder rank first, followed by `searchRoots` in the order listed, with `priorityDirectories` boosted within each scope. Set `"systemSearch": false` to skip OS-wide Spotlight/`locate` lookups entirely, or restrict them with `systemSearchRoots`. See [Configuration](docs/configuration.md) for all options.

## Shortcuts

| Key | Action |
| --- | --- |
| `Ctrl+Enter` | Inject into Pi, **Return** in `--edit` mode, or run/accept inside dialogs |
| `F1` | Open Help and keyboard shortcuts |
| `F5` | Copy formatted selection or draft |
| `F6` / `F9` / `F7` | Select line / paragraph / all |
| `Ctrl+O` / `Ctrl+G` | Open file tree / edit Files folder |
| `Ctrl+B` | Open Skills & Prompts |
| `Ctrl+R` | Refresh targets, skills, templates, and file index |
| `F2` or `Ctrl+P` | Open Settings |
| `F3` | Expand `/prompt:` references |
| `F4` | Translate / tidy (open options) |
| `F8` | Quick translate / tidy (use last options) |
| `Ctrl+Q` | Quit (does not write unsaved changes in `--edit` mode) |
| `Tab` | Accept completion, or indent by 2 spaces in the prompt |
| `Escape` | Go back in Settings, or dismiss the current dialog or completion |

Standalone drafts are saved automatically on normal exit. In `$EDITOR` mode, **Return** writes to the file supplied by the calling tool and exits without sending the prompt. **Quit** leaves that file unchanged.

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

Agents can edit `settings.js` directly for user-requested configuration changes. See [AGENTS.md](AGENTS.md) for the file format and location. Start with [the repository map](docs/agent-reference.md) and [architecture](docs/architecture.md). Read [the Pi bridge reference](docs/pi-bridge.md) before changing its protocol. Keep API rewriting separate from target delivery and preserve explicit review before submission.

[MIT License](LICENSE).
