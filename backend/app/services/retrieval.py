"""Read-only document retrieval, independent of chat generation."""

import asyncio
import re
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from app.integrations.e5 import MODEL, REVISION, E5Encoder
from app.repositories.document_repository import (
    KeywordHit,
    Passage,
    SearchHit,
    keyword_chunks,
    nearest_chunks,
)

RRF_K = 60
CANDIDATES = 20
IDENTIFIER = re.compile(r"\bPP-(?:[A-Z]+-)?[0-9]+\b", re.IGNORECASE)


@dataclass(frozen=True)
class HybridHit(Passage):
    rrf: float
    semantic_position: int | None
    keyword_position: int | None
    definition: bool


def fuse(
    semantic: list[SearchHit], keywords: list[KeywordHit], *, has_identifier: bool
) -> list[HybridHit]:
    """REQ-028: one vote per ranked list, keyed by database chunk ID."""
    semantic_ranks = {hit.chunk_id: i for i, hit in enumerate(semantic, 1)}
    keyword_ranks = {hit.chunk_id: i for i, hit in enumerate(keywords, 1)}
    # Never substitute a nearby but different code for an unknown identifier.
    candidates = {hit.chunk_id: hit for hit in keywords}
    if not has_identifier:
        candidates.update({hit.chunk_id: hit for hit in semantic})

    results = []
    for key, hit in candidates.items():
        s, k = semantic_ranks.get(key), keyword_ranks.get(key)
        score = sum(1 / (RRF_K + rank) for rank in (s, k) if rank is not None)
        definition = has_identifier and isinstance(hit, KeywordHit) and hit.rank == 2
        results.append(
            HybridHit(
                key,
                hit.file_name,
                hit.chunk_index,
                hit.page,
                hit.heading,
                hit.content,
                score,
                s,
                k,
                definition,
            )
        )
    return sorted(results, key=lambda h: (not h.definition, -h.rrf, h.chunk_id))[:5]


async def retrieve_keywords(
    engine: AsyncEngine, question: str, limit: int = 5
) -> list[KeywordHit]:
    """Look up a P-Pay identifier or require all remaining English search terms."""
    if not question.strip():
        raise ValueError("Enter a nonempty question")
    codes = IDENTIFIER.findall(question)
    # Remove common question framing before PostgreSQL builds its AND query.
    terms = re.sub(
        r"^\s*(?:how many|how long|what does|explain)\s+",
        "",
        question,
        flags=re.IGNORECASE,
    )
    if terms != question:
        terms = re.sub(
            r"\bdoes\b|\b(?:take|mean)\s*\??$", " ", terms, flags=re.IGNORECASE
        )
    return await keyword_chunks(engine, terms, codes, limit)


async def retrieve_semantic(
    engine: AsyncEngine, encoder: E5Encoder, question: str, limit: int = 5
) -> list[SearchHit]:
    vector = await asyncio.to_thread(encoder.encode_query, question)
    return await nearest_chunks(engine, vector, MODEL, REVISION, limit)


async def retrieve(
    engine: AsyncEngine, encoder: E5Encoder, question: str
) -> list[HybridHit]:
    semantic, keywords = await asyncio.gather(
        retrieve_semantic(engine, encoder, question, CANDIDATES),
        retrieve_keywords(engine, question, CANDIDATES),
    )
    return fuse(semantic, keywords, has_identifier=bool(IDENTIFIER.search(question)))
