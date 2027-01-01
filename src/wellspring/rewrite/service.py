from __future__ import annotations

import re
import secrets
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from wellspring.config import (
    DEFAULT_REWRITE_PROMPT,
    DEFAULT_REWRITE_SYSTEM_PROMPT,
    RewriteApiConfig,
    validate_prompt_template,
)
from wellspring.model import Attachment, Draft

from .api import ChatSession, RewriteClient

if TYPE_CHECKING:
    import httpx


class PlaceholderIntegrityError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PlaceholderBinding:
    placeholder: str
    editor_token: str


class AttachmentProtector:
    def __init__(
        self,
        text: str,
        attachments: list[Attachment],
        *,
        nonce: str | None = None,
    ) -> None:
        self.nonce = nonce or secrets.token_hex(8).upper()
        # Match longer tokens before shorter prefixes (e.g. @src/app.py before @src/).
        ordered_tokens = sorted(
            dict.fromkeys(
                attachment.editor_token for attachment in attachments if attachment.editor_token
            ),
            key=len,
            reverse=True,
        )
        self._token_pattern = (
            re.compile("|".join(re.escape(token) for token in ordered_tokens))
            if ordered_tokens
            else None
        )
        bindings: list[PlaceholderBinding] = []
        if self._token_pattern is not None:
            for index, match in enumerate(self._token_pattern.finditer(text)):
                placeholder = f"__WS_{self.nonce}_ATTACHMENT_{index:04d}__"
                bindings.append(PlaceholderBinding(placeholder, match.group(0)))
        self.bindings = bindings
        self._expected_counts = Counter(binding.editor_token for binding in bindings)
        self._placeholder_pattern = re.compile(
            rf"__WS_{re.escape(self.nonce)}_ATTACHMENT_\d{{4}}__"
        )

    def protect(self, text: str) -> str:
        if self._token_pattern is None or not self.bindings:
            return text
        found = Counter(match.group(0) for match in self._token_pattern.finditer(text))
        for editor_token, expected_count in self._expected_counts.items():
            if found.get(editor_token, 0) != expected_count:
                raise PlaceholderIntegrityError(
                    f"Attachment marker count changed for {editor_token}. "
                    "Restore the missing marker or remove the attachment."
                )

        grouped: dict[str, list[str]] = {}
        for binding in self.bindings:
            grouped.setdefault(binding.editor_token, []).append(binding.placeholder)
        cursors = {token: iter(placeholders) for token, placeholders in grouped.items()}
        return self._token_pattern.sub(lambda match: next(cursors[match.group(0)]), text)

    def restore(self, protected: str) -> str:
        expected = {binding.placeholder for binding in self.bindings}
        found = self._placeholder_pattern.findall(protected)
        counts = Counter(found)
        if len(found) != len(expected) or set(found) != expected:
            missing = sorted(expected - counts.keys())
            duplicated = sorted(item for item, count in counts.items() if count > 1)
            details: list[str] = []
            if missing:
                details.append(f"missing {', '.join(missing)}")
            if duplicated:
                details.append(f"duplicated {', '.join(duplicated)}")
            if not details:
                details.append("unexpected placeholder token")
            raise PlaceholderIntegrityError(
                "The model changed protected attachment placeholders: " + "; ".join(details)
            )

        if not self.bindings:
            return protected
        lookup = {binding.placeholder: binding.editor_token for binding in self.bindings}
        return self._placeholder_pattern.sub(lambda match: lookup[match.group(0)], protected)


@dataclass(frozen=True, slots=True)
class RewriteOptions:
    translate: bool = True
    tidy: bool = True
    source_language: str = "auto-detect"
    target_language: str = "English"
    api: RewriteApiConfig = field(default_factory=RewriteApiConfig)
    system_prompt: str = DEFAULT_REWRITE_SYSTEM_PROMPT
    instructions: str = ""
    prompt: str = DEFAULT_REWRITE_PROMPT

    def validate(self) -> None:
        if not self.translate and not self.tidy:
            raise ValueError("Enable translation, tidying, or both")
        if not self.target_language.strip():
            raise ValueError("An output language is required")
        validate_prompt_template(self.prompt)


class RewriteSession:
    def __init__(
        self,
        draft: Draft,
        options: RewriteOptions,
        *,
        client: RewriteClient | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        options.validate()
        self.options = options
        self.protector = AttachmentProtector(draft.text, draft.attachments)
        if client is not None:
            self.client = client
        elif http_client is not None:
            self.client = ChatSession(
                options.api,
                options.system_prompt,
                http_client=http_client,
            )
        else:
            self.client = ChatSession(options.api, options.system_prompt)

    def _initial_prompt(self, text: str) -> str:
        options = self.options
        tasks: list[str] = []
        if options.translate:
            source = options.source_language.strip() or "auto-detect"
            tasks.append(
                f"Translate faithfully from {source} into {options.target_language.strip()}."
            )
        else:
            tasks.append(f"Write the tidied draft in {options.target_language.strip()}.")
        if options.tidy:
            tasks.append(
                "Restructure spontaneous dictation: remove verbal fillers, false starts, and "
                "redundancy; group related points in a logical order. Correct clear transcription "
                "and grammar errors while preserving every distinct requirement and qualification. "
                "Use clear paragraphs or lists, but never add a heading to a short or "
                "single-section draft. Do not invent missing context."
            )
        else:
            tasks.append(
                "Do not reorganize or stylistically rewrite beyond what fluent translation requires. "
                "Preserve the existing structure and never add new headings."
            )

        instructions = "\n".join(f"- {task}" for task in tasks)
        if custom_instructions := options.instructions.strip():
            instructions += f"\n- Apply these additional user instructions:\n{custom_instructions}"
        return options.prompt.format(
            instructions=instructions,
            source_language=options.source_language.strip() or "auto-detect",
            target_language=options.target_language.strip(),
            text=self.protector.protect(text),
        )

    @staticmethod
    def _revision_prompt(protected_text: str, feedback: str) -> str:
        return f"""Revise the current candidate using this feedback:
{feedback.strip()}

Return the entire revised draft and nothing else. Preserve every attachment placeholder exactly.

CURRENT CANDIDATE START
{protected_text}
CURRENT CANDIDATE END"""

    async def _send_prompt(
        self,
        prompt_text: str,
        *,
        on_delta: Callable[[str], None] | None = None,
    ) -> str:
        stream_fn = getattr(self.client, "prompt_stream", None)
        if on_delta is not None and callable(stream_fn):
            return await stream_fn(prompt_text, on_delta=on_delta)
        return await self.client.prompt(prompt_text)

    async def _restore_with_repair(
        self,
        result: str,
        *,
        on_delta: Callable[[str], None] | None = None,
    ) -> str:
        try:
            return self.protector.restore(result)
        except PlaceholderIntegrityError as first_error:
            repair = await self._send_prompt(
                "Your previous answer corrupted one or more immutable attachment placeholders. "
                "Reissue the complete transformed draft, using the original source and previous answer "
                "in this conversation. Every __WS_*_ATTACHMENT_####__ token from the original source "
                "must appear byte-for-byte exactly once. Return only the corrected draft.",
                on_delta=on_delta,
            )
            try:
                return self.protector.restore(repair)
            except PlaceholderIntegrityError as second_error:
                raise PlaceholderIntegrityError(
                    f"Attachment integrity failed after one automatic repair: {second_error}"
                ) from first_error

    async def transform(
        self,
        text: str,
        *,
        on_delta: Callable[[str], None] | None = None,
    ) -> str:
        result = await self._send_prompt(self._initial_prompt(text), on_delta=on_delta)
        return await self._restore_with_repair(result, on_delta=on_delta)

    async def revise(
        self,
        current_text: str,
        feedback: str,
        *,
        on_delta: Callable[[str], None] | None = None,
    ) -> str:
        if not feedback.strip():
            raise ValueError("Revision feedback cannot be empty")
        protected = self.protector.protect(current_text)
        result = await self._send_prompt(
            self._revision_prompt(protected, feedback),
            on_delta=on_delta,
        )
        return await self._restore_with_repair(result, on_delta=on_delta)

    async def close(self) -> None:
        await self.client.close()
