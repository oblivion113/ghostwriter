# Ghostwriter

A fast terminal prompt composer for coding CLIs.

Built-in CLI input boxes break down once prompts get longer: mouse selection and block deletion are awkward, slash commands only expand at position zero and cannot be stacked, referencing the same file twice is tedious, and `@` file pickers crawl through virtual environments and build folders. Ghostwriter moves prompt composition into a dedicated editor with fast scoped file search, reusable attachments, mid-prompt slash completions, and streaming translation or dictation cleanup.

Ghostwriter integrates uniformly with Claude Code, Pi, Antigravity CLI, and other coding CLIs through standard **`Ctrl+G` (`$EDITOR`)** handoff, and works standalone via clipboard copy (`F5`). It **never auto-submits** a prompt.

## What makes it faster to write prompts

- **Real text editing for long dictation:** Mouse drag-selection, bulk deletion, CJK-aware soft wrapping, and untruncated literal paste.
- **Reusable attachments with bulk controls:** Insert files, folders, or images via `@` autocomplete or the **Files → Tree** picker (`Ctrl+O`). Reference the same file as many times as needed (with live reference counts in the side pane), **Insert** another reference at the cursor, **Replace** every occurrence across the prompt in one step, or **Remove** all occurrences at once. Source files on disk are never copied or deleted.
- **Fast, scoped `@` file search:** Indexes your project in the background using `fd` or `rg --files` (with an `os.scandir` fallback) and ranks matches in memory in milliseconds. Configure `searchRoots`, `priorityDirectories`, `skipDirectories`, `excludePatterns`, `excludePaths`, `maxDepth`, and `systemSearch` to keep virtualenvs and build trees out of results.
- **Slash commands anywhere:** Insert `/prompt:<name>` templates and `/skill:<name>` invocations mid-sentence or stacked at the top of a prompt. Press `F3` to expand `/prompt:` references in place.
- **Fast streaming translation and dictation cleanup:** Press `F4` (or `F8` to run immediately with your last settings) to translate, tidy dictated speech, or both over a pooled Chat Completions connection with live streaming progress. Registered attachment markers are protected with opaque placeholders before anything leaves your machine, and results are always reviewed before replacing your draft.
- **Curated editorial themes:** Four cohesive palettes (`Obsidian Ink`, `Sumi Jade`, `Velvet Plum`, and daylight `Parchment`) that style every surface, border, token, and button consistently.

## Install

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). Installing [`fd`](https://github.com/sharkdp/fd) or [`ripgrep`](https://github.com/BurntSushi/ripgrep) (`rg`) speeds up large-directory indexing.

```bash
git clone https://github.com/oblivion113/ghostwriter.git
cd ghostwriter
./scripts/setup
```

`./scripts/setup` checks `PATH` and uv’s tool bin directory for `ghostwriter`, `ghostwriter-pi`, `ghostwriter-agy`, `ghostwriter-claude`, and `ghostwriter-edit`. If all five commands are available, it skips installation. You can rerun setup to configure Pi, Antigravity CLI, or Claude Code without creating a project `.venv` or installing development tools.

If setup finds the commands outside `PATH`, run `uv tool update-shell` and open a new terminal so Pi and Antigravity can find them.

Useful setup flags:

```bash
./scripts/setup --list                      # Check detected harnesses without changing anything
./scripts/setup --skip-integrations         # Install Ghostwriter CLI commands only
./scripts/setup --with claude               # Configure one harness; repeat --with for pi, antigravity
```

To force a reinstall from this checkout (for example, after runtime dependencies change):

```bash
uv tool install --force --editable .
ghostwriter
```

## Using Ghostwriter with `Ctrl+G` (`$EDITOR` mode)

**Claude Code**, **Pi**, and **Antigravity CLI** open your configured external editor when you press **`Ctrl+G`**. Ghostwriter opens inside the same terminal with your unsent text loaded, scopes `@` file search and local skill discovery to your current project directory, and writes the formatted prompt back to the calling CLI's unsent input box when you press **`Ctrl+Enter`** (or click **Return ↵**). Press **`Ctrl+Q`** to cancel without changing the buffer.

### Claude Code (`ghostwriter-claude`)

Run `./scripts/setup --with claude` (or toggle **Claude Code (Ctrl+G)** inside Ghostwriter via **Settings → Configure integrations**). This sets `"VISUAL": "ghostwriter-claude"` in the `env` block of `~/.claude/settings.json` (or `$CLAUDE_CONFIG_DIR/settings.json`) while preserving all other settings. Your shell's `$EDITOR` is not changed. Restart `claude` afterward.

Ghostwriter recognizes Claude Code's prompt buffer by its `claude-prompt-*` filename and converts `/skill:<name>` to Claude Code's native `/<name>` syntax.

Claude Code has one editor setting for everything, so `ghostwriter-claude` passes everything except the prompt, such as plans and `CLAUDE.md` through `/memory`, to your regular editor: `$EDITOR` if set, otherwise VS Code (`code`), otherwise `vi`.

### Pi (`ghostwriter-pi`)

**Option A — Automatic one-shot setup (recommended):**

Run `./scripts/setup --with pi` (or toggle **Pi (Ctrl+G)** inside Ghostwriter via **Settings → Configure integrations**). This adds a scoped `pi()` wrapper block to your shell profile (`~/.zshrc`, `~/.bashrc`, or `~/.config/fish/config.fish`) so `pi` always launches `ghostwriter-pi` on `Ctrl+G` without changing your global `$EDITOR` for other tools. Reload your shell (`source ~/.zshrc`) or open a new terminal afterward.

**Option B — Manual shell environment:**

```bash
export VISUAL="ghostwriter-pi"
export EDITOR="ghostwriter-edit"
```

Reload your shell and start a new `pi` session. Press `Ctrl+G` anytime to compose in Ghostwriter; `/skill:<name>` invocations and `@path` references are preserved in Pi's native syntax.

### Antigravity CLI (`ghostwriter-agy`)

**Option A — Automatic opt-in setup (recommended):**

Run `./scripts/setup --with antigravity` (or toggle **Antigravity CLI** inside Ghostwriter via **Settings → Configure integrations**). This sets `"editor": "ghostwriter-agy"` in `~/.gemini/antigravity-cli/settings.json` while preserving all other settings. Your shell's `$EDITOR` is not changed. Restart `agy` afterward.

**Option B — Manual shell environment:**

```bash
export EDITOR="ghostwriter-agy"
export VISUAL="ghostwriter-agy"
```

When returning to `agy`, Ghostwriter resolves `@path` references and converts `/skill:<name>` to Antigravity's native `/<name>` syntax.

Antigravity CLI uses a single `editor` setting for prompts as well as `/open`, `/keybindings`, artifacts, and project setup scripts, so `ghostwriter-agy` opens only Antigravity prompt buffers (`antigravity-prompt-*`) in Ghostwriter and passes everything else to your regular editor: `$EDITOR` if set (and not Ghostwriter), otherwise `vim` (or `vi`). Prefer Option A so your shell `$EDITOR` stays available for non-prompt files.

### Other CLIs and standalone mode

For any other terminal tool that supports `$EDITOR`, use `ghostwriter-edit`. For desktop apps or IDEs, launch `ghostwriter` standalone and press **`Ctrl+Enter`** or **`F5`** (**Copy**) to copy the formatted prompt to the clipboard.

## Files, selection, and configuration

**Files** starts in the current project directory. Edit the path (`Ctrl+G`), cycle matching folders with `Tab`, and press `Enter` to apply. **↺** resets to the project directory. **Tree** (`Ctrl+O`) opens there: use arrows or `hjkl` to navigate, `Backspace` for parent, `Space` to mark multiple files, `Ctrl+G` to use the highlighted folder for `@` search, and `Ctrl+Enter` to insert.

Drag over text, select a line (`F6`), select a paragraph (`F9`), or choose **All** (`Ctrl+A` or `F7`). With a selection, the toolbar switches to **Copy**, **Rewrite**, and **Delete** (which clears only editor text and references, never files on disk). Without a selection, `F5`, `F4`, and `F8` operate on the entire draft.

Press **`F2`** (or click **Settings**) to switch themes, configure the rewrite API (`GHOSTWRITER_API_KEY` or saved key), customize prompt and global skill folders, or open `settings.js`. Press **`Ctrl+B`** to browse **Skills & Prompts**. See [Configuration](docs/configuration.md) for all options.

## Shortcuts

| Key | Action |
| --- | --- |
| `Ctrl+Enter` | **Return ↵** in `$EDITOR` (`Ctrl+G`) mode, **Copy** standalone, or confirm inside dialogs |
| `F1` | Open Help and keyboard shortcuts |
| `F5` | Copy formatted selection or draft |
| `F6` / `F9` / `F7` | Select line / paragraph / all |
| `Ctrl+O` / `Ctrl+G` | Open file tree / edit Files folder |
| `Ctrl+B` | Open Skills & Prompts |
| `Ctrl+R` | Refresh skills, templates, and file index |
| `F2` or `Ctrl+P` | Open Settings |
| `F3` | Expand `/prompt:` references |
| `F4` | Translate / tidy (open options) |
| `F8` | Quick translate / tidy (use last options) |
| `Ctrl+Q` | Quit (leaves the external file unchanged in `$EDITOR` mode) |
| `Tab` | Accept completion, or indent by 2 spaces in the prompt |
| `Escape` | Go back in Settings, or dismiss the current dialog or completion |

## Development

```bash
uv sync --dev
./scripts/check
./scripts/build
```

API tests use mocked HTTP; no real key is required.

- [Configuration](docs/configuration.md)
- [Rewrite behavior and privacy](docs/rewrite.md)
- [Development](docs/development.md)

## For Agents

Agents can edit `settings.js` directly for user-requested configuration changes. See [AGENTS.md](AGENTS.md) for the file format and location. Start with [the repository map](docs/agent-reference.md) and [architecture](docs/architecture.md). Keep API rewriting separate from delivery and preserve explicit review before submission.

[MIT License](LICENSE).
