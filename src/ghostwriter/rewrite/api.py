from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol
from urllib.parse import urlsplit

from ghostwriter.config import RewriteApiConfig

if TYPE_CHECKING:
    import httpx

_HTTP_ERROR_HINTS = {
    400: "Check the model, token limits, and input/context length.",
    401: "Check your API key.",
    402: "Check your API account balance.",
    403: "Check API key permissions.",
    404: "Check baseUrl and model.",
    413: "The provider rejected the request size; shorten the draft or history.",
    422: "Check model parameters and input/context length.",
    429: "Rate limit reached; try again later.",
}


class RewriteApiError(RuntimeError):
    """A request failed without changing the draft or committing a history turn."""


class RewriteClient(Protocol):
    """One text-only conversation; alternative API transports implement these two methods."""

    async def prompt(self, text: str) -> str: ...

    async def close(self) -> None: ...


def create_shared_http_client(timeout_seconds: float = 180.0) -> httpx.AsyncClient:
    """Create a pooled async HTTP client reused across rewrite workflows to avoid TLS reconnects."""
    import httpx

    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout_seconds, connect=15.0),
        follow_redirects=False,
        limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
    )


class ChatSession:
    """An in-memory, text-only Chat Completions conversation for one workflow."""

    def __init__(
        self,
        config: RewriteApiConfig,
        system_prompt: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.config = config
        self.messages = [{"role": "system", "content": system_prompt}]
        if http_client is not None and transport is None:
            self._client = http_client
            self._owns_client = False
        else:
            import httpx

            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(config.timeout_seconds, connect=15.0),
                transport=transport,
                follow_redirects=False,
            )
            self._owns_client = True

    def _resolve_api_key(self) -> str:
        key = self.config.api_key or os.environ.get(self.config.api_key_env, "").strip()
        if not key:
            raise RewriteApiError(
                f"Set {self.config.api_key_env or 'an API key'} before starting Ghostwriter, "
                "or open Settings (F2) → Configure rewrite API to enter a key."
            )
        return key

    def _build_payload(
        self,
        messages: list[dict[str, str]],
        *,
        stream: bool,
    ) -> dict[str, object]:
        payload: dict[str, object] = {
            "model": self.config.model,
            "messages": messages,
            "stream": stream,
            "max_tokens": self.config.max_output_tokens,
        }
        # DeepSeek enables thinking by default; prose editing favors lower latency.
        # Do not send this provider-specific option to other compatible endpoints.
        if urlsplit(self.config.base_url).hostname == "api.deepseek.com":
            payload["thinking"] = {"type": "disabled"}
        return payload

    @staticmethod
    def _raise_for_status(status_code: int) -> None:
        # Do not display raw response bodies: providers may echo keys or draft text.
        hint = _HTTP_ERROR_HINTS.get(status_code, "The API is unavailable; try again later.")
        raise RewriteApiError(f"Rewrite API HTTP {status_code}. {hint}")

    @staticmethod
    def _validate_completion(content: object, reason: object) -> str:
        if reason == "length":
            raise RewriteApiError(
                "The model output was truncated. Increase rewrite.api.maxOutputTokens "
                "within the model's limit or shorten the draft; the draft is unchanged."
            )
        if reason != "stop" or not isinstance(content, str) or not content.strip():
            raise RewriteApiError(
                "The model did not return a complete text result; the draft is unchanged."
            )
        return content

    @classmethod
    def _parse_json_completion(cls, data: object) -> str:
        try:
            assert isinstance(data, dict)
            choice = data["choices"][0]
            reason = choice["finish_reason"]
            content = choice["message"]["content"]
        except (AssertionError, ValueError, KeyError, IndexError, TypeError) as error:
            raise RewriteApiError(
                "The rewrite API returned an invalid Chat Completions response."
            ) from error
        return cls._validate_completion(content, reason)

    async def prompt(self, text: str) -> str:
        import httpx

        key = self._resolve_api_key()
        messages = [*self.messages, {"role": "user", "content": text}]
        try:
            payload = self._build_payload(messages, stream=False)
            # Bound the whole request as well as individual network operations.
            async with asyncio.timeout(self.config.timeout_seconds):
                response = await self._client.post(
                    f"{self.config.base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json=payload,
                    timeout=httpx.Timeout(self.config.timeout_seconds, connect=15.0),
                )
        except (httpx.TimeoutException, TimeoutError) as error:
            raise RewriteApiError("Rewrite request timed out; the draft is unchanged.") from error
        except (httpx.RequestError, httpx.InvalidURL) as error:
            raise RewriteApiError(
                "Could not reach the rewrite API; check your connection and baseUrl."
            ) from error

        if not response.is_success:
            self._raise_for_status(response.status_code)
        try:
            data = response.json()
        except ValueError as error:
            raise RewriteApiError(
                "The rewrite API returned an invalid Chat Completions response."
            ) from error
        content = self._parse_json_completion(data)
        self.messages = [*messages, {"role": "assistant", "content": content}]
        return content

    async def prompt_stream(
        self,
        text: str,
        *,
        on_delta: Callable[[str], None] | None = None,
    ) -> str:
        """Stream Chat Completions tokens over SSE, falling back cleanly if JSON is returned."""
        import httpx

        key = self._resolve_api_key()
        messages = [*self.messages, {"role": "user", "content": text}]
        chunks: list[str] = []
        finish_reason: object = None
        try:
            payload = self._build_payload(messages, stream=True)
            async with asyncio.timeout(self.config.timeout_seconds):
                async with self._client.stream(
                    "POST",
                    f"{self.config.base_url.rstrip('/')}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {key}",
                        "Accept": "text/event-stream, application/json",
                    },
                    json=payload,
                    timeout=httpx.Timeout(self.config.timeout_seconds, connect=15.0),
                ) as response:
                    if not response.is_success:
                        self._raise_for_status(response.status_code)

                    content_type = response.headers.get("content-type", "").lower()
                    if "application/json" in content_type:
                        raw = await response.aread()
                        try:
                            data = json.loads(raw)
                        except ValueError as error:
                            raise RewriteApiError(
                                "The rewrite API returned an invalid Chat Completions response."
                            ) from error
                        content = self._parse_json_completion(data)
                        if on_delta is not None:
                            on_delta(content)
                        self.messages = [*messages, {"role": "assistant", "content": content}]
                        return content

                    async for line in response.aiter_lines():
                        stripped = line.strip()
                        if not stripped or stripped.startswith(":"):
                            continue
                        if not stripped.startswith("data:"):
                            continue
                        data_str = stripped[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            event = json.loads(data_str)
                        except ValueError as error:
                            raise RewriteApiError(
                                "The rewrite API returned an invalid Chat Completions stream."
                            ) from error
                        choices = event.get("choices") if isinstance(event, dict) else None
                        if not isinstance(choices, list) or not choices:
                            continue
                        choice = choices[0]
                        if not isinstance(choice, dict):
                            continue
                        if choice.get("finish_reason") is not None:
                            finish_reason = choice["finish_reason"]
                        delta = choice.get("delta")
                        if isinstance(delta, dict):
                            piece = delta.get("content")
                            if isinstance(piece, str) and piece:
                                chunks.append(piece)
                                if on_delta is not None:
                                    on_delta(piece)
        except RewriteApiError:
            raise
        except (httpx.TimeoutException, TimeoutError) as error:
            raise RewriteApiError("Rewrite request timed out; the draft is unchanged.") from error
        except (httpx.RequestError, httpx.InvalidURL) as error:
            raise RewriteApiError(
                "Could not reach the rewrite API; check your connection and baseUrl."
            ) from error

        content = self._validate_completion("".join(chunks), finish_reason)
        self.messages = [*messages, {"role": "assistant", "content": content}]
        return content

    async def close(self) -> None:
        self.messages.clear()
        if self._owns_client:
            await self._client.aclose()
