"""Extract citation-friendly sections and split only sections that exceed the budget."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO

from pypdf import PdfReader
from tokenizers import Tokenizer


@dataclass(frozen=True)
class Chunk:
    text: str
    source: dict[str, str | int]


def sections(data: bytes, suffix: str) -> Iterator[Chunk]:
    if suffix == ".pdf":
        for number, page in enumerate(PdfReader(BytesIO(data)).pages, 1):
            content = page.extract_text().strip()
            if not content:
                raise ValueError(
                    f"Page {number} has no extractable text. Check for scans."
                )
            yield Chunk(content, {"page": number})
    else:
        text = data.decode("utf-8-sig")
        for section in re.split(r"(?m)(?=^#{1,6}[ \t]+)", text):
            if section.strip():
                heading = section.splitlines()[0].lstrip("# ").strip()
                yield Chunk(section.strip(), {"heading": heading[:160]})


def split_section(section: Chunk, tokenizer: Tokenizer) -> Iterator[Chunk]:
    # Leave room for the E5 prefix, special tokens and re-tokenized boundaries.
    offsets = tokenizer.encode(section.text, add_special_tokens=False).offsets
    start = 0
    while start < len(offsets):
        end = min(start + 480, len(offsets))
        left = offsets[start][0] if start else 0
        right = offsets[end][0] if end < len(offsets) else len(section.text)
        # Prefer a line boundary near the end so examples stay readable.
        if end < len(offsets):
            for pos in range(end, start + 360, -1):
                if "\n" in section.text[offsets[pos - 1][1] : offsets[pos][0]]:
                    end, right = pos, offsets[pos][0]
                    break
        part = section.text[left:right].strip()
        if part:
            yield Chunk(part, section.source)
        if end == len(offsets):
            break
        start = end - 48
