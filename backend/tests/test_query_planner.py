"""REQ-031: verify generic plans and directory evidence through the chat API."""

import json
import os
import re
from unittest.mock import AsyncMock

import pytest

from app.core.config import get_settings
from app.db.session import create_engine_and_sessionmaker
from app.integrations.llm.gemini_client import GeminiClient, GeminiError
from app.repositories.document_repository import read_catalog
from app.schemas.llm import LLMMessage
from app.services.document_catalog import build_catalog
from app.services.document_chunks import Chunk
from app.services.grounding import KnowledgeBase
from app.services.query_planner import QueryPlanner
from tests.conftest import StubGeminiClient
from tests.test_api_endpoints import _parse_sse

QUESTION = "tell me about 5 p-pay clients ?"


@pytest.fixture
def catalog(monkeypatch):
    doc = build_catalog(
        "Teams.md",
        [
            Chunk("# Design\nAlex", {"heading": "Design"}),
            Chunk("# Engineering\nJo", {"heading": "Engineering"}),
        ],
    )
    monkeypatch.setattr(
        "app.services.query_planner.read_catalog", AsyncMock(return_value={"7": doc})
    )
    return doc


async def test_generic_plan(catalog):
    client = StubGeminiClient(
        response_text=json.dumps(
            {
                "query": "engineering employees",
                "documents": ["7", "999"],
                "sections": ["7:1", "7:999"],
                "intent": "list",
                "count": 20,
            }
        )
    )
    planner = QueryPlanner(client, "lite")
    for question in ("Who is PP-101?", "PP-UPI-008"):
        assert (await planner.plan(None, question, [])).query == question
    assert not client.recorded_requests
    history = [LLMMessage(role="user", content="x" * 900)] * 5
    plan = await planner.plan(None, "List 20 engineers", history)
    assert plan.documents == ["7"] and plan.sections == ["7:1"] and plan.limit == 8
    req = client.recorded_requests[0]
    assert req.model == "lite" and req.max_output_tokens == 192 and req.json_output
    payload = json.loads(req.messages[0].content)
    assert payload["catalog"]["7"]["sections"]["7:1"] == "Engineering"
    assert len(payload["context"]) == 2 and len(payload["context"][0]["text"]) == 240


@pytest.mark.parametrize(
    "bad", ["", '{"query":"PP-999"}', '{"query":"   "}', '{"intent":"delete"}']
)
async def test_invalid_plan_uses_original(bad, catalog):
    planner = QueryPlanner(StubGeminiClient(response_text=bad), "lite")
    assert (await planner.plan(None, QUESTION, [])).query == QUESTION


async def test_outage_falls_back(catalog):
    client = StubGeminiClient(generate_error=GeminiError("busy"))
    assert (
        await QueryPlanner(client, "lite").plan(None, QUESTION, [])
    ).query == QUESTION


@pytest.mark.skipif(os.getenv("TEST_RETRIEVAL_DB") != "1", reason="requires P-Pay data")
async def test_directory_pages():
    engine, _ = create_engine_and_sessionmaker(get_settings().database_url)
    try:
        docs = await read_catalog(engine)
        key = next(
            k for k, d in docs.items() if d["name"] == "P-Pay-Company-and-Clients.pdf"
        )
        client = StubGeminiClient(
            response_text=json.dumps(
                {
                    "query": "client directory records business ratings",
                    "documents": [key],
                    "sections": [
                        f"{key}:{section['start']}"
                        for section in docs[key]["sections"]
                        if section["page"] > 1
                    ],
                    "intent": "list",
                    "count": 5,
                }
            )
        )
        kb = KnowledgeBase(engine, QueryPlanner(client, "lite"))
        hits = await kb.search(QUESTION, [])
        assert {h.page for h in hits[:4]} == {2, 3, 4, 5}
        assert all(h.file_name == "P-Pay-Company-and-Clients.pdf" for h in hits[:4])
        assert (
            len(set(re.findall(r"PP-\d{3}", "\n".join(h.content for h in hits[:4]))))
            == 16
        )
    finally:
        await engine.dispose()


@pytest.mark.skipif(
    os.getenv("TEST_GEMINI_RAG") != "1", reason="live Gemini tool and RAG calls"
)
async def test_live_five_clients(test_client, base_settings):
    client, _, app = test_client
    settings = get_settings()
    base_settings.google_model = settings.google_model
    gemini = GeminiClient(settings.google_api_key)
    app.state.gemini_client = gemini
    engine, _ = create_engine_and_sessionmaker(settings.database_url)
    planner = QueryPlanner(gemini, settings.google_rewrite_model)
    gemini.generate = AsyncMock(wraps=gemini.generate)
    app.state.knowledge_base = KnowledgeBase(engine, planner)
    search = AsyncMock(wraps=app.state.knowledge_base.search)
    app.state.knowledge_base.search = search
    try:
        result = await client.post("/api/v1/chat/stream", json={"message": QUESTION})
        frames = _parse_sse(result.text)
        name, last = frames[-1]
        assert name == "completed", last.get("message", "")[:600]
        search.assert_awaited_once()
        print("Search query", search.await_args.args[0])
        assert [
            d["status"]
            for e, d in frames
            if e == "activity" and d["step"] == "retrieving_sources"
        ] == ["in_progress", "completed"]
        assert sum(e == "stream_started" for e, d in frames) == 1
        gemini.generate.assert_awaited_once()
        answer = "".join(data["text"] for event, data in frames if event == "delta")
        refs = last["citations"]
        print(
            answer.encode("ascii", "replace").decode(),
            [(s["id"], s["page"]) for s in refs],
        )
        names = {
            m.group(1).strip()
            for s in refs
            if s["file_name"] == "P-Pay-Company-and-Clients.pdf"
            and f"[{s['id']}]" in answer
            for m in re.finditer(r"^(.+?)\s+/\s+PP-\d+\s+/", s["excerpt"], re.MULTILINE)
        }
        assert len([n for n in names if n.lower() in answer.lower()]) == 5
    finally:
        await engine.dispose()
