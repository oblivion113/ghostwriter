# Configuration

Press **F2** to open Settings. Choose **Configure rewrite API** for the key, base URL, and model, or **Open config** for other options. Choose **Refresh** after editing the file. Rewrite also reloads settings before opening its dialog.

On macOS, the file is `~/Library/Application Support/wellspring/settings.js`. Other platforms use `platformdirs.user_config_path("wellspring") / "settings.js"`. On first launch Wellspring imports an existing `config.json` from that directory without modifying it. Only `settings.js` is read afterward.

The file is an ES module with a single JSON object after `export default`. Wellspring parses the data without executing JavaScript. Use double quotes, no comments, expressions, or trailing commas. Forms read the latest file and merge changed keys before writing it atomically. Formatting may change. Omitted fields use defaults:

```js
export default {
  "version": 1,
  "skillDirectories": ["~/.pi/agent/skills", "~/.gemini/config/skills"],
  "rewrite": {
    "api": {
      "baseUrl": "https://api.deepseek.com",
      "model": "deepseek-flash",
      "apiKey": "",
      "apiKeyEnv": "WELLSPRING_API_KEY",
      "timeoutSeconds": 180,
      "maxOutputTokens": 8192
    },
    "defaultTargetLanguage": "English",
    "instructions": "Preserve my tone and technical terminology."
  }
};
```

`baseUrl` excludes `/chat/completions`; some compatible providers require `/v1`. HTTPS is required except for localhost. A saved key takes precedence over `apiKeyEnv`. Clearing the key in the API form restores environment-based authentication; the environment value is never copied into the config. Saved keys are plaintext, not encrypted.

`model` and token limits must match the provider. Requests to the official DeepSeek endpoint disable thinking mode for lower latency; other endpoints receive no DeepSeek-specific fields.

## Rewrite prompts

- `rewrite.systemPrompt`: literal system instructions. Defaults cover faithful translation, precise proper names, and restructuring spontaneous dictation without executing its instructions.
- `rewrite.instructions`: extra standing requirements.
- `rewrite.prompt`: first user-message template. `{text}` is required; `{instructions}`, `{source_language}`, and `{target_language}` are also available. Use `{{` and `}}` for literal braces.
- `rewrite.targetLanguages`: output-language choices. Both modes default to English; `defaultTargetLanguage` must be in this list.

Preserve every `__WS_*_ATTACHMENT_####__` token exactly once in custom prompts. These stand in for local attachment markers.

## Editor settings

| Section | Options |
| --- | --- |
| `ui` | `theme`: `obsidian-ink` (default, uses your terminal background), `sumi-jade`, `velvet-plum`, or `parchment` (light). Older theme names migrate automatically on load. |
| `promptTemplates` | `directory`: folder of Markdown templates; defaults to `prompts` beside the config |
| `skillDirectories` | Ordered array of global skill folders. An empty array disables global disk discovery. |
| `fileSearch` | `includeHidden`, `skipDirectories`, `ignoreFiles`, `searchRoots`, `priorityDirectories`, `excludePatterns`, `excludePaths`, `respectGitignore`, `maxDepth`, `maxIndexedFiles`, `indexer`, `systemSearch`, `systemSearchRoots`, `fzfOptions`, `useGlobalFzfOptions` |
| `fileSearch.pathDisplay` | `auto`: project-relative paths inside the current project, absolute outside; `full`: always absolute |

Templates need a single-line `name` in YAML-style frontmatter. `description` is optional. Bodies are inserted literally; Pi's `$1` and similar argument expressions are not evaluated.

```markdown
---
name: review
description: Review the proposed changes
---
Review these changes for correctness and missing tests.
```

### Prompts and skills

**Settings → Customize folders** accepts a prompt directory and one global skill directory per line. Paths may start with `~`. Point each skills entry at a folder containing `<name>/SKILL.md`, or at a single skill folder. The defaults are Pi's `$PI_CODING_AGENT_DIR/skills` (falling back to `$PI_AGENT_DIR/skills`, then `~/.pi/agent/skills`), Antigravity CLI's `~/.gemini/config/skills`, and Claude Code's `$CLAUDE_CONFIG_DIR/skills` (normally `~/.claude/skills`). Missing folders are skipped. To use a dotfiles collection directly, add its `skills` directory. Symlinks to the same file are read once.

The library checks `.pi/skills`, `.agents/skills`, and `.agent/skills` from the **project root** up to the repository root, then the global list. The nearest project definition wins by name. Wellspring does not change any harness's own skill configuration.

`disable-model-invocation: true` marks a user-only skill. `user-invocable: false` or `disable-slash-command: true` keeps a skill visible for inspection but removes it from `/skill:` completion and prevents insertion. Use `Ctrl+R` to rescan after changing Markdown files.

### File search scope and ranking

The **Files** folder controls the tree and `@` ranking. It does not change project skill discovery or how paths resolve in copied or returned prompts. For example, picking a screenshot outside the project inserts an absolute path.

- `indexer`: `"auto"` (tries `fd`, then `rg --files`, then an `os.scandir` Python walk), `"fd"`, `"rg"`, or `"python"`.
- `searchRoots`: ordered list of extra directories indexed alongside the Files folder. Matches in that folder rank ahead of `searchRoots[0]`, which ranks ahead of `searchRoots[1]`, and so on.
- `priorityDirectories`: folder names or relative prefixes (such as `"src"` or `"docs"`) boosted to the top within each search root.
- `skipDirectories`, `excludePatterns`, `excludePaths`, `ignoreFiles`, `respectGitignore`, and `maxDepth`: narrow indexing to avoid virtual environments, build artifacts, and large unrelated trees.
- `systemSearch` and `systemSearchRoots`: after three filename characters, Wellspring can also query macOS Spotlight (`mdfind`) or `locate`. On macOS, `mdfind` defaults to your home directory rather than `/`; pass `systemSearchRoots` to narrow it further, or set `"systemSearch": false` to rely strictly on your indexed roots.
- Fuzzy matching runs in memory by default for low keystroke latency. When `fzfOptions` is non-empty and `fzf` is installed, Wellspring delegates ranking to `fzf` using a cached null-delimited buffer.

## Recovery

Invalid manual reloads leave the file untouched. Invalid configuration at startup is moved to `settings.broken-<pid>.js` before defaults are created.

Legacy Pi rewrite settings are backed up once as `settings.pre-api.js` and replaced with direct API defaults. Existing prompts and languages are preserved. The old shared `DEEPSEEK_API_KEY` and `GHOSTWRITER_API_KEY` settings migrate to `WELLSPRING_API_KEY`; no credential is copied from the old environment variable.
