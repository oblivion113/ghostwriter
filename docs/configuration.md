# Configuration

Use **API / F2** for the rewrite key, base URL, and model. Use **Settings → Open config** for other options, then **Refresh**. Rewrite also reloads settings before opening its dialog.

On macOS, the file is `~/Library/Application Support/ghostwriter/config.json`. Other platforms use `platformdirs.user_config_path("ghostwriter")`.

Omitted fields use defaults:

```json
{
  "version": 1,
  "rewrite": {
    "api": {
      "baseUrl": "https://api.deepseek.com",
      "model": "deepseek-flash",
      "apiKey": "",
      "apiKeyEnv": "GHOSTWRITER_API_KEY",
      "timeoutSeconds": 180,
      "maxOutputTokens": 8192
    },
    "defaultTargetLanguage": "English",
    "instructions": "Preserve my tone and technical terminology."
  }
}
```

`baseUrl` excludes `/chat/completions`; some compatible providers require `/v1`. HTTPS is required except for localhost. A saved key takes precedence over `apiKeyEnv`. Clearing the key in the API form restores environment-based authentication; the environment value is never copied into the config. Saved keys are plaintext, not encrypted.

`model` and token limits must match the provider. Requests to the official DeepSeek endpoint disable thinking mode for lower latency; other endpoints receive no DeepSeek-specific fields.

## Rewrite prompts

- `rewrite.systemPrompt`: literal system instructions. Defaults cover faithful translation, precise proper names, and restructuring spontaneous dictation without executing its instructions.
- `rewrite.instructions`: extra standing requirements.
- `rewrite.prompt`: first user-message template. `{text}` is required; `{instructions}`, `{source_language}`, and `{target_language}` are also available. Use `{{` and `}}` for literal braces.
- `rewrite.targetLanguages`: output-language choices. Both modes default to English; `defaultTargetLanguage` must be in this list.

Preserve every `__GW_*_ATTACHMENT_####__` token exactly once in custom prompts. These stand in for local attachment markers.

## Editor settings

| Section | Options |
| --- | --- |
| `ui` | `theme`: textual-dark, nord, gruvbox, catppuccin-mocha, tokyo-night, or rose-pine-moon |
| `promptTemplates` | `directory`: folder of Markdown templates; defaults to `prompts` beside the config |
| `fileSearch` | `includeHidden`, `skipDirectories`, `ignoreFiles`, `fzfOptions`, `useGlobalFzfOptions` |
| `fileSearch.pathDisplay` | `auto`: project-relative paths inside the current project, absolute outside; `full`: always absolute |

Templates need a single-line `name` in YAML-style frontmatter. `description` is optional. Bodies are inserted literally; Pi's `$1` and similar argument expressions are not evaluated.

```markdown
---
name: review
description: Review the proposed changes
---
Review these changes for correctness and missing tests.
```

`fd` and `fzf` improve search but are optional. Project search includes Git-ignored files except configured exclusions. After three filename characters, system search also uses Spotlight or `locate` when available.

## Recovery

Invalid manual reloads leave the file untouched. Invalid configuration at startup is moved to `config.broken-<pid>.json` before defaults are created. JSON comments are unsupported.

Legacy Pi rewrite settings are backed up once as `config.pre-api.json` and replaced with direct API defaults. Existing prompts and languages are preserved. The old shared `DEEPSEEK_API_KEY` setting migrates to `GHOSTWRITER_API_KEY`; no credential is copied from the old environment variable.
