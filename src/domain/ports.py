"""Interface giữa các module. Mỗi owner implement phía mình, phía còn lại chỉ phụ thuộc Protocol."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict

from src.domain.documents import (
    Chunk,
    Document,
    DocumentWriteResult,
    ParsedDocument,
    RetrievalMethod,
    RetrievedChunk,
    SearchFilter,
)


@runtime_checkable
class Parser(Protocol):
    """Owner: Ingestion. Đọc file gốc → text theo trang/mục, chuẩn hóa NFC."""

    formats: tuple[str, ...]

    def parse(self, path: Path, document: Document) -> ParsedDocument: ...


@runtime_checkable
class Chunker(Protocol):
    """Owner: Ingestion. Sinh chunk_id tất định: cùng input + config → cùng chunk_id."""

    name: str

    def config_hash(self) -> str: ...

    def chunk(self, parsed: ParsedDocument) -> list[Chunk]: ...


@runtime_checkable
class DocumentStore(Protocol):
    """Owner: Ingestion. Implement chính: PostgresDocumentStore (Supabase)."""

    def add(self, document: Document, chunks: list[Chunk]) -> bool: ...  # True nếu tạo bộ chunk

    def write(
        self, document: Document, chunks: list[Chunk], *, update_metadata: bool = False
    ) -> DocumentWriteResult: ...

    def get_document(self, doc_id: str) -> Document | None: ...

    def list_documents(self) -> list[Document]: ...

    def get_chunk(self, chunk_id: str) -> Chunk | None: ...

    def list_chunks(
        self, doc_id: str | None = None, *, chunk_config_hash: str | None = None
    ) -> list[Chunk]: ...

    def delete_doc(self, doc_id: str) -> None: ...


@runtime_checkable
class Embedder(Protocol):
    """Owner: Retrieval. Dùng chung cho indexing (ghi) và dense retrieval (đọc).

    Mỗi vector trả về phải có đúng `dim` chiều; implementation tự kiểm tra và raise
    `RetrievalError`, `VectorIndexer` không kiểm tra lại.
    """

    model_name: str
    dim: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


@runtime_checkable
class Indexer(Protocol):
    """Owner: Retrieval. Gọi sau khi Ingestion đã lưu chunk; upsert theo chunk_id."""

    def index(self, chunks: list[Chunk]) -> None: ...

    def delete_doc(self, doc_id: str) -> None: ...


@runtime_checkable
class Retriever(Protocol):
    """Owner: Retrieval. Trả tối đa top_k kết quả, rank 1..n, không trùng chunk_id."""

    method: RetrievalMethod

    def search(
        self, query: str, top_k: int = 5, filters: SearchFilter | None = None
    ) -> list[RetrievedChunk]: ...


class LLMResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


@runtime_checkable
class LLMClient(Protocol):
    """Owner: Generation. Provider cụ thể đặt trong src/generation/llm/."""

    model: str

    def complete(
        self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 1024
    ) -> LLMResponse: ...
