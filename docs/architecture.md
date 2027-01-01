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
| `app.py` | UI orchestration, background workers, attachment preview coordination, responsive split sizing |
| `widgets.py` | Main workspace widgets (`PromptTextArea`, `PromptPane`, `WritingArea`, `DragHandle`, `FolderInput`, `SessionBanner`) and layout breakpoints |
| `screens.py` | Centered modal dialogs: Settings menu, Keymap, Integrations, Folder settings, File tree, and Skills & Prompts browser |
| `draft_tabs.py` | Responsive draft tabs and tab rename/delete modal |
| `image_preview.py` | Kitty graphics thumbnail decoding and compositor-aware placement |
| `themes.py` | Signature palettes (`obsidian-ink`, `sumi-jade`, `velvet-plum`, `parchment`), Textual themes, `TextAreaTheme` builder |
| `wellspring.tcss` | Theme-driven layout and 3-tier button hierarchy (primary CTA, tonal tool, ghost/danger) |
| `model.py` | Draft/attachment state, longest-first token counting and mutation, `@path` serialization, atomic persistence (`DraftStore`) |
| `delivery.py` | Native OS clipboard integration (`pbcopy`, `wl-copy`, `xclip`, `xsel`, `clip`) and `$EDITOR` (`Ctrl+G`) caller detection, skill formatting, and atomic write-back |
| `config.py` | Validated `settings.js` configuration (`WellspringConfig`, `ConfigStore`) and desktop file opener |
| `library.py` | Shared Markdown frontmatter parser, local `SKILL.md` discovery, and prompt template loading/expansion |
| `files.py` | Multi-root `fd`/`rg`/Python indexing, platform system search (`mdfind`/`locate`), in-memory fuzzy ranking, and text previews |
| `completions.py` | `@` and `/` completion grammar, filtering, and inline popup controller with debounced system search |
| `integrations.py` | Stdlib-only harness detection and opt-in setup (shared by `./scripts/setup` and Settings UI) |
| `rewrite/api.py` | `RewriteClient` protocol, streaming SSE Chat Completions, pooled HTTP client |
| `rewrite/service.py` | Longest-first attachment protection (`AttachmentProtector`), transformation requirements, and `RewriteSession` |
| `rewrite/screens.py` | Rewrite options, review, and API settings dialogs |
| `wrapping.py` | Single-pass CJK-aware soft wrapping |

Rewrite providers are independent of the calling CLI. Compatible APIs use the same HTTP client with different URLs, models, and keys.

## State and execution

- Draft and config writes use secure temporary files (`mkstemp`), atomic rename, and user-only permissions (`0o600`). Config lives under `user_config_path("wellspring")`; standalone drafts live under `user_state_path("wellspring")`.
- Standalone `draft.json` stores the tab list and active index. Older single-draft files open as the first tab. Undo history and selections live only in memory.
- In `$EDITOR` mode, the first tab starts with the supplied file. All tabs are temporary. Return writes only the active draft to that file and never touches standalone drafts.
- Rewrite history is memory-only and scoped to one workflow. Only complete API turns are retained. Registered attachment markers are protected before transmission.
- File-index builds and system searches run in threads; HTTP I/O uses async workers. System search is debounced and bounded. Modal screens, `httpx`, and `Pillow` are imported lazily on demand.
- Pasting always inserts literal text with no character-count cutoff; attachments are added explicitly through `@` completion or the file picker.
- Changing the **Files** folder changes only the search root. Project skills and relative path serialization stay anchored to the working directory.
- Copy and rewrite operate on the selection and its references, falling back to the whole draft. All → Delete clears editor text, references, and preview state, never source files.

## Terms

- **Editor session:** a single `$EDITOR` (`Ctrl+G`) invocation bound to a temporary file, working directory, and calling CLI.
- **Attachment marker:** local editor text referring to an original file or folder.
- **Prompt template:** a Markdown body inserted through a `/prompt:name` reference.
- **Rewrite workflow:** one transform plus review revisions, ending at acceptance or rejection.

See [rewrite](rewrite.md) and [configuration](configuration.md) for their respective contracts.
