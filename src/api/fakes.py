"""Service giả chạy trên fixture (tests/fixtures/contract) để E làm việc không chờ A/B/C.

Chỉ dùng khi USE_FAKES=1. Thay bằng implement thật trong deps.py khi A/B/C merge.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

from src.api.schemas import IngestMetadata, IngestResponse
from src.core.errors import UnsupportedFormat, ValidationFailed
from src.domain.citations import Answer, Citation, Usage
from src.domain.documents import (
    Chunk,
    Document,
    RetrievalMethod,
    RetrievedChunk,
    SearchFilter,
    SourceFormat,
)

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "contract"
FAKE_CONFIG_HASH = "00000000"
RRF_K = 60


def _read_jsonl(name: str) -> list[dict]:
    lines = (FIXTURE_DIR / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


# Từ chức năng tiếng Việt, bỏ đi để không "khớp" giả theo từ phổ biến.
STOPWORDS = frozenset(
    "là gì của và có được bao nhiêu nào thế làm sao cho các một những khi này đó "
    "ở trong với để hay hoặc bị như thì mà đã sẽ cần xin hỏi cách xe trường hợp".split()
)
MIN_DENSE_SCORE = 0.05


def _tokens(text: str) -> list[str]:
    words = re.findall(r"\w+", unicodedata.normalize("NFC", text).lower())
    return [w for w in words if w not in STOPWORDS]


class FakeDocumentStore:
    """DocumentStore trong RAM, nạp sẵn từ fixture."""

    def __init__(self) -> None:
        self._docs: dict[str, Document] = {}
        self._chunks: dict[str, Chunk] = {}
        for d in _read_jsonl("documents.jsonl"):
            self._docs[d["doc_id"]] = Document.model_validate(d)
        for c in _read_jsonl("chunks.jsonl"):
            self._chunks[c["chunk_id"]] = Chunk.model_validate(c)

    def add(self, document: Document, chunks: list[Chunk]) -> bool:
        if any(d.checksum_sha256 == document.checksum_sha256 for d in self._docs.values()):
            return False
        self._docs[document.doc_id] = document
        self._chunks.update({c.chunk_id: c for c in chunks})
        return True

    def get_document(self, doc_id: str) -> Document | None:
        return self._docs.get(doc_id)

    def list_documents(self) -> list[Document]:
        return sorted(self._docs.values(), key=lambda d: d.doc_id)

    def get_chunk(self, chunk_id: str) -> Chunk | None:
        return self._chunks.get(chunk_id)

    def list_chunks(self, doc_id: str | None = None) -> list[Chunk]:
        chunks = [c for c in self._chunks.values() if doc_id in (None, c.doc_id)]
        return sorted(chunks, key=lambda c: c.chunk_id)

    def delete_doc(self, doc_id: str) -> None:
        self._docs.pop(doc_id, None)
        for cid in [c for c, ch in self._chunks.items() if ch.doc_id == doc_id]:
            del self._chunks[cid]


class FakeRetriever:
    """Xếp hạng giả: bm25 = trùng từ, dense = Jaccard 3-gram ký tự, hybrid_rrf = RRF của hai."""

    def __init__(self, store: FakeDocumentStore, method: RetrievalMethod) -> None:
        self.store = store
        self.method: RetrievalMethod = method

    def _scored(self, query: str, method: RetrievalMethod, filters: SearchFilter | None):
        chunks = self.store.list_chunks()
        if filters:
            if filters.doc_ids:
                chunks = [c for c in chunks if c.doc_id in filters.doc_ids]
            if filters.model:
                chunks = [c for c in chunks if c.model in (None, filters.model)]
            if filters.model_year is not None:
                chunks = [c for c in chunks if c.model_year in (None, filters.model_year)]
        q_tokens = set(_tokens(query))
        q_bigrams = _word_ngrams(query, 2)
        scored = []
        for c in chunks:
            c_tokens = set(_tokens(c.text))
            c_bigrams = _word_ngrams(c.text, 2)
            shared_tokens = q_tokens & c_tokens
            shared_bigrams = q_bigrams & c_bigrams
            query_weight = len(q_tokens) + 2 * len(q_bigrams)
            matched_query_weight = len(shared_tokens) + 2 * len(shared_bigrams)
            # Require enough of the question's distinctive words/phrases to match.
            if query_weight and matched_query_weight / query_weight < 0.5:
                continue
            if method == "bm25":
                score = float(len(shared_tokens) + 2 * len(shared_bigrams))
            else:
                score = _weighted_jaccard(q_tokens, q_bigrams, c_tokens, c_bigrams)
            scored.append((score, c))
        # BM25 giả: phải khớp ít nhất 40% từ khóa của câu hỏi (tối thiểu 1, và 2 nếu câu có >=3 từ)
        need = max(2 if len(q_tokens) >= 3 else 1, round(0.4 * len(q_tokens)))
        floor = MIN_DENSE_SCORE if method == "dense" else float(need)
        scored = [s for s in scored if s[0] >= floor]
        scored.sort(key=lambda s: (-s[0], s[1].chunk_id))
        return scored

    def search(
        self, query: str, top_k: int = 5, filters: SearchFilter | None = None
    ) -> list[RetrievedChunk]:
        if self.method == "hybrid_rrf":
            fused: dict[str, float] = {}
            by_id: dict[str, Chunk] = {}
            for m in ("bm25", "dense"):
                for rank, (_, c) in enumerate(self._scored(query, m, filters), start=1):
                    fused[c.chunk_id] = fused.get(c.chunk_id, 0.0) + 1 / (RRF_K + rank)
                    by_id[c.chunk_id] = c
            ranked = sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))
            pairs = [(score, by_id[cid]) for cid, score in ranked]
        else:
            pairs = self._scored(query, self.method, filters)
        return [
            RetrievedChunk(chunk=c, rank=i, score=round(s, 4), method=self.method)
            for i, (s, c) in enumerate(pairs[:top_k], start=1)
        ]


def _word_ngrams(text: str, size: int) -> set[tuple[str, ...]]:
    tokens = _tokens(text)
    return {tuple(tokens[i : i + size]) for i in range(len(tokens) - size + 1)}


def _weighted_jaccard(
    left_tokens: set[str],
    left_bigrams: set[tuple[str, ...]],
    right_tokens: set[str],
    right_bigrams: set[tuple[str, ...]],
) -> float:
    shared = len(left_tokens & right_tokens) + 2 * len(left_bigrams & right_bigrams)
    total = len(left_tokens | right_tokens) + 2 * len(left_bigrams | right_bigrams)
    return shared / total if total else 0.0


class FakeGenerator:
    """Trả lời giả: ghép chunk top đầu, abstain khi không có context."""

    prompt_version = "answer.v2"
    model = "fake-llm"

    def __init__(self, store: FakeDocumentStore) -> None:
        self.store = store

    def generate(self, question: str, context: list[RetrievedChunk]) -> Answer:
        start = time.perf_counter()
        context = context[:5]
        if not context:
            return self._build(
                question,
                "ABSTAIN: Không tìm thấy bằng chứng trong tài liệu hiện có.",
                "abstain",
                [],
                context,
                start,
            )
        citations = []
        for n, r in enumerate(context[:1], start=1):
            doc = self.store.get_document(r.chunk.doc_id)
            citations.append(
                Citation(
                    marker=n,
                    chunk_id=r.chunk.chunk_id,
                    doc_id=r.chunk.doc_id,
                    title=doc.title if doc else r.chunk.doc_id,
                    page_start=r.chunk.page_start,
                    page_end=r.chunk.page_end,
                    section_path=r.chunk.section_path,
                    quote=r.chunk.text[:300],
                    source_uri=doc.source_uri if doc else "",
                )
            )
        text = " ".join(f"{c.quote} [{c.marker}]" for c in citations)
        return self._build(question, text, "answer", citations, context, start)

    def _build(self, question, text, behavior, citations, context, start) -> Answer:
        return Answer(
            question=question,
            answer=text,
            behavior=behavior,
            citations=citations,
            context=context,
            llm_model=self.model,
            prompt_version=self.prompt_version,
            usage=Usage(),
            latency_ms=int((time.perf_counter() - start) * 1000),
        )


class FakeIngestService:
    """Ingest giả: Markdown tách theo heading; PDF chỉ tạo 1 chunk giữ chỗ."""

    def __init__(self, store: FakeDocumentStore) -> None:
        self.store = store

    def ingest(self, filename: str, content: bytes, meta: IngestMetadata) -> IngestResponse:
        suffix = Path(filename).suffix.lower()
        if suffix not in (".pdf", ".md"):
            raise UnsupportedFormat("Chỉ hỗ trợ .pdf và .md")
        if not content:
            raise ValidationFailed("File rỗng")
        sha = hashlib.sha256(content).hexdigest()
        doc_id = f"upload-{sha[:12]}"
        document = Document(
            doc_id=doc_id,
            title=meta.title or Path(filename).stem,
            source_uri=f"upload://{filename}",
            format=SourceFormat.PDF if suffix == ".pdf" else SourceFormat.MARKDOWN,
            doc_type=meta.doc_type,
            model=meta.model,
            model_year=meta.model_year,
            language=meta.language,
            effective_date=meta.effective_date,
            checksum_sha256=sha,
            retrieved_at=datetime.now(UTC),
        )
        warnings: list[str] = []
        if suffix == ".pdf":
            warnings.append("Ingest giả: chưa đọc nội dung PDF (chờ module Ingestion).")
            sections = [(None, ["(pdf)"], "Nội dung PDF giữ chỗ")]
        else:
            text = unicodedata.normalize("NFC", content.decode("utf-8", errors="replace"))
            sections = [(None, [h], body) for h, body in _split_markdown(text)]
        chunks = [
            Chunk(
                chunk_id=f"{doc_id}#{FAKE_CONFIG_HASH}#{i:05d}",
                doc_id=doc_id,
                seq=i,
                text=body,
                page_start=1 if suffix == ".pdf" else None,
                page_end=1 if suffix == ".pdf" else None,
                section_path=path,
                chunker="fake",
                chunk_config_hash=FAKE_CONFIG_HASH,
                doc_type=meta.doc_type,
                model=meta.model,
                model_year=meta.model_year,
                language=meta.language,
            )
            for i, (_, path, body) in enumerate(sections)
            if body.strip()
        ]
        if not chunks:
            raise ValidationFailed("Không trích được nội dung từ file")
        added = self.store.add(document, chunks)
        return IngestResponse(
            doc_id=doc_id,
            status="indexed" if added else "duplicate",
            num_pages=1 if suffix == ".pdf" else len(chunks),
            num_chunks=len(chunks) if added else 0,
            warnings=warnings,
        )


def _split_markdown(text: str) -> list[tuple[str, str]]:
    parts: list[tuple[str, list[str]]] = [("Mở đầu", [])]
    for line in text.splitlines():
        m = re.match(r"^#\s+(.+)", line)
        if m:
            parts.append((m.group(1).strip(), []))
        else:
            parts[-1][1].append(line)
    return [(h, "\n".join(lines).strip()) for h, lines in parts if "".join(lines).strip()]
