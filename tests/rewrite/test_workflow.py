from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from textual.widgets import Button, TextArea

from ghostwriter.app import GhostwriterApp
from ghostwriter.model import Draft
from ghostwriter.rewrite import ChatSession, RewriteOptions
from ghostwriter.rewrite.screens import ReviewDecision, RewriteConfigScreen, RewriteReviewScreen


@pytest.mark.asyncio
async def test_review_revision_failure_retry_and_accept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GHOSTWRITER_API_KEY", "test-key")
    requests: list[dict] = []
    clients: list[ChatSession] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        if len(requests) == 2:
            return httpx.Response(429)
        return httpx.Response(200, json={"choices": [{
            "message": {"content": "First candidate" if len(requests) == 1 else "Final candidate"},
            "finish_reason": "stop",
        }]})

    def create_client(config, system_prompt) -> ChatSession:
        client = ChatSession(config, system_prompt, transport=httpx.MockTransport(handle))
        clients.append(client)
        return client

    monkeypatch.setattr("ghostwriter.rewrite.service.ChatSession", create_client)
    app = GhostwriterApp()
    app.draft = Draft(text="Original draft")
    candidates: list[str] = []
    decisions = iter([
        ReviewDecision("revise", "Manually edited candidate", "Make it shorter"),
        ReviewDecision("revise", "Manually edited candidate", "Make it shorter"),
        ReviewDecision("accept", "Final candidate"),
    ])

    async def choose(screen):
        if isinstance(screen, RewriteConfigScreen):
            return RewriteOptions()
        assert isinstance(screen, RewriteReviewScreen)
        assert app.query_one("#prompt-editor", TextArea).text == "Original draft"
        candidates.append(screen.text)
        return next(decisions)

    monkeypatch.setattr(app, "push_screen_wait", choose)
    async with app.run_test() as pilot:
        app.action_rewrite()
        app.action_rewrite()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert candidates == ["First candidate", "Manually edited candidate", "Final candidate"]
        assert requests[1] == requests[2]
        assert "Manually edited candidate" in requests[2]["messages"][-1]["content"]
        assert app.query_one("#prompt-editor", TextArea).text == "Final candidate"
        assert app.store.load().text == "Final candidate"
        assert not app.query_one("#rewrite", Button).disabled
    assert len(clients) == 1
    assert clients[0]._client.is_closed
    assert clients[0].messages == []


@pytest.mark.asyncio
async def test_missing_key_leaves_original_draft_and_app_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GHOSTWRITER_API_KEY", raising=False)
    app = GhostwriterApp()
    app.draft = Draft(text="Original draft")

    async def choose(screen):
        assert isinstance(screen, RewriteConfigScreen)
        return RewriteOptions()

    monkeypatch.setattr(app, "push_screen_wait", choose)
    async with app.run_test() as pilot:
        app.action_rewrite()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.query_one("#prompt-editor", TextArea).text == "Original draft"
        assert not app.query_one("#rewrite", Button).disabled
        app.action_save()
        assert app.store.load().text == "Original draft"


@pytest.mark.asyncio
async def test_quick_rewrite_runs_directly_without_config_dialog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GHOSTWRITER_API_KEY", "test-key")
    pushed_screens: list[type] = []

    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Quick result"}, "finish_reason": "stop"}]},
        )

    monkeypatch.setattr(
        "ghostwriter.rewrite.service.ChatSession",
        lambda config, system_prompt: ChatSession(
            config, system_prompt, transport=httpx.MockTransport(handle)
        ),
    )
    app = GhostwriterApp()
    app.draft = Draft(text="Draft text")

    async def choose(screen):
        pushed_screens.append(type(screen))
        assert isinstance(screen, RewriteReviewScreen)
        return ReviewDecision("accept", screen.text)

    monkeypatch.setattr(app, "push_screen_wait", choose)
    async with app.run_test() as pilot:
        app.action_quick_rewrite()
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert pushed_screens == [RewriteReviewScreen]
        assert app.query_one("#prompt-editor", TextArea).text == "Quick result"
