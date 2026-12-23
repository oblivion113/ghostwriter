# Architecture

```text
Textual editor → Draft + attachments
  ├─ RewriteSession → RewriteClient → Chat Completions API
  └─ TargetProvider → Target.serialize / Target.inject → unsent target input
```

Composition, rewriting, and delivery are separate. Pi live injection is implemented; clipboard copy (`F5`) and standard `$EDITOR` mode (`--edit`) cover Antigravity and other CLIs without a separate socket protocol.

## Boundaries

| Module | Responsibility |
| --- | --- |
| `app.py` | UI orchestration, background workers, lazy image preview, responsive layout |
| `settings_screens.py` | Centered settings menus and a scrollable keymap generated from active bindings |
| `model.py`, `storage.py` | Draft/attachment state, `@path` serialization, reference counting, atomic persistence |
| `clipboard.py` | Native OS clipboard integration (`pbcopy`, `wl-copy`, `xclip`, `xsel`, `clip`) |
| `config.py` | Validated settings and migrations |
| `targets.py` | Small `TargetProvider` and `Target` protocols; shared skill metadata |
| `editor_target.py` | `$EDITOR` mode target (`--edit`, e.g. Antigravity CLI `Ctrl+G`) and local `SKILL.md` discovery |
| `integrations.py`, `integration_screens.py` | Extensible harness detection and opt-in setup (shared by `./scripts/setup` and Settings UI) |
| `pi.py` | Pi discovery and Unix socket delivery |
| `rewrite/api.py` | `RewriteClient` protocol, streaming SSE Chat Completions, pooled HTTP client |
| `rewrite/service.py` | Transformation requirements and longest-first attachment protection |
| `rewrite/screens.py`, `rewrite/settings.py` | Review and API configuration |
| `file_screens.py` | Folder input and lazy multi-select directory tree |
| `files.py`, `system_search.py` | Previews, multi-root `fd`/`rg`/Python indexing, in-memory fuzzy ranking |
| `completions.py`, `prompt_templates.py`, `prompt_screens.py` | Completion grammar and reusable prompts |
| `wrapping.py` | Single-pass CJK-aware soft wrapping |
| `extensions/ghostwriter.ts` | Pi registry and validated editor replacement |

A delivery provider discovers targets. Each target owns serialization and injection, exposes its working directory and available skills, and uses an integration-prefixed selection ID. The app accepts a sequence of providers and does not inspect their transport details. A second integration implements these protocols; no adapter framework or plugin loader is required.

Rewrite providers are unrelated to target providers. Compatible APIs use the same HTTP client with different URLs/models/keys. A non-compatible API can implement `RewriteClient.prompt()` and `close()` without changing the review workflow.

## State and execution

- Draft and config writes use atomic rename and user-only permissions. Config is under `user_config_path("ghostwriter")`; drafts under `user_state_path("ghostwriter")`.
- Rewrite history is memory-only and scoped to one workflow. Only complete API turns are retained. Registered attachment markers are protected before transmission.
- File-picker and system-index work run in threads; HTTP and socket I/O use async workers. System search is debounced and bounded.
- Pasting always inserts literal text with no character-count cutoff; attachments are added explicitly through `@` completion or the file picker.
- Files changes only the search root. Project skills and path serialization follow the target's working directory.
- Copy and rewrite operate on the selection and its references, falling back to the whole draft. All → Delete clears editor text, references, and preview state, not source files.
- Injection replaces unsent input and never submits. Pi protocol bounds remain separate from editor and API limits.

## Terms

- **Target:** a live destination for unsent input.
- **Attachment marker:** local editor text referring to an original file or folder.
- **Prompt template:** a Markdown body inserted through a `/prompt:name` reference.
- **Rewrite workflow:** one transform plus review revisions, ending at acceptance or rejection.

See [Pi protocol](pi-bridge.md), [rewrite](rewrite.md), and [configuration](configuration.md) for their respective contracts.
