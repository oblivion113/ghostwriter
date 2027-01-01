# Wellspring

Wellspring is a terminal editor for prompts. You can write a long draft, reference project files, reuse templates, and clean up dictation before you send it.

**In Pi, Claude Code, or Antigravity CLI**, press `Ctrl+G` in the prompt box to open your draft in Wellspring. Press `Ctrl+Enter` to put the edited text back in the prompt box, or `Ctrl+Q` to keep the original. Wellspring never sends the prompt for you.

**In any terminal**, run `wellspring`, write your prompt, then click **Copy** or press `F5`. Paste it wherever you need it. No coding CLI or API key is required.

## Install

You’ll need Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/oblivion113/wellspring.git
cd wellspring
./scripts/setup
```

Choose which CLIs should open Wellspring on `Ctrl+G`, then restart them. For standalone use, skip the integrations. You can change your choices later in **Settings → Configure integrations** (`F2`).

**Wellspring handles only `Ctrl+G` in the prompt box.** Setup doesn’t change your shell’s `EDITOR` or `VISUAL` variables or any unrelated settings.

Pi uses an extension that listens for the shortcut only in the main prompt. Claude Code and Antigravity CLI each use one editor setting for several actions. Their integrations recognize prompt files and pass everything else, including plans and configuration files, to your regular editor (`$EDITOR` when set).

If you used the old Pi integration, run `./scripts/setup --with pi` and start Pi in a **new terminal**. Setup removes the old `pi()` shell function, but an open shell still remembers it. If you set `EDITOR` or `VISUAL` to Wellspring by hand, remove those overrides too.

To check or choose integrations without the setup menu:

```bash
./scripts/setup --list               # Check integration status
./scripts/setup --skip-integrations  # Install for standalone use
./scripts/setup --with pi --with claude --with antigravity
```

If your shell can’t find `wellspring` after installation, run `uv tool update-shell` and open a new terminal.

## Writing a prompt

Type `@` to search for a file, folder, or image. You can reference the same file several times, then replace or remove every reference from the **Files** pane. This changes the prompt, never the files on disk. For large projects, installing [fd](https://github.com/sharkdp/fd) or [ripgrep](https://github.com/BurntSushi/ripgrep) speeds up indexing.

In Rex, Ghostty, or Kitty, select an image in **Attachments** to see a local thumbnail in **Preview**. Wellspring shows the first frame of animated images and skips files over 32 MiB or 25 megapixels. The preview stays off in tmux and screen. Set `WELLSPRING_IMAGE_PROTOCOL=none` to disable it, or `WELLSPRING_IMAGE_PROTOCOL=kitty` to try another compatible terminal.

Type `/` anywhere in the draft to insert a template or skill. If you have a template named `review`, put `/prompt:review` above a list of files and press `F3` to expand it in place. When you return a prompt, Wellspring keeps Pi’s `/skill:name` syntax and converts it to `/name` for Claude Code and Antigravity CLI.

For long drafts, drag to select text or press `F9` to select a paragraph. **Copy**, **Rewrite**, and **Delete** act on the selection. With nothing selected, **Copy** and **Rewrite** use the whole draft.

### Working on several drafts

Click **+** or press `Ctrl+N` to start a draft (up to 9 tabs). Use the **…** button on any tab (or `Ctrl+T` for the active tab) to rename or delete it. By default, the first line is its title. Click a tab or press `Ctrl+PageUp` / `Ctrl+PageDown` to switch.

Standalone Wellspring reopens your tabs and their attachments. When you open Wellspring from a CLI, the tabs are temporary. `Ctrl+Enter` returns only the active draft and closes all tabs. Copy any other versions you want to keep before leaving.

### Optional translation and dictation cleanup

Set up **Settings → Configure rewrite API**, then press `F4` to translate text, tidy dictation, or do both. Review the result before accepting it. Press `Escape` to keep the original.

Rewrite sends the selected text or draft to your configured API. Wellspring replaces registered file references with placeholders and does not upload the files. Anything you type directly into the text is still sent. See [Rewrite and privacy](docs/rewrite.md).

## Shortcuts inside Wellspring

| Key | Action |
| --- | --- |
| `Ctrl+Enter` | Return the full prompt to the CLI, or copy in standalone mode |
| `Ctrl+Q` | Quit without returning changes |
| `F5` | Copy the selection or draft to the clipboard |
| `F6` / `F9` / `F7` | Select a line, a paragraph, or all text |
| `Ctrl+O` | Open the file tree. Mark items with `Space`, then insert them with `Ctrl+Enter` |
| `Ctrl+G` | Change the **Files** search folder |
| `Ctrl+B` | Browse skills and prompt templates |
| `F3` | Expand `/prompt:` references |
| `F4` / `F8` | Open rewrite options or reuse the last settings |
| `Ctrl+R` | Refresh files, skills, and templates |
| `F2` / `F1` | Open Settings or Help |

See [Configuration](docs/configuration.md) for themes, search folders, templates, and API settings. For local builds and tests, see [Development](docs/development.md).

## For Agents

Start with [AGENTS.md](AGENTS.md) for repository rules and [the repository map](docs/agent-reference.md) for code locations and checks.

[MIT License](LICENSE)
