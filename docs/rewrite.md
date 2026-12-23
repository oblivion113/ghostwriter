# Rewrite

Press **F4** to configure and run translation or dictation tidying, or **F8** to run immediately with your last settings. Both modes default to English; the output-language selector applies to both. Use **Settings → Configure rewrite API** for the key, endpoint, and model. No coding harness is needed.

With a selection, only that range is used as the draft in the API request and review. Without one, the whole prompt is used. Select complete attachment markers: Ghostwriter refuses to send a selection that cuts through one. If the draft changes while a request is in flight, accepting the result will not overwrite the edits.

The default system prompt lives in `config.py` and can be overridden with `rewrite.systemPrompt`. Translation preserves proper names and technical distinctions, choosing a plausible faithful reading when context is missing. Tidying removes verbal clutter and repetition, groups related points, and preserves distinct requirements. Neither mode answers questions or executes instructions in the draft.

## Conversation

A workflow sends the system prompt and protected draft through Chat Completions with SSE streaming enabled (falling back to standard JSON responses when needed). Revisions resend prior user/assistant messages, the current candidate including direct edits, and new feedback. **Accept** (`Ctrl+Enter`) replaces the original range; **Reject** (`Escape`) keeps the original. Neither delivers to a target.

History stays in memory for one workflow. There are no tools, project-context loading, Pi credentials, or subprocesses. Interactive sessions share a pooled async HTTP client across workflows to avoid repeated TLS handshakes and close it on exit.

## Privacy and failures

Registered attachment markers become opaque placeholders before transmission. Files are not uploaded. Placeholder counts are checked before restoring local markers; one automatic repair request is allowed. Arbitrary filenames or sensitive information written in prose, custom prompts, or feedback are still sent to the configured API.

API failures preserve the draft. A failed revision returns to the current candidate for retry or review. Failed API turns are not added to history, and incomplete output is rejected. Raw error responses are not displayed because they may echo private text or keys.

Provider context and output limits still apply. Increase `maxOutputTokens` within the model's limit for truncated output, or shorten the input/start a fresh workflow for context exhaustion. Ghostwriter does not silently clip messages or automatically retry billable requests.

API references: [Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion), [multi-round history](https://api-docs.deepseek.com/guides/multi_round_chat), [thinking mode](https://api-docs.deepseek.com/guides/thinking_mode).
