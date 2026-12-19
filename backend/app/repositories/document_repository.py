"""Persist a complete document version in one PostgreSQL transaction."""

from pgvector.sqlalchemy import Vector
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine

from app.services.document_chunks import Chunk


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
