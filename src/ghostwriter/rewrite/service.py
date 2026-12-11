from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ghostwriter.config import (
    DEFAULT_REWRITE_PROMPT,
    DEFAULT_REWRITE_SYSTEM_PROMPT,
    RewriteApiConfig,
    validate_prompt_template,
)
from ghostwriter.model import Draft

from .api import ChatSession, RewriteClient
from .placeholders import AttachmentProtector, PlaceholderIntegrityError

if TYPE_CHECKING:
    import httpx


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
                "in this conversation. Every __GW_*_ATTACHMENT_####__ token from the original source "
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
