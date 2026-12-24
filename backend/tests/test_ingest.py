"""REQ-025. Optional integration test uses connection-local temporary tables."""

import os
from contextlib import asynccontextmanager
from shutil import copyfile

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

pytest.importorskip("onnxruntime")
ingest = pytest.importorskip("ingest")


def test_markdown_codes_keep_their_explanations():
    items = list(ingest.sections(b"### A\nFirst\n### B\nSecond", ".md"))
    assert [item.text for item in items] == ["### A\nFirst", "### B\nSecond"]
    assert items[1].source == {"heading": "B"}


async def test_empty_queue(tmp_path):
    assert await ingest.run(tmp_path) == 0
    assert (tmp_path / "embedded").is_dir()


@pytest.mark.skipif(
    os.getenv("TEST_INGEST_DB") != "1", reason="requires local pgvector"
)
async def test_document_update(tmp_path, monkeypatch):
    engine, _ = ingest.create_engine_and_sessionmaker(
        ingest.get_settings().database_url
    )
    try:
        async with engine.connect() as conn:
            # Keep a single session to guarantee temp tables shadow the real ones.
            async with conn.begin():
                for table in ("documents", "document_chunks"):
                    await conn.execute(
                        text(
                            f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL)"
                        )
                    )

            class TemporaryDB:
                @asynccontextmanager
                async def begin(self):
                    async with conn.begin():
                        yield conn

                connect = begin

            db = TemporaryDB()
            path = tmp_path / "policy.md"
            archive = tmp_path / "embedded"
            archive.mkdir()
            saved = archive / path.name
            path.write_text("# Refunds\nThree days\n## Old rule\nCredit")
            await ingest.ingest_file(db, path, archive)
            assert not path.exists()
            from app.repositories.document_repository import (
                backfill_catalog,
                read_catalog,
            )
            from app.services.query_planner import SearchPlan
            from app.services.retrieval import retrieve_keywords

            before = await read_catalog(db)
            # No literal overlap. A generic section hint still retrieves its text.
            key = next(iter(before))
            plan = SearchPlan(
                query="historical reimbursement", documents=[key], sections=[f"{key}:1"]
            )
            hits = await retrieve_keywords(db, plan.query, plan=plan)
            assert [hit.heading for hit in hits] == ["Old rule"]
            assert next(iter(before.values()))["sections"][1]["label"] == "Old rule"
            async with conn.begin():
                await conn.execute(text("UPDATE pg_temp.documents SET catalog=NULL"))
            assert await backfill_catalog(db) == 1
            assert await backfill_catalog(db) == 0
            assert await read_catalog(db) == before
            copyfile(saved, path)
            original = ingest.encoder
            monkeypatch.setattr(
                ingest, "encoder", lambda: pytest.fail("unnecessary encoding")
            )
            assert "unchanged" in await ingest.ingest_file(db, path, archive)
            monkeypatch.setattr(ingest, "encoder", original)
            path.write_text("# Refunds\nTwo days")
            with monkeypatch.context() as patch:
                patch.setattr(original(), "encode", lambda texts: [[1.0]])
                with pytest.raises(ValueError, match="384 dimensions"):
                    await ingest.ingest_file(db, path, archive)
            # Simulate a write failure after the old chunks have been deleted.
            async with conn.begin():
                await conn.execute(
                    text(
                        "ALTER TABLE pg_temp.document_chunks ADD CONSTRAINT test_failure "
                        "CHECK (content NOT LIKE '%Two days%')"
                    )
                )
            with pytest.raises(IntegrityError):
                await ingest.ingest_file(db, path, archive)
            assert path.exists() and "Three days" in saved.read_text()
            async with conn.begin():
                await conn.execute(
                    text(
                        "ALTER TABLE pg_temp.document_chunks DROP CONSTRAINT test_failure"
                    )
                )
                assert (
                    await conn.scalar(
                        text("SELECT count(*) FROM pg_temp.document_chunks")
                    )
                    == 2
                )
            await ingest.ingest_file(db, path, archive)
            assert not path.exists() and "Two days" in saved.read_text()
            updated = next(iter((await read_catalog(db)).values()))
            assert "Two days" in updated["summary"] and len(updated["sections"]) == 1
            assert (
                await conn.scalar(text("SELECT count(*) FROM pg_temp.documents")) == 1
            )
            result = await conn.execute(
                text(
                    "SELECT content, vector_dims(embedding) FROM pg_temp.document_chunks"
                )
            )
            assert result.one() == (saved.read_bytes().decode("utf-8"), 384)
    finally:
        await engine.dispose()
