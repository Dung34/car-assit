"""Interface giữa các module. Mỗi owner implement phía mình, phía còn lại chỉ phụ thuộc Protocol."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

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
from src.domain.figures import Figure, Icon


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
        self,
        document: Document,
        chunks: list[Chunk],
        *,
        figures: Sequence[Figure] = (),
        icons: Sequence[Icon] = (),
        update_metadata: bool = False,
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

    def index(self, chunks: list[Chunk]) -> dict[str, int]: ...

    def delete_doc(self, doc_id: str) -> None: ...


@runtime_checkable
class Retriever(Protocol):
    """Owner: Retrieval. Trả tối đa top_k kết quả, rank 1..n, không trùng chunk_id."""

    method: RetrievalMethod

    def search(
        self, query: str, top_k: int = 5, filters: SearchFilter | None = None
    ) -> list[RetrievedChunk]: ...


@runtime_checkable
class Reranker(Protocol):
    """Owner: Retrieval. Chấm điểm liên quan của từng chunk với query; điểm càng cao càng liên quan.

    Trả đúng `len(chunks)` điểm theo thứ tự đầu vào; lỗi gọi dịch vụ → RetrievalError.
    """

    model: str

    def score(self, query: str, chunks: list[Chunk]) -> list[float]: ...


class LLMResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class ToolCall(BaseModel):
    """Một lời gọi tool LLM yêu cầu; `arguments` là chuỗi JSON chưa kiểm tra."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    arguments: str
    # Dữ liệu provider bắt gửi lại nguyên vẹn ở lượt sau (Gemini: thought_signature)
    extra_content: dict[str, Any] | None = None


class ChatTurn(BaseModel):
    """Một lượt chat có tool: hoặc `tool_calls`, hoặc `text` là câu trả lời cuối."""

    model_config = ConfigDict(frozen=True)

    text: str | None
    tool_calls: list[ToolCall]
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


@runtime_checkable
class ImageDescriber(Protocol):
    """Owner: Generation. Ingestion gọi qua đây để không import src/generation."""

    model: str

    def describe_image(
        self, prompt: str, png: bytes, schema: dict[str, Any], *, max_tokens: int = ...
    ) -> str: ...


@runtime_checkable
class LLMClient(Protocol):
    """Owner: Generation. Provider cụ thể đặt trong src/generation/llm/."""

    model: str

    def complete(
        self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 1024
    ) -> LLMResponse: ...
