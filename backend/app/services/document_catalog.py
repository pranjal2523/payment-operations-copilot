"""REQ-031: extract a searchable outline without a model or vector writes."""

import re
from collections import Counter

from app.services.document_chunks import Chunk


def build_catalog(name: str, chunks: list[Chunk]) -> dict:
    # Merge overlapping windows by PDF page. Each Markdown heading starts a section.
    sections = []
    words = Counter()
    for index, chunk in enumerate(chunks):
        words.update(re.findall(r"[^\W\d_]{4,}", chunk.text.casefold()))
        page = chunk.source.get("page")
        if page and sections and sections[-1]["page"] == page:
            continue
        lines = [line.strip() for line in chunk.text.splitlines() if line.strip()]
        if (
            chunk.source.get("heading")
            and not chunk.text.startswith("#")
            and sections
            and sections[-1]["label"] == chunk.source["heading"]
        ):
            continue
        sections.append(
            {
                "start": index,
                "page": page,
                "label": chunk.source.get("heading") or " ".join(lines[:3])[:150],
            }
        )
    # Remove repeated running headers from section labels, keeping the title.
    title = re.sub(r"[-_]+", " ", name.rsplit(".", 1)[0])
    header = chunks[0].text.splitlines()[0].strip()
    if len(sections) > 1 and all(
        s["page"] and s["label"].startswith(header + " ") for s in sections
    ):
        for section in sections:
            section["label"] = section["label"][len(header) + 1 :]
    for word in [
        "that",
        "this",
        "from",
        "with",
        "have",
        "only",
        "when",
        "will",
        "your",
        "into",
        "than",
        "then",
        "they",
        "their",
    ]:
        words.pop(word, None)
    return {
        "version": 1,
        "title": title,
        "summary": " ".join(chunks[0].text.split())[:180],
        "topics": [w for w, _ in words.most_common(8)],
        "sections": sections,
    }
