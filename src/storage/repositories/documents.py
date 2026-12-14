"""Transactional PostgreSQL document/chunk-set storage (contract v2)."""

import hashlib
import json
from collections.abc import Sequence

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from src.domain.documents import Chunk, Document, DocumentWriteResult
from src.domain.errors import DocumentConflictError, MetadataConflictError
from src.domain.figures import Figure, Icon
from src.storage.models import chunk_sets, documents
from src.storage.models import chunks as chunks_table
from src.storage.models import figures as figures_table
from src.storage.models import icons as icons_table
from src.storage.tool_models import CURRENT_SET

CHUNK_METADATA = ("doc_type", "model", "model_year", "language")
# Cột của hợp đồng Document; cột quản lý phiên bản (migration 0016) không thuộc Document
DOCUMENT_COLUMNS = [documents.c[field] for field in Document.model_fields]
CHUNK_COLUMNS = [chunks_table.c[field] for field in Chunk.model_fields]
MUTABLE_METADATA = tuple(
    field
    for field in Document.model_fields
    if field not in {"doc_id", "checksum_sha256", "format", "retrieved_at"}
)


class PostgresDocumentStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    def add(self, document: Document, chunks: list[Chunk]) -> bool:
        return self.write(document, chunks).status in ("stored", "rechunked")

    def write(
        self,
        document: Document,
        chunks: list[Chunk],
        *,
        figures: Sequence[Figure] = (),
        icons: Sequence[Icon] = (),
        update_metadata: bool = False,
    ) -> DocumentWriteResult:
        """Ghi phiên bản và bộ chunk; không bao giờ xóa bộ chunk cũ (docs/DATA.md mục 5).

        Output giống bộ đang phục vụ của config → duplicate. Lần đầu của config → bộ có
        set_key = config (chunk_id không đổi). Output khác → bộ mới, set_key từ nội dung;
        bộ cũ cùng embedding giữ nguyên để snapshot cũ vẫn dùng được.
        """
        self._validate_chunks(document, chunks)
        try:
            with self.sessions.begin() as session:
                # Serialize before INSERT: concurrent inserts may otherwise conflict on
                # the non-arbiter doc_id PK even with ON CONFLICT(checksum) DO NOTHING.
                lock_key = int.from_bytes(bytes.fromhex(document.checksum_sha256)[:8], signed=True)
                session.execute(select(func.pg_advisory_xact_lock(lock_key)))
                created = (
                    session.execute(
                        # Ingest CLI công bố ngay như trước; upload qua admin mới tạo draft
                        insert(documents)
                        .values(**document.model_dump(), status="approved")
                        .on_conflict_do_nothing(index_elements=[documents.c.checksum_sha256])
                        .returning(documents.c.doc_id)
                    ).scalar_one_or_none()
                    is not None
                )
                # Serializes all writes/configs for the same source, including metadata edits.
                row = (
                    session.execute(
                        select(*DOCUMENT_COLUMNS)
                        .where(documents.c.checksum_sha256 == document.checksum_sha256)
                        .with_for_update()
                    )
                    .mappings()
                    .one()
                )
                stored = Document.model_validate(dict(row))
                identity_changes = {
                    field: {"stored": getattr(stored, field), "incoming": getattr(document, field)}
                    for field in ("doc_id", "format")
                    if getattr(stored, field) != getattr(document, field)
                }
                if identity_changes:
                    raise MetadataConflictError(stored.doc_id, identity_changes, identity=True)
                changes = {
                    field: {"stored": getattr(stored, field), "incoming": getattr(document, field)}
                    for field in MUTABLE_METADATA
                    if getattr(stored, field) != getattr(document, field)
                }
                if changes and not update_metadata:
                    raise MetadataConflictError(stored.doc_id, changes)
                if changes:
                    values = {field: getattr(document, field) for field in changes}
                    session.execute(
                        update(documents)
                        .where(documents.c.doc_id == stored.doc_id)
                        .values(**values)
                    )
                    session.execute(
                        update(chunks_table)
                        .where(chunks_table.c.doc_id == stored.doc_id)
                        .values(**{field: getattr(document, field) for field in CHUNK_METADATA})
                    )
                    stored = stored.model_copy(update=values)
                config = chunks[0].chunk_config_hash
                current = self._read_chunks(session, stored.doc_id, config)
                if current and _contents(current) == _contents(chunks):
                    served = current
                else:
                    set_key = _set_key(session, stored.doc_id, config, chunks)
                    served = [_in_set(chunk, set_key) for chunk in chunks]
                    _store_set(session, stored.doc_id, config, set_key, served)
                figures = [_figure_in_set(f, config, served[0].set_key) for f in figures]
                if figures:
                    self._upsert_figures(session, figures)
                if icons:
                    self._replace_icons(session, stored.doc_id, icons)
                if created:
                    status = "stored"
                elif served is not current:
                    status = "rechunked"
                elif changes:
                    status = "metadata_updated"
                else:
                    status = "duplicate"
                return DocumentWriteResult(
                    document=stored,
                    chunks=served,
                    status=status,
                    metadata_updated=bool(changes),
                )
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            if constraint == "documents_pkey":
                raise DocumentConflictError(
                    f"doc_id {document.doc_id!r} already has different content; "
                    "use a new version ID"
                ) from exc
            raise

    @staticmethod
    def _upsert_figures(session: Session, figures: Sequence[Figure]) -> None:
        """Ghi đè phần xử lý lại được, giữ `status` đã duyệt."""
        statement = insert(figures_table).values([f.model_dump(mode="json") for f in figures])
        updated = {
            column.name: statement.excluded[column.name]
            for column in figures_table.columns
            if column.name not in ("figure_id", "status")
        }
        session.execute(
            statement.on_conflict_do_update(
                index_elements=[figures_table.c.figure_id], set_=updated
            )
        )

    @staticmethod
    def _replace_icons(session: Session, doc_id: str, icons: Sequence[Icon]) -> None:
        """Từ điển icon sinh lại trọn vẹn mỗi lần ingest, không có trạng thái cần giữ."""
        session.execute(delete(icons_table).where(icons_table.c.doc_id == doc_id))
        session.execute(insert(icons_table), [icon.model_dump(mode="json") for icon in icons])

    def list_figures(self, doc_ids: Sequence[str]) -> list[Figure]:
        """Hình của các tài liệu, theo trang và thứ tự; dùng để trích dẫn hình theo số chú thích."""
        with self.sessions() as session:
            rows = session.execute(
                select(figures_table)
                .where(figures_table.c.doc_id.in_(list(doc_ids)))
                .order_by(figures_table.c.doc_id, figures_table.c.figure_id)
            ).mappings()
            return [Figure.model_validate(dict(row)) for row in rows]

    @staticmethod
    def _validate_chunks(document: Document, chunks: list[Chunk]) -> None:
        if not chunks:
            raise ValueError("Cannot store a document without chunks")
        if len({chunk.chunk_config_hash for chunk in chunks}) != 1:
            raise ValueError("Write one complete chunk config at a time")
        for chunk in chunks:
            if chunk.doc_id != document.doc_id:
                raise ValueError("Chunk doc_id does not match document")
            if "\x00" in chunk.text or any("\x00" in name for name in chunk.section_path):
                raise ValueError("Chunk contains uncleaned NUL")
            for field in CHUNK_METADATA:
                if getattr(chunk, field) != getattr(document, field):
                    raise ValueError(f"Chunk {field} does not match document")

    def get_document(self, doc_id: str) -> Document | None:
        with self.sessions() as session:
            row = (
                session.execute(select(*DOCUMENT_COLUMNS).where(documents.c.doc_id == doc_id))
                .mappings()
                .one_or_none()
            )
            return Document.model_validate(dict(row)) if row is not None else None

    def list_documents(self) -> list[Document]:
        with self.sessions() as session:
            rows = session.execute(
                select(*DOCUMENT_COLUMNS).order_by(documents.c.doc_id)
            ).mappings()
            return [Document.model_validate(dict(row)) for row in rows]

    def get_chunk(self, chunk_id: str) -> Chunk | None:
        with self.sessions() as session:
            row = (
                session.execute(select(*CHUNK_COLUMNS).where(chunks_table.c.chunk_id == chunk_id))
                .mappings()
                .one_or_none()
            )
            return Chunk.model_validate(dict(row)) if row is not None else None

    @staticmethod
    def _read_chunks(
        session: Session, doc_id: str | None = None, chunk_config_hash: str | None = None
    ) -> list[Chunk]:
        statement = select(*CHUNK_COLUMNS).where(CURRENT_SET)
        if doc_id is not None:
            statement = statement.where(chunks_table.c.doc_id == doc_id)
        if chunk_config_hash is not None:
            statement = statement.where(chunks_table.c.chunk_config_hash == chunk_config_hash)
        statement = statement.order_by(
            chunks_table.c.doc_id, chunks_table.c.chunk_config_hash, chunks_table.c.seq
        )
        return [Chunk.model_validate(dict(row)) for row in session.execute(statement).mappings()]

    def list_chunks(
        self, doc_id: str | None = None, *, chunk_config_hash: str | None = None
    ) -> list[Chunk]:
        with self.sessions() as session:
            return self._read_chunks(session, doc_id, chunk_config_hash)

    def delete_doc(self, doc_id: str) -> None:
        with self.sessions.begin() as session:
            session.execute(delete(documents).where(documents.c.doc_id == doc_id))


def _contents(chunks: Sequence[Chunk]) -> list[dict]:
    return [chunk.model_dump(exclude={"chunk_id", "set_key"}) for chunk in chunks]


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _set_key(session: Session, doc_id: str, config: str, chunks: list[Chunk]) -> str:
    """Bộ đầu tiên của config giữ set_key = config; bộ sau lấy 8 hex từ nội dung.

    Output trùng bộ đầu (quay lại bản cũ) thì dùng lại set_key = config.
    """
    has_sets = session.execute(
        select(chunk_sets.c.set_key)
        .where(chunk_sets.c.doc_id == doc_id, chunk_sets.c.chunk_config_hash == config)
        .limit(1)
    ).first()
    if has_sets is None:
        return config
    first = session.execute(
        select(*CHUNK_COLUMNS)
        .where(chunks_table.c.doc_id == doc_id, chunks_table.c.set_key == config)
        .order_by(chunks_table.c.seq)
    ).mappings()
    if _contents([Chunk.model_validate(dict(row)) for row in first]) == _contents(chunks):
        return config
    payload = json.dumps([config, _contents(chunks)], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:8]


def _in_set(chunk: Chunk, set_key: str) -> Chunk:
    return chunk.model_copy(
        update={"set_key": set_key, "chunk_id": f"{chunk.doc_id}#{set_key}#{chunk.seq:05d}"}
    )


def _figure_in_set(figure: Figure, config: str, set_key: str) -> Figure:
    if figure.chunk_id is None or set_key == config:
        return figure
    prefix = f"{figure.doc_id}#{config}#"
    return figure.model_copy(
        update={"chunk_id": figure.chunk_id.replace(prefix, f"{figure.doc_id}#{set_key}#", 1)}
    )


def _store_set(
    session: Session, doc_id: str, config: str, set_key: str, chunks: list[Chunk]
) -> None:
    """Thêm bộ mới, hoặc đưa bộ trùng nội dung đã có lên làm bộ hiện hành."""
    created = session.execute(
        insert(chunk_sets)
        .values(doc_id=doc_id, set_key=set_key, chunk_config_hash=config, num_chunks=len(chunks))
        .on_conflict_do_nothing()
        .returning(chunk_sets.c.set_key)
    ).scalar_one_or_none()
    if created is None:
        session.execute(
            update(chunk_sets)
            .where(chunk_sets.c.doc_id == doc_id, chunk_sets.c.set_key == set_key)
            .values(revision=func.nextval(func.pg_get_serial_sequence("chunk_sets", "revision")))
        )
        return
    session.execute(
        insert(chunks_table),
        [chunk.model_dump() | {"text_sha256": text_sha256(chunk.text)} for chunk in chunks],
    )
