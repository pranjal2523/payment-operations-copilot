"""REQ-026 to REQ-028: verify semantic, keyword and hybrid ranking."""

import os
from unittest.mock import Mock

import pytest
from sqlalchemy import text

np = pytest.importorskip("numpy")
pytest.importorskip("onnxruntime")
search = pytest.importorskip("retrieve")
e5 = pytest.importorskip("app.integrations.e5")
retrieval = pytest.importorskip("app.services.retrieval")


def test_rrf_combines_positions_and_breaks_ties_by_id():
    semantic = [
        retrieval.SearchHit(i, "a", i, 1, None, "text", 0.9) for i in range(1, 7)
    ]
    keywords = [
        retrieval.KeywordHit(i, "a", i, 1, None, "text", 0.01) for i in (2, 1, 6)
    ]
    hits = retrieval.fuse(semantic, keywords, has_identifier=False)
    assert [h.chunk_id for h in hits] == [1, 2, 6, 3, 4]
    assert hits[0].rrf == pytest.approx(1 / 61 + 1 / 62)
    assert hits[3].rrf == pytest.approx(1 / 63)
    assert hits[3].keyword_position is None


def test_exact_definition_beats_higher_scoring_mention():
    semantic = [retrieval.SearchHit(1, "a", 0, 1, None, "PP-101", 0.9)]
    keywords = [
        retrieval.KeywordHit(2, "b", 0, 2, None, "PP-101", 2),
        retrieval.KeywordHit(1, "a", 0, 1, None, "PP-101", 1),
    ]
    hits = retrieval.fuse(semantic, keywords, has_identifier=True)
    assert hits[0].definition and hits[0].rrf < hits[1].rrf
    assert retrieval.fuse(semantic, [], has_identifier=True) == []


@pytest.mark.skipif(
    os.getenv("TEST_RETRIEVAL_DB") != "1", reason="requires ingested P-Pay documents"
)
async def test_default_hybrid_lookup(monkeypatch, capsys):
    encoder = e5.E5Encoder()
    monkeypatch.setattr(search, "E5Encoder", lambda: encoder)
    await search.run("What is PP-UPI-008?")
    output = capsys.readouterr().out
    assert "1. P-Pay-Error-Codes.md | PP-UPI-008" in output
    assert "RRF" in output and "exact definition" in output
    engine, _ = search.create_engine_and_sessionmaker(
        search.get_settings().database_url
    )
    try:
        hits = await search.retrieve(engine, encoder, "Who is pp-101?")
        assert hits[0].definition and "Copper Kite Bazaar" in hits[0].content
        assert all("PP-101" in h.content for h in hits)
        assert not await search.retrieve(engine, encoder, "What is PP-UPI-999?")
        hits = await search.retrieve(
            engine, encoder, "How many working days does a UPI refund take?"
        )
        assert len(hits) == 5 and hits[0].page == 3
        assert hits[0].rrf == pytest.approx(2 / 61)
    finally:
        await engine.dispose()


async def test_keyword_rejects_blank():
    with pytest.raises(ValueError, match="nonempty"):
        await search.retrieve_keywords(Mock(), "   ")


@pytest.mark.skipif(
    os.getenv("TEST_RETRIEVAL_DB") != "1", reason="requires ingested P-Pay documents"
)
async def test_keyword_lookup(monkeypatch, capsys):
    monkeypatch.setattr(search, "E5Encoder", lambda: pytest.fail("E5 was loaded"))
    await search.run("What does pp-upi-008 mean?", "keyword")
    output = capsys.readouterr().out
    assert output.count("keyword rank") == 5
    assert "1. P-Pay-Error-Codes.md | PP-UPI-008" in output
    engine, _ = search.create_engine_and_sessionmaker(
        search.get_settings().database_url
    )
    try:
        for question in ("PP-UPI-00", "PP-UPI-999", "and the", "!!!"):
            assert not await search.retrieve_keywords(engine, question)
        hits = await search.retrieve_keywords(
            engine, "How many working days does a UPI refund take?"
        )
        assert [h.page for h in hits[:2]] == [3, 1]
        assert all(h.file_name == "P-Pay-Company-Policies.pdf" for h in hits[:2])
        assert hits[0].rank > hits[1].rank > 0
        partial = await search.retrieve_keywords(engine, "refund UPI nonexistentterm")
        assert partial and "refund" in partial[0].content.lower()
        client = await search.retrieve_keywords(engine, "PP-101")
        assert client and all("PP-101" in h.content for h in client)
    finally:
        await engine.dispose()


def test_query_and_passage_prefixes(monkeypatch):
    encoder = object.__new__(e5.E5Encoder)
    encode = Mock(return_value=[[1.0] * 384])
    monkeypatch.setattr(encoder, "_encode", encode)
    assert len(encoder.encode_query("  refund  ")) == 384
    encode.assert_called_once_with(["refund"], "query: ")
    encoder.encode(["policy"])
    encode.assert_called_with(["policy"], "passage: ")
    with pytest.raises(ValueError, match="nonempty"):
        encoder.encode_query("  ")


@pytest.mark.skipif(
    os.getenv("TEST_RETRIEVAL_DB") != "1", reason="requires ingested P-Pay documents"
)
async def test_top_five_against_numpy():
    engine, _ = search.create_engine_and_sessionmaker(
        search.get_settings().database_url
    )
    try:
        encoder = e5.E5Encoder()
        question = "How many working days does a UPI refund take?"
        with pytest.raises(ValueError, match="512"):
            encoder.encode_query("payment " * 600)
        hits = await search.retrieve_semantic(engine, encoder, question)
        assert len(hits) == 5
        assert hits[0].file_name == "P-Pay-Company-Policies.pdf"
        assert hits[0].page == 3 and "1 to 3 working days" in hits[0].content
        async with engine.connect() as conn:
            rows = await conn.execute(
                text("""
                SELECT id, CAST(embedding AS real[]) FROM document_chunks
                WHERE embedding_model = :model AND metadata->>'revision' = :revision
                  AND vector_dims(embedding) = 384 AND vector_norm(embedding) > 0
            """),
                {"model": e5.MODEL, "revision": e5.REVISION},
            )
        query = np.asarray(encoder.encode_query(question))
        scores = {
            idx: np.dot(vec, query) / (np.linalg.norm(vec) * np.linalg.norm(query))
            for idx, vec in rows
        }
        expected = sorted(scores, key=lambda idx: (-scores[idx], idx))[:5]
        assert [hit.chunk_id for hit in hits] == expected
        for hit in hits:
            assert hit.similarity == pytest.approx(scores[hit.chunk_id], abs=1e-5)
    finally:
        await engine.dispose()
