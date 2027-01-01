# Architecture

```text
Textual editor → Draft + attachments
  ├─ RewriteSession → RewriteClient → Chat Completions API
  └─ EditorSession / Clipboard → formatted prompt output
```

Composition, rewriting, and delivery are separate. Every coding CLI (Claude Code, Pi, Antigravity CLI, and other terminal tools) connects through standard `$EDITOR` (`Ctrl+G`) handoff (`--edit`), while standalone mode delivers through the system clipboard (`F5` / `Ctrl+Enter`). There is no background daemon, Unix socket bridge, or target-session registry.

## Boundaries

| Module | Responsibility |
| --- | --- |
| `app.py` | UI orchestration, background workers, attachment preview, responsive layout |
| `draft_tabs.py`, `layout.py` | Responsive draft tabs, tab options, and caller banner |
| `themes.py` | Signature palettes (`obsidian-ink`, `sumi-jade`, `velvet-plum`, `parchment`), Textual themes, `TextAreaTheme` builder |
| `wellspring.tcss` | Theme-driven layout and 3-tier button hierarchy (primary CTA, tonal tool, ghost/danger) |
| `settings_screens.py` | Centered settings menus and a scrollable keymap generated from active bindings |
| `model.py`, `storage.py` | Draft/attachment state, `@path` serialization, reference counting, atomic persistence |
| `clipboard.py` | Native OS clipboard integration (`pbcopy`, `wl-copy`, `xclip`, `xsel`, `clip`) |
| `config.py` | Validated settings, legacy theme migration, and atomic config writes |
| `skills.py` | `Skill` dataclass and local `SKILL.md` frontmatter discovery |
| `editor_session.py` | `$EDITOR` (`Ctrl+G`) caller detection, caller-specific skill formatting, atomic write-back |
| `integrations.py`, `integration_screens.py` | Extensible harness detection and opt-in setup (shared by `./scripts/setup` and Settings UI) |
| `rewrite/api.py` | `RewriteClient` protocol, streaming SSE Chat Completions, pooled HTTP client |
| `rewrite/service.py` | Transformation requirements and longest-first attachment protection |
| `rewrite/screens.py`, `rewrite/settings.py` | Review and API configuration |
| `file_screens.py` | Folder input and lazy multi-select directory tree |
| `files.py`, `system_search.py` | Previews, multi-root `fd`/`rg`/Python indexing, in-memory fuzzy ranking |
| `completions.py`, `prompt_templates.py`, `prompt_screens.py` | Completion grammar and reusable prompts |
| `wrapping.py` | Single-pass CJK-aware soft wrapping |

Rewrite providers are independent of the calling CLI. Compatible APIs use the same HTTP client with different URLs, models, and keys.

## State and execution

- Draft and config writes use atomic rename and user-only permissions. Config lives under `user_config_path("wellspring")`; standalone drafts live under `user_state_path("wellspring")`.
- Standalone `draft.json` stores the tab list and active index. Older single drafts open as the first tab. Undo history and selections live only in memory.
- In `$EDITOR` mode, the first tab starts with the supplied file. All tabs are temporary. Return writes only the active draft to that file and never touches standalone drafts.
- Rewrite history is memory-only and scoped to one workflow. Only complete API turns are retained. Registered attachment markers are protected before transmission.
- File-picker and system-index work run in threads; HTTP I/O uses async workers. System search is debounced and bounded.
- Pasting always inserts literal text with no character-count cutoff; attachments are added explicitly through `@` completion or the file picker.
- Changing the **Files** folder changes only the search root. Project skills and relative path serialization stay anchored to the working directory.
- Copy and rewrite operate on the selection and its references, falling back to the whole draft. All → Delete clears editor text, references, and preview state, never source files.

## Terms

- **Editor session:** a single `$EDITOR` (`Ctrl+G`) invocation bound to a temporary file, working directory, and calling CLI.
- **Attachment marker:** local editor text referring to an original file or folder.
- **Prompt template:** a Markdown body inserted through a `/prompt:name` reference.
- **Rewrite workflow:** one transform plus review revisions, ending at acceptance or rejection.

See [rewrite](rewrite.md) and [configuration](configuration.md) for their respective contracts.
