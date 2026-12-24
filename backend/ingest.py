"""Run from backend with python ingest.py. Only docs/new is scanned."""

import argparse
import asyncio
import hashlib
import logging
from functools import lru_cache
from pathlib import Path

from filelock import FileLock
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import get_settings
from app.db.session import create_engine_and_sessionmaker
from app.integrations.e5 import MODEL, REVISION, E5Encoder
from app.repositories.document_repository import (
    backfill_catalog,
    current_count,
    replace_chunks,
)
from app.services.document_chunks import sections, split_section

DOCS = Path(__file__).resolve().parent / "docs"
logger = logging.getLogger(__name__)
encoder = lru_cache(maxsize=1)(E5Encoder)


async def ingest_file(engine: AsyncEngine, path: Path, archive: Path) -> str:
    suffix = path.suffix.lower()
    if suffix not in {".md", ".pdf"} or path.is_symlink():
        raise ValueError("Only regular PDF and Markdown files are supported")
    data = path.read_bytes()
    fingerprint = {
        "sha256": hashlib.sha256(data).hexdigest(),
        "model": MODEL,
        "revision": REVISION,
        "chunker": 1,
    }
    count = await current_count(engine, path.name, fingerprint)
    if count:
        result = f"unchanged ({count} chunks)"
    else:
        model = encoder()
        chunks = [
            part
            for section in sections(data, suffix)
            for part in split_section(section, model.tokenizer)
        ]
        if not chunks:
            raise ValueError("No text was found")
        vectors = model.encode([chunk.text for chunk in chunks])
        if path.read_bytes() != data:
            raise ValueError("Source changed during encoding. Retry the finished file.")
        await replace_chunks(engine, path.name, suffix, fingerprint, chunks, vectors)
        result = f"embedded {len(chunks)} chunks"

    # Commit first. An interrupted move can be retried without re-embedding.
    if path.read_bytes() != data:
        raise ValueError("Source changed before archive. Rerun ingestion.")
    path.replace(archive / path.name)
    return result


async def run(root: Path = DOCS, *, metadata_only: bool = False) -> int:
    inbox, archive = root / "new", root / "embedded"
    for folder in (inbox, archive):
        folder.mkdir(parents=True, exist_ok=True)
    failures = 0
    with FileLock(root / ".ingest.lock", timeout=0):
        files = sorted(p for p in inbox.iterdir() if p.is_file())
        if not files and not metadata_only:
            print("No new documents.")
            return 0
        engine, _ = create_engine_and_sessionmaker(get_settings().database_url)
        try:
            updated = await backfill_catalog(engine)
            print(f"Catalogs generated for {updated} existing documents.")
            if metadata_only:
                return 0
            for path in files:
                try:
                    result = await ingest_file(engine, path, archive)
                    print(f"{path.name}: {result}", flush=True)
                except Exception as exc:  # noqa: BLE001 - isolate each failed input
                    logger.error(
                        "%s left in new (%s): %s",
                        path.name,
                        type(exc).__name__,
                        str(exc).splitlines()[0][:200] if str(exc) else "no details",
                    )
                    failures += 1
        finally:
            await engine.dispose()
    return int(failures > 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--metadata-only",
        action="store_true",
        help="Backfill missing catalogs from stored chunks without encoding or moving files",
    )
    raise SystemExit(asyncio.run(run(metadata_only=parser.parse_args().metadata_only)))
