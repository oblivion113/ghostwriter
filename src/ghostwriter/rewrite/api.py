from __future__ import annotations

import asyncio
import os
from typing import Protocol

import httpx

from ghostwriter.config import RewriteApiConfig


class RewriteApiError(RuntimeError):
    """A request failed without changing the draft or committing a history turn."""


class RewriteClient(Protocol):
    """One text-only conversation; alternative API transports implement these two methods."""

    async def prompt(self, text: str) -> str: ...

    async def close(self) -> None: ...


class ChatSession:
    """An in-memory, text-only Chat Completions conversation for one workflow."""

    def __init__(
        self,
        config: RewriteApiConfig,
        system_prompt: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config
        self.messages = [{"role": "system", "content": system_prompt}]
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(config.timeout_seconds, connect=15.0),
            transport=transport,
            follow_redirects=False,
        )

    async def prompt(self, text: str) -> str:
        key = self.config.api_key or os.environ.get(self.config.api_key_env, "").strip()
        if not key:
            raise RewriteApiError(
                f"Set {self.config.api_key_env or 'an API key'} before starting Ghostwriter, "
                "or choose API in the top bar to enter a key."
            )
        messages = [*self.messages, {"role": "user", "content": text}]
        payload: dict[str, object] = {
            "model": self.config.model,
            "messages": messages,
            "stream": False,
            "max_tokens": self.config.max_output_tokens,
        }
        try:
            # DeepSeek enables thinking by default; prose editing favors lower latency.
            # Do not send this provider-specific option to other compatible endpoints.
            if httpx.URL(self.config.base_url).host == "api.deepseek.com":
                payload["thinking"] = {"type": "disabled"}
            # Bound the whole request as well as individual network operations.
            async with asyncio.timeout(self.config.timeout_seconds):
                response = await self._client.post(
                    f"{self.config.base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json=payload,
                )
        except (httpx.TimeoutException, TimeoutError) as error:
            raise RewriteApiError("Rewrite request timed out; the draft is unchanged.") from error
        except (httpx.RequestError, httpx.InvalidURL) as error:
            raise RewriteApiError(
                "Could not reach the rewrite API; check your connection and baseUrl."
            ) from error

        if not response.is_success:
            hints = {
                400: "Check the model, token limits, and input/context length.",
                401: "Check your API key.",
                402: "Check your API account balance.",
                403: "Check API key permissions.",
                404: "Check baseUrl and model.",
                413: "The provider rejected the request size; shorten the draft or history.",
                422: "Check model parameters and input/context length.",
                429: "Rate limit reached; try again later.",
            }
            # Do not display raw response bodies: providers may echo keys or draft text.
            hint = hints.get(response.status_code, "The API is unavailable; try again later.")
            raise RewriteApiError(f"Rewrite API HTTP {response.status_code}. {hint}")
        try:
            choice = response.json()["choices"][0]
            reason = choice["finish_reason"]
            content = choice["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise RewriteApiError(
                "The rewrite API returned an invalid Chat Completions response."
            ) from error
        if reason == "length":
            raise RewriteApiError(
                "The model output was truncated. Increase rewrite.api.maxOutputTokens "
                "within the model's limit or shorten the draft; the draft is unchanged."
            )
        if reason != "stop" or not isinstance(content, str) or not content.strip():
            raise RewriteApiError(
                "The model did not return a complete text result; the draft is unchanged."
            )
        self.messages = [*messages, {"role": "assistant", "content": content}]
        return content

    async def close(self) -> None:
        self.messages.clear()
        await self._client.aclose()
