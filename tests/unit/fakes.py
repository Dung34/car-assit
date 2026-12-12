"""Test double dùng chung cho unit test retrieval và generation (không gọi API)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from src.core.errors import LLMError
from src.domain.documents import Chunk, RetrievedChunk
from src.domain.ports import LLMResponse
from src.retrieval.tokenize import tokenize

FIXTURE = Path(__file__).parents[1] / "fixtures" / "retrieval" / "chunks.jsonl"
CONTRACT = Path(__file__).parents[1] / "fixtures" / "contract"


def load_chunks() -> list[Chunk]:
    with FIXTURE.open(encoding="utf-8") as f:
        return [Chunk.model_validate(json.loads(line)) for line in f if line.strip()]


def write_snapshot(directory: Path, payload: bytes, snapshot_id: str = "snap-fixture-0001") -> Path:
    """Ghi chunks.jsonl + snapshot.json đúng định dạng `load_snapshot` đọc."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "chunks.jsonl").write_bytes(payload)
    meta = {
        "snapshot_id": snapshot_id,
        "chunks_file": "chunks.jsonl",
        "chunks_sha256": hashlib.sha256(payload).hexdigest(),
    }
    (directory / "snapshot.json").write_text(json.dumps(meta), encoding="utf-8")
    return directory


class FakeEmbedder:
    """Vector tất định kiểu bag-of-words: mỗi token cộng 1 vào ô hash(token) % dim.

    Text trùng nhiều token thì cosine cao, nên test xếp hạng đoán trước được.
    Ghi lại các lần gọi để kiểm tra chunk đã có embedding không bị embed lại.
    """

    def __init__(self, dim: int = 64, model_name: str = "fake/bow-64") -> None:
        self.dim = dim
        self.model_name = model_name
        self.calls: list[list[str]] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]

    def _vector(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for token in tokenize(text):
            v[int(hashlib.md5(token.encode()).hexdigest(), 16) % self.dim] += 1.0
        return v


def load_retrieved() -> list[RetrievedChunk]:
    """Context mẫu cho Generation: 3 chunk hybrid_rrf trong fixture contract."""
    data = json.loads((CONTRACT / "retrieved.json").read_text(encoding="utf-8"))
    return [RetrievedChunk.model_validate(r) for r in data]


def load_documents() -> dict[str, dict]:
    """doc_id → Document (JSON) của fixture contract, cùng dạng `Snapshot.documents`."""
    with (CONTRACT / "documents.jsonl").open(encoding="utf-8") as f:
        docs = [json.loads(line) for line in f if line.strip()]
    return {d["doc_id"]: d for d in docs}


class FakeLLM:
    """Implement `LLMClient`: trả text cho trước (hoặc raise `error`), ghi lại prompt đã nhận."""

    model = "fake/llm"

    def __init__(
        self, text: str = "Đèn vàng nghĩa là áp suất lốp thấp [1].", error: LLMError | None = None
    ) -> None:
        self.text = text
        self.error = error
        self.prompts: list[str] = []

    def complete(
        self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 1024
    ) -> LLMResponse:
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return LLMResponse(text=self.text, model="fake/llm-served", input_tokens=7, output_tokens=2)
