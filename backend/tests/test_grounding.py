"""REQ-029: verify grounding across REST, SSE and conversation reload."""

import os

import pytest

from app.core.config import get_settings
from app.core.exceptions import ServiceUnavailableError
from app.db.session import create_engine_and_sessionmaker
from app.integrations.llm.gemini_client import GeminiClient
from app.services.grounding import KnowledgeBase
from app.services.query_planner import QueryPlanner
from app.services.retrieval import HybridHit
from tests.conftest import StubGeminiClient
from tests.test_api_endpoints import _parse_sse


def example():
    return HybridHit(
        42,
        "Policies.pdf",
        2,
        3,
        None,
        "UPI credit takes 1 to 3 working days.",
        0.032,
        1,
        1,
        False,
    )


async def test_stream_citations_and_reload(test_client):
    client, _, app = test_client
    app.state.knowledge_base.search.return_value = [example()]
    stub = StubGeminiClient(
        search=True, stream_chunks=["Three days [", "S", "1] [S1]", " [S99]"]
    )
    app.state.gemini_client = stub
    question = "How long for a UPI refund?"
    response = await client.post("/api/v1/chat/stream", json={"message": question})
    frames = _parse_sse(response.text)
    app.state.knowledge_base.search.assert_awaited_once_with(question, [])
    request = stub.recorded_requests[0]
    payload = stub.results[0].response_turn().parts[0].function_response.response
    assert request.messages[-1].content == question
    assert payload["references"][0]["excerpt"] == example().content
    assert example().content not in request.system_instructions
    assert any(d.get("step") == "retrieving_sources" for _, d in frames)
    content = "".join(data["text"] for name, data in frames if name == "delta")
    assert content.strip() == "Three days [S1] [S1]"
    name, done = frames[-1]
    assert name == "completed" and done["citations"] == payload["references"]
    cid = done["conversation_id"]
    messages = (await client.get(f"/api/v1/conversations/{cid}")).json()["messages"]
    assert messages[0]["content"] == question
    assert messages[1]["citations"] == done["citations"]
    assert messages[1]["content"] == content
    app.state.knowledge_base.search.return_value = []
    res = await client.post(
        "/api/v1/chat", json={"conversation_id": cid, "message": "And cards?"}
    )
    assert res.json()["citations"] == []
    assert "[S1]" not in stub.recorded_requests[-1].messages[1].content


async def test_normal_chat_only_cited_sources(test_client):
    client, _, app = test_client
    app.state.knowledge_base.search.return_value = [example(), example()]
    app.state.gemini_client = StubGeminiClient(
        search=True, response_text="Three days [S2]."
    )
    body = (await client.post("/api/v1/chat", json={"message": "UPI?"})).json()
    assert [ref["id"] for ref in body["citations"]] == ["S2"]


async def test_search_failure(test_client):
    client, stub, app = test_client
    stub.search = True
    app.state.knowledge_base.search.side_effect = ServiceUnavailableError(
        "Lookup failed", code="retrieval_failed"
    )
    res = await client.post("/api/v1/chat/stream", json={"message": "UPI?"})
    frames = _parse_sse(res.text)
    assert frames[-1][0] == "error" and frames[-1][1]["code"] == "retrieval_failed"
    assert not stub.recorded_requests
    assert (
        await client.post("/api/v1/chat", json={"message": "UPI?"})
    ).status_code == 503


@pytest.mark.skipif(
    os.getenv("TEST_GEMINI_RAG") != "1", reason="sends P-Pay passages to Gemini"
)
async def test_live_rag(test_client, base_settings):
    # Isolated SQLite chat history, real document search and Gemini stream.
    client, _, app = test_client
    settings = get_settings()
    base_settings.google_model = settings.google_model
    app.state.gemini_client = GeminiClient(api_key=settings.google_api_key)
    engine, _ = create_engine_and_sessionmaker(settings.database_url)
    app.state.knowledge_base = KnowledgeBase(
        engine, QueryPlanner(app.state.gemini_client, settings.google_rewrite_model)
    )
    try:
        result = await client.post(
            "/api/v1/chat/stream",
            json={
                "message": "What does PP-UPI-008 mean? Give one sentence with a citation."
            },
        )
        frames = _parse_sse(result.text)
        name, last = frames[-1]
        assert name == "completed", last.get("code")
        answer = "".join(data["text"] for event, data in frames if event == "delta")
        print(answer, [(s["id"], s["file_name"]) for s in last["citations"]])
        assert any(
            "PP-UPI-008" in s["excerpt"] and f"[{s['id']}]" in answer
            for s in last["citations"]
        )
    finally:
        await engine.dispose()


@pytest.mark.skipif(os.getenv("TEST_GEMINI_RAG") != "1", reason="live greeting")
async def test_live_hello(test_client, base_settings):
    client, _, app = test_client
    settings = get_settings()
    base_settings.google_model = settings.google_model
    app.state.gemini_client = GeminiClient(settings.google_api_key)
    result = await client.post("/api/v1/chat/stream", json={"message": "hello"})
    frames = _parse_sse(result.text)
    assert frames[-1][0] == "completed", frames[-1]
    app.state.knowledge_base.search.assert_not_awaited()
    assert not any(d.get("step") == "retrieving_sources" for _, d in frames)
    assert not frames[-1][1]["citations"]
    answer = "".join(d["text"] for e, d in frames if e == "delta")
    assert answer.strip()
    print("Greeting", answer.encode("ascii", "replace").decode())
