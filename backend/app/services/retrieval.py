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
from app.services.query_planner import IDENTIFIER, SearchPlan

RRF_K = 60
CANDIDATES = 20


@dataclass(frozen=True)
class HybridHit(Passage):
    rrf: float
    semantic_position: int | None
    keyword_position: int | None
    definition: bool


def fuse(
    semantic: list[SearchHit],
    keywords: list[KeywordHit],
    *,
    has_identifier: bool,
    limit: int = 5,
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

    # Source affinity is bounded. Unselected documents still compete via RRF.
    affinity = {h.chunk_id: h.affinity for h in keywords}

    def priority(hit: HybridHit):
        return (
            not hit.definition,
            -(hit.rrf + affinity.get(hit.chunk_id, 0)),
            hit.chunk_id,
        )

    ranked = sorted(results, key=priority)
    if has_identifier:
        return ranked[:limit]
    # Prefer different pages over repeated windows of the same PDF page.
    pages = set()
    distinct, overflow = [], []
    for hit in ranked:
        key = (hit.file_name, hit.page)
        if hit.page is not None and key in pages:
            overflow.append(hit)
        else:
            distinct.append(hit)
            pages.add(key)
    return (distinct + overflow)[:limit]


async def retrieve_keywords(
    engine: AsyncEngine,
    question: str,
    limit: int = 5,
    *,
    original: str | None = None,
    plan: SearchPlan | None = None,
) -> list[KeywordHit]:
    """Preserve exact codes, otherwise rank partial and full lexical matches."""
    if not question.strip():
        raise ValueError("Enter a nonempty question")
    raw = original or question
    codes = IDENTIFIER.findall(raw)
    cleaned = re.sub(
        r"\b(?:p-pay|tell|show|list|give|many|long|does|take|mean|explain|or)\b",
        " ",
        " ".join([question, *plan.keywords]) if plan else question,
        flags=re.IGNORECASE,
    )
    words = list(dict.fromkeys(re.findall(r"\w+", cleaned.lower())))[:24]
    return await keyword_chunks(
        engine,
        words,
        codes,
        limit,
        documents=plan.documents if plan else [],
        sections=plan.sections if plan else [],
    )


async def retrieve_semantic(
    engine: AsyncEngine, encoder: E5Encoder, question: str, limit: int = 5
) -> list[SearchHit]:
    vector = await asyncio.to_thread(encoder.encode_query, question)
    return await nearest_chunks(engine, vector, MODEL, REVISION, limit)


async def retrieve(
    engine: AsyncEngine,
    encoder: E5Encoder,
    question: str,
    *,
    original: str | None = None,
    plan: SearchPlan | None = None,
) -> list[HybridHit]:
    semantic, keywords = await asyncio.gather(
        retrieve_semantic(engine, encoder, question, CANDIDATES),
        retrieve_keywords(engine, question, CANDIDATES, original=original, plan=plan),
    )
    raw = original or question
    return fuse(
        semantic,
        keywords,
        has_identifier=bool(IDENTIFIER.search(raw)),
        limit=plan.limit if plan else 5,
    )
