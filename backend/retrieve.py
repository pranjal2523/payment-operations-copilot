"""Run from backend with python retrieve.py "How long do UPI refunds take?"."""

import argparse
import asyncio
import sys

from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.db.session import create_engine_and_sessionmaker
from app.integrations.e5 import E5Encoder
from app.integrations.llm.gemini_client import GeminiClient
from app.repositories.document_repository import KeywordHit
from app.services.query_planner import QueryPlanner
from app.services.retrieval import (
    HybridHit,
    retrieve,
    retrieve_keywords,
    retrieve_semantic,
)


async def run(question: str, mode: str = "hybrid", rewrite: bool = False) -> None:
    settings = get_settings()
    original = question
    engine, _ = create_engine_and_sessionmaker(settings.database_url)
    plan = None
    try:
        if rewrite:
            planner = QueryPlanner(
                GeminiClient(settings.google_api_key), settings.google_rewrite_model
            )
            plan = await planner.plan(engine, question, [])
            print(f"Search plan: {plan.model_dump_json()}")
            question = plan.query
        if mode == "keyword":
            hits = await retrieve_keywords(
                engine, question, original=original, plan=plan
            )
        elif mode == "semantic":
            hits = await retrieve_semantic(engine, E5Encoder(), question)
        else:
            hits = await retrieve(
                engine, E5Encoder(), question, original=original, plan=plan
            )
    finally:
        await engine.dispose()

    if not hits:
        print("No matching chunks found.")
    for rank, hit in enumerate(hits, 1):
        location = f"page {hit.page}" if hit.page else hit.heading or ""
        if isinstance(hit, HybridHit):
            score = (
                f"RRF {hit.rrf:.6f} | semantic #{hit.semantic_position or '-'} "
                f"| keyword #{hit.keyword_position or '-'}"
            )
            if hit.definition:
                score += " | exact definition"
        elif isinstance(hit, KeywordHit):
            score = f"keyword rank {hit.rank:.4f}"
        else:
            score = f"similarity {hit.similarity:.4f}"
        print(
            f"\n{rank}. {hit.file_name} | {location} | chunk {hit.chunk_index} "
            f"| {score}"
        )
        print(hit.content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Find the five closest P-Pay passages."
    )
    parser.add_argument("question", help="Question to search for, in quotes")
    parser.add_argument(
        "--rewrite",
        "--plan",
        action="store_true",
        help="Use Gemini to rewrite the query before searching",
    )
    parser.add_argument(
        "--mode", choices=("hybrid", "semantic", "keyword"), default="hybrid"
    )
    args = parser.parse_args()
    if not args.question.strip():
        parser.error("Enter a nonempty question")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        asyncio.run(run(args.question, args.mode, args.rewrite))
    except ValueError as exc:
        parser.error(str(exc))
    except (SQLAlchemyError, OSError):
        parser.exit(
            1, "Check the pgvector service, database settings and local model files.\n"
        )
