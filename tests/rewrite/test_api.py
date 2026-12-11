from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from ghostwriter.config import RewriteApiConfig
from ghostwriter.rewrite import ChatSession, RewriteApiError


def completion(content: str = "Rewritten", reason: str = "stop") -> httpx.Response:
    return httpx.Response(200, json={
        "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": reason}],
    })


@pytest.mark.asyncio
async def test_api_sends_system_prompt_and_full_history(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GHOSTWRITER_API_KEY", "test-key")
    requests: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.deepseek.com/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-key"
        requests.append(json.loads(request.content))
        return completion(f"Candidate {len(requests)}")

    session = ChatSession(RewriteApiConfig(), "Custom system prompt", transport=httpx.MockTransport(handle))
    try:
        assert await session.prompt("Original draft") == "Candidate 1"
        assert await session.prompt("Edited candidate; make it shorter") == "Candidate 2"
        assert requests[1] == {
            "model": "deepseek-flash", "max_tokens": 8192, "stream": False,
            "thinking": {"type": "disabled"},
            "messages": [
                {"role": "system", "content": "Custom system prompt"},
                {"role": "user", "content": "Original draft"},
                {"role": "assistant", "content": "Candidate 1"},
                {"role": "user", "content": "Edited candidate; make it shorter"},
            ],
        }
    finally:
        await session.close()
    assert session.messages == []
    assert session._client.is_closed


@pytest.mark.asyncio
async def test_missing_key_fails_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GHOSTWRITER_API_KEY", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "unrelated-key-must-not-be-used")

    def handle(request: httpx.Request) -> httpx.Response:
        pytest.fail("Must not contact API without a key")

    session = ChatSession(RewriteApiConfig(), "system", transport=httpx.MockTransport(handle))
    try:
        with pytest.raises(RewriteApiError, match="GHOSTWRITER_API_KEY"):
            await session.prompt("draft")
        assert len(session.messages) == 1
    finally:
        await session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 413, 422, 429, 500, 302])
async def test_http_errors_do_not_leak_response_or_commit_history(status: int) -> None:
    session = ChatSession(
        RewriteApiConfig(api_key="secret"), "system",
        transport=httpx.MockTransport(lambda request: httpx.Response(status, text="secret draft")),
    )
    try:
        with pytest.raises(RewriteApiError, match=str(status)) as error:
            await session.prompt("draft")
        assert "secret" not in str(error.value)
        assert len(session.messages) == 1
    finally:
        await session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("response", [
    completion("partial", "length"), completion("", "stop"),
    completion("refused", "content_filter"), completion("call", "tool_calls"),
    httpx.Response(200, text="not json"), httpx.Response(200, json={"choices": []}),
    httpx.Response(200, json={"choices": [None]}),
])
async def test_invalid_or_incomplete_output_is_not_committed(response: httpx.Response) -> None:
    session = ChatSession(
        RewriteApiConfig(api_key="test"), "system",
        transport=httpx.MockTransport(lambda request: response),
    )
    try:
        with pytest.raises(RewriteApiError):
            await session.prompt("draft")
        assert len(session.messages) == 1
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_failed_turn_can_be_retried_and_key_config_overrides_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GHOSTWRITER_API_KEY", "environment-key")
    requests: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer configured-key"
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            raise httpx.ConnectError("sensitive network detail", request=request)
        return completion()

    session = ChatSession(
        RewriteApiConfig(api_key="configured-key", base_url="https://example.com/v1/"),
        "system", transport=httpx.MockTransport(handle),
    )
    try:
        with pytest.raises(RewriteApiError, match="Could not reach"):
            await session.prompt("draft")
        await session.prompt("draft")
        assert requests[0] == requests[1]
        assert "thinking" not in requests[0]
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_whole_request_timeout_preserves_history() -> None:
    async def handle(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(1)
        return completion()

    session = ChatSession(
        RewriteApiConfig(api_key="test", timeout_seconds=0.01), "system",
        transport=httpx.MockTransport(handle),
    )
    try:
        with pytest.raises(RewriteApiError, match="timed out"):
            await session.prompt("draft")
        assert len(session.messages) == 1
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_cancelled_request_does_not_commit_history() -> None:
    started = asyncio.Event()

    async def handle(request: httpx.Request) -> httpx.Response:
        started.set()
        await asyncio.Event().wait()
        return completion()

    session = ChatSession(
        RewriteApiConfig(api_key="test"), "system", transport=httpx.MockTransport(handle),
    )
    task = asyncio.create_task(session.prompt("draft"))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(session.messages) == 1
    await session.close()


@pytest.mark.asyncio
async def test_prompt_stream_parses_sse_deltas_and_commits_history() -> None:
    sse_body = (
        'data: {"choices":[{"delta":{"content":"Hello "},"finish_reason":null}]}\n\n'
        ': keepalive\n\n'
        'data: {"choices":[{"delta":{"content":"world!"},"finish_reason":null}]}\n\n'
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
        "data: [DONE]\n\n"
    )
    requests: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse_body.encode("utf-8"),
        )

    deltas: list[str] = []
    session = ChatSession(
        RewriteApiConfig(api_key="test"),
        "system",
        transport=httpx.MockTransport(handle),
    )
    try:
        result = await session.prompt_stream("Draft", on_delta=deltas.append)
        assert result == "Hello world!"
        assert deltas == ["Hello ", "world!"]
        assert requests[0]["stream"] is True
        assert session.messages[-1] == {"role": "assistant", "content": "Hello world!"}
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_prompt_stream_rejects_truncated_and_falls_back_to_json() -> None:
    truncated_sse = (
        'data: {"choices":[{"delta":{"content":"Cut off"},"finish_reason":"length"}]}\n\n'
        "data: [DONE]\n\n"
    )
    calls = 0

    def handle(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=truncated_sse.encode("utf-8"),
            )
        return completion("JSON fallback")

    session = ChatSession(
        RewriteApiConfig(api_key="test"),
        "system",
        transport=httpx.MockTransport(handle),
    )
    try:
        with pytest.raises(RewriteApiError, match="truncated"):
            await session.prompt_stream("Draft")
        assert len(session.messages) == 1

        deltas: list[str] = []
        assert await session.prompt_stream("Draft", on_delta=deltas.append) == "JSON fallback"
        assert deltas == ["JSON fallback"]
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_shared_http_client_is_reused_and_not_closed_by_session() -> None:
    shared = httpx.AsyncClient(transport=httpx.MockTransport(lambda _request: completion("Fast")))
    try:
        session = ChatSession(RewriteApiConfig(api_key="test"), "system", http_client=shared)
        assert await session.prompt("Draft") == "Fast"
        await session.close()
        assert not shared.is_closed
        assert session.messages == []
    finally:
        await shared.aclose()
