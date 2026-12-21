"""CPU-only inference using the official E5 ONNX export."""

import hashlib
from pathlib import Path

import httpx
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

MODEL = "intfloat/multilingual-e5-small"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
CACHE = Path(__file__).resolve().parents[2] / ".models" / REVISION


def model_file(name: str, checksum: str) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    target = CACHE / Path(name).name
    if not target.exists():
        url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}"
        partial = target.with_suffix(".download")
        with httpx.stream("GET", url, follow_redirects=True, timeout=120) as response:
            response.raise_for_status()
            with partial.open("wb") as stream:
                for block in response.iter_bytes():
                    stream.write(block)
        verify_file(partial, checksum)
        partial.replace(target)
    else:
        verify_file(target, checksum)
    return target


def verify_file(path: Path, checksum: str) -> None:
    with path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != checksum:
            raise ValueError(
                f"Invalid model file checksum for {path}. Clear it and retry."
            )


class E5Encoder:
    def __init__(self) -> None:
        tokenizer = model_file(
            "tokenizer.json",
            "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
        )
        model = model_file(
            "onnx/model.onnx",
            "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
        )
        self.tokenizer = Tokenizer.from_file(str(tokenizer))
        self.session = ort.InferenceSession(
            str(model), providers=["CPUExecutionProvider"]
        )

    def encode(self, texts: list[str]) -> list[list[float]]:
        """Encode document passages for ingestion."""
        return self._encode(texts, "passage: ")

    def encode_query(self, question: str) -> list[float]:
        question = question.strip()
        if not question:
            raise ValueError("Enter a nonempty question")
        return self._encode([question], "query: ")[0]

    def _encode(self, texts: list[str], prefix: str) -> list[list[float]]:
        vectors = []
        for start in range(0, len(texts), 8):
            batch = self.tokenizer.encode_batch(
                [prefix + t for t in texts[start : start + 8]]
            )
            width = max(len(item.ids) for item in batch)
            if width > 512:
                raise ValueError("E5 input including its prefix exceeds 512 tokens")
            for item in batch:
                item.pad(width, pad_id=1, pad_token="<pad>")
            ids = np.array([item.ids for item in batch], dtype=np.int64)
            mask = np.array([item.attention_mask for item in batch], dtype=np.int64)
            hidden = self.session.run(
                None,
                {
                    "input_ids": ids,
                    "attention_mask": mask,
                    "token_type_ids": np.zeros_like(ids),
                },
            )[0]
            # Average real token states, ignoring padding, then normalize for cosine search.
            pooled = (hidden * mask[..., None]).sum(axis=1) / mask.sum(
                axis=1, keepdims=True
            )
            norms = np.linalg.norm(pooled, axis=1, keepdims=True)
            if not np.isfinite(norms).all() or (norms == 0).any():
                raise ValueError("Invalid embedding")
            vectors.extend((pooled / norms).tolist())
        return vectors
