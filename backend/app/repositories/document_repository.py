"""Read and write documents and their pgvector embeddings."""

from dataclasses import dataclass

from pgvector.sqlalchemy import Vector
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine

from app.services.document_catalog import build_catalog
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
    affinity: float = 0.0


async def keyword_chunks(
    engine: AsyncEngine,
    terms: list[str],
    identifiers: list[str],
    limit: int = 5,
    *,
    documents: list[str],
    sections: list[str],
) -> list[KeywordHit]:
    """REQ-027: search text, preserving punctuation in payment identifiers."""
    extra = ""
    if identifiers:
        # Only the service's constrained identifier is used, never a user regex.
        ranking = """
            CASE WHEN (c.metadata->>'heading') ~* :pattern
                   OR regexp_count(c.content, :pattern, 1, 'i') > 1 THEN 2
                 ELSE 1 END AS rank
        """
        match = "c.content ~* :pattern"
        pattern = rf"\m({'|'.join(identifiers)})\M"
        params = {"pattern": pattern}
    elif terms:
        # Terms are plain words. Use the same stemming for file names and body text.
        extra = r"""
            CROSS JOIN (
                SELECT websearch_to_tsquery('english', :any_terms) AS any_q,
                       plainto_tsquery('english', :all_terms) AS all_q,
                       tsvector_to_array(to_tsvector('english', :all_terms)) AS words
            ) q
            CROSS JOIN LATERAL (
                SELECT to_tsvector('english', c.content) AS body,
                       to_tsvector('english', regexp_replace(d.file_name,
                            '[^[:alnum:]]+', ' ', 'g')) AS title
            ) doc
            CROSS JOIN LATERAL (
                SELECT CAST(d.id AS text) = ANY(CAST(:documents AS text[])) AS preferred,
                       concat(d.id, ':', c.chunk_index) = ANY(CAST(:sections AS text[])) AS selected
            ) hint
        """
        ranking = """
            (CASE WHEN doc.body @@ q.all_q THEN 2 ELSE 0 END
             + CASE WHEN doc.title @@ q.any_q THEN 1 ELSE 0 END
             + cardinality(ARRAY(SELECT unnest(q.words)
                                 INTERSECT SELECT unnest(tsvector_to_array(doc.body))))
             + ts_rank_cd(doc.body, CASE WHEN doc.body @@ q.all_q
                                        THEN q.all_q ELSE q.any_q END, 32)
             + CASE WHEN hint.preferred THEN 1 ELSE 0 END
             + CASE WHEN hint.selected THEN 3 ELSE 0 END
            ) AS rank,
            CAST((CASE WHEN hint.preferred THEN 0.002 ELSE 0 END
                  + CASE WHEN hint.selected THEN 0.006 ELSE 0 END) AS double precision) AS affinity
        """
        match = "(doc.body @@ q.any_q OR doc.title @@ q.any_q OR hint.selected)"
        params = {
            "any_terms": " OR ".join(terms),
            "all_terms": " ".join(terms),
            "documents": documents,
            "sections": sections,
        }
    else:
        return []

    query = text(f"""
        SELECT c.id AS chunk_id, d.file_name, c.chunk_index, c.content,
               CAST(c.metadata->>'page' AS integer) AS page,
               c.metadata->>'heading' AS heading, {ranking}
        FROM document_chunks c JOIN documents d ON d.id = c.document_id
        {extra}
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
            INSERT INTO documents (file_name, file_type, catalog) VALUES (:name, :kind, :catalog)
            ON CONFLICT (file_name) DO UPDATE SET file_type = EXCLUDED.file_type, catalog = EXCLUDED.catalog
            RETURNING id
        """).bindparams(bindparam("catalog", type_=JSONB)),
            {
                "name": name,
                "kind": suffix.lstrip("."),
                "catalog": build_catalog(name, chunks),
            },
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


async def backfill_catalog(engine: AsyncEngine) -> int:
    async with engine.begin() as conn:
        await conn.execute(
            text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS catalog jsonb")
        )
    async with engine.begin() as conn:
        docs = (
            await conn.execute(
                text("""
            SELECT id,file_name FROM documents WHERE catalog IS NULL ORDER BY id FOR UPDATE
        """)
            )
        ).all()
        count = 0
        for doc in docs:
            rows = await conn.execute(
                text("""
                SELECT content,metadata FROM document_chunks
                WHERE document_id=:id ORDER BY chunk_index
            """),
                {"id": doc.id},
            )
            chunks = [Chunk(row.content, row.metadata) for row in rows]
            if chunks:
                await conn.execute(
                    text(
                        "UPDATE documents SET catalog=:catalog WHERE id=:id"
                    ).bindparams(bindparam("catalog", type_=JSONB)),
                    {"id": doc.id, "catalog": build_catalog(doc.file_name, chunks)},
                )
                count += 1
        return count


async def read_catalog(engine: AsyncEngine) -> dict:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT id,file_name,catalog FROM documents WHERE catalog IS NOT NULL ORDER BY id"
            )
        )
        return {str(row.id): dict(row.catalog, name=row.file_name) for row in rows}
