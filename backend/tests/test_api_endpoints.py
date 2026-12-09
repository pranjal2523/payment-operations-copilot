from __future__ import annotations

import json
from typing import Any

from httpx import AsyncClient

from app.integrations.llm.base import LLMRetryableError
from tests.conftest import StubLLMProvider


def _parse_sse(raw_body: str) -> list[tuple[str, dict[str, Any]]]:
    frames: list[tuple[str, dict[str, Any]]] = []
    for block in raw_body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_line = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_line = line[len("data:") :].strip()
        if event_name and data_line:
            frames.append((event_name, json.loads(data_line)))
    return frames


async def test_health_and_models_endpoints(test_client) -> None:
    client, _, _ = test_client

    health_res = await client.get("/api/v1/health")
    assert health_res.status_code == 200
    health = health_res.json()
    assert health["status"] == "ok"
    assert health["database"]["status"] == "ok"
    assert health["redis"]["status"] == "ok"
    assert health["llm"]["providers"]["openai"]["configured"] is True
    assert health["llm"]["providers"]["google"]["configured"] is False

    models_res = await client.get("/api/v1/models")
    assert models_res.status_code == 200
    models = models_res.json()["models"]
    assert len(models) == 5
    by_provider = {m["provider"]: m for m in models}
    assert by_provider["openai"]["available"] is True
    assert by_provider["anthropic"]["available"] is True
    assert by_provider["google"]["available"] is False
    assert by_provider["deepseek"]["available"] is False
    assert {m["id"] for m in models if m["provider"] == "deepseek"} == {
        "deepseek:deepseek-chat",
        "deepseek:deepseek-reasoner",
    }


async def test_chat_and_conversation_continuity_across_providers(test_client) -> None:
    client: AsyncClient
    client, stubs, _ = test_client

    # Turn 1 with OpenAI (default)
    res1 = await client.post("/api/v1/chat", json={"message": "Explain what UPI is"})
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["provider"] == "openai"
    assert body1["content"] == "OpenAI reply"
    conv_id = body1["conversation_id"]

    # Turn 2 switching to Claude in same conversation
    res2 = await client.post(
        "/api/v1/chat",
        json={
            "conversation_id": conv_id,
            "message": "Now compare it with IMPS",
            "model": "anthropic:claude-3-5-sonnet-latest",
        },
    )
    assert res2.status_code == 200
    body2 = res2.json()
    assert body2["conversation_id"] == conv_id
    assert body2["provider"] == "anthropic"
    assert body2["content"] == "Claude reply"

    # Verify Anthropic received prior conversation turns
    anthropic_req = stubs["anthropic"].recorded_requests[-1]
    assert [m.content for m in anthropic_req.messages] == [
        "Explain what UPI is",
        "OpenAI reply",
        "Now compare it with IMPS",
    ]

    # Verify persistence endpoints
    list_res = await client.get("/api/v1/conversations")
    assert list_res.status_code == 200
    assert len(list_res.json()["conversations"]) == 1

    detail_res = await client.get(f"/api/v1/conversations/{conv_id}")
    assert detail_res.status_code == 200
    messages = detail_res.json()["messages"]
    assert len(messages) == 4
    assert messages[1]["provider"] == "openai"
    assert messages[3]["provider"] == "anthropic"


async def test_streaming_chat_success_and_incomplete_stream_not_persisted(test_client) -> None:
    client, stubs, app = test_client

    # Successful stream
    res = await client.post(
        "/api/v1/chat/stream",
        json={"message": "Why do UPI payments fail?"},
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")

    frames = _parse_sse(res.text)
    event_names = [name for name, _ in frames]
    assert "activity" in event_names
    assert "stream_started" in event_names
    assert "delta" in event_names
    assert event_names[-1] == "completed"

    completed_payload = frames[-1][1]
    conv_id = completed_payload["conversation_id"]
    detail = (await client.get(f"/api/v1/conversations/{conv_id}")).json()
    assert len(detail["messages"]) == 2
    assert detail["messages"][1]["content"] == "Hello from openai"

    # Mid-stream failure: should NOT persist failed assistant message
    stubs["openai"] = StubLLMProvider(
        "openai",
        configured=True,
        stream_chunks=["Partial ", "text"],
        mid_stream_error=LLMRetryableError("drop", provider="openai", code="connection_error"),
    )
    app.state.provider_registry.register(stubs["openai"])

    fail_res = await client.post(
        "/api/v1/chat/stream",
        json={"conversation_id": conv_id, "message": "Follow up"},
    )
    assert fail_res.status_code == 200
    fail_frames = _parse_sse(fail_res.text)
    assert fail_frames[-1][0] == "error"

    after_fail_detail = (await client.get(f"/api/v1/conversations/{conv_id}")).json()
    # User message persisted, failed assistant message NOT persisted (2 prior + 1 new user = 3)
    assert len(after_fail_detail["messages"]) == 3
    assert after_fail_detail["messages"][-1]["role"] == "user"
