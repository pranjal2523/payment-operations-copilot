"""Read and write documents and their pgvector embeddings."""

from dataclasses import dataclass

from pgvector.sqlalchemy import Vector
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine

from app.services.document_chunks import Chunk


@dataclass(frozen=True)
class Passage:
    chunk_id: int
    file_name: str
    chunk_index: int
    page: int | None
    heading: str | None
    content: str


@dataclass(frozen=True)
class SearchHit(Passage):
    similarity: float


@dataclass(frozen=True)
class KeywordHit(Passage):
    rank: float


async def keyword_chunks(
    engine: AsyncEngine, terms: str, identifiers: list[str], limit: int = 5
) -> list[KeywordHit]:
    """REQ-027: search text, preserving punctuation in payment identifiers."""
    if identifiers:
        # Only the service's constrained identifier is used, never a user regex.
        ranking = """
            CASE WHEN (c.metadata->>'heading') ~* :pattern
                   OR c.content ~* :directory_entry THEN 2
                 ELSE 1 END AS rank
        """
        match = "c.content ~* :pattern"
        pattern = rf"\m({'|'.join(identifiers)})\M"
        # Directory entries are formatted as "Merchant name / PP-101 / 4.8 out of 5".
        params = {"pattern": pattern, "directory_entry": rf"/\s*{pattern}\s*/\s*[0-5]"}
    else:
        ranking = """
            ts_rank_cd(to_tsvector('english', c.content),
                       plainto_tsquery('english', :terms)) AS rank
        """
        match = (
            "to_tsvector('english', c.content) @@ plainto_tsquery('english', :terms)"
        )
        params = {"terms": terms}

    query = text(f"""
        SELECT c.id AS chunk_id, d.file_name, c.chunk_index, c.content,
               CAST(c.metadata->>'page' AS integer) AS page,
               c.metadata->>'heading' AS heading, {ranking}
        FROM document_chunks c JOIN documents d ON d.id = c.document_id
        WHERE {match}
        ORDER BY rank DESC, c.id
        LIMIT :limit
    """)
    async with engine.connect() as conn:
        rows = await conn.execute(query, {**params, "limit": limit})
        return [KeywordHit(**row) for row in rows.mappings()]


async def nearest_chunks(
    engine: AsyncEngine, vector: list[float], model: str, revision: str, limit: int = 5
) -> list[SearchHit]:
    """REQ-026: exact cosine search within the same embedding space."""
    query = text("""
        SELECT c.id AS chunk_id, d.file_name, c.chunk_index, c.content,
               CAST(c.metadata->>'page' AS integer) AS page,
               c.metadata->>'heading' AS heading,
               1 - (c.embedding <=> :query_vector) AS similarity
        FROM document_chunks c JOIN documents d ON d.id = c.document_id
        WHERE c.embedding_model = :model AND c.metadata->>'revision' = :revision
          AND vector_dims(c.embedding) = 384 AND vector_norm(c.embedding) > 0
        ORDER BY c.embedding <=> :query_vector, c.id
        LIMIT :limit
    """).bindparams(bindparam("query_vector", type_=Vector(384)))
    async with engine.connect() as conn:
        rows = await conn.execute(
            query,
            {
                "query_vector": vector,
                "model": model,
                "revision": revision,
                "limit": limit,
            },
        )
        return [SearchHit(**row) for row in rows.mappings()]


async def current_count(engine: AsyncEngine, name: str, fingerprint: dict) -> int:
    query = text("""
        SELECT count(*) FROM documents d JOIN document_chunks c ON d.id = c.document_id
        WHERE d.file_name = :name
        HAVING bool_and(c.metadata @> :fingerprint AND vector_dims(c.embedding) = 384)
           AND count(*) = min((c.metadata->>'chunk_count')::integer)
    """).bindparams(bindparam("fingerprint", type_=JSONB))
    async with engine.connect() as conn:
        return await conn.scalar(query, {"name": name, "fingerprint": fingerprint}) or 0


async def replace_chunks(
    engine: AsyncEngine,
    name: str,
    suffix: str,
    fingerprint: dict,
    chunks: list[Chunk],
    vectors: list[list[float]],
) -> None:
    if not chunks or len(chunks) != len(vectors):
        raise ValueError("Expected one embedding for each nonempty chunk")
    if any(len(vector) != 384 for vector in vectors):
        raise ValueError("Expected 384 dimensions for multilingual-e5-small")

    async with engine.begin() as conn:
        document_id = await conn.scalar(
            text("""
            INSERT INTO documents (file_name, file_type) VALUES (:name, :kind)
            ON CONFLICT (file_name) DO UPDATE SET file_type = EXCLUDED.file_type
            RETURNING id
        """),
            {"name": name, "kind": suffix.lstrip(".")},
        )
        await conn.execute(
            text("DELETE FROM document_chunks WHERE document_id = :doc"),
            {"doc": document_id},
        )
        insert = text("""
            INSERT INTO document_chunks
                (document_id, chunk_index, content, metadata, embedding_model, embedding)
            VALUES (:doc, :idx, :content, :meta, :model, :embedding)
        """).bindparams(
            bindparam("meta", type_=JSONB), bindparam("embedding", type_=Vector(384))
        )
        await conn.execute(
            insert,
            [
                {
                    "doc": document_id,
                    "idx": i,
                    "content": chunk.text,
                    "meta": {**fingerprint, **chunk.source, "chunk_count": len(chunks)},
                    "model": fingerprint["model"],
                    "embedding": vector,
                }
                for i, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
            ],
        )
