# Lộ trình đơn giản hoá luồng Ingestion → Retrieval

**Trạng thái:** đề xuất, chờ team chốt Phase 3 · **Phạm vi:** toàn repo · **Nhánh gợi ý:** `refactor/simplify-flow-<phase>`

Tài liệu này chia việc dọn luồng ingestion → retrieval thành 6 phase. Mỗi phase là **một PR merge độc lập**, đi từ rủi ro thấp đến cao. Đánh dấu checklist ngay trong PR của phase đó.

## Vì sao cần làm

Review luồng hiện tại (tuần 1) thấy kiến trúc lõi ổn (ports, `IngestionPipeline`, parser/chunker, các retriever), nhưng chỗ nối hai module bị rối:

- **Hai nguồn chunk:** BM25 đọc `processed/chunks.jsonl`, `build_index` đọc bảng `chunks` trong DB → phải có bước đối chiếu chéo trong [`factory.py`](../src/retrieval/factory.py).
- **Hai backend vector:** file `.npz` và pgvector, sinh ra Protocol `VectorStore` 7 method, trong đó có method rỗng (`PgVectorStore.update_chunks`).
- **`load_retrievers` có side effect:** tên là load nhưng có thể gọi API embed và ghi DB, trùng việc với `build_index`.
- **API viết sẵn chưa ai dùng:** nhiều method chỉ test gọi (`DocumentStore.add/get_document/get_chunk/list_documents/delete_doc`, Protocol `Indexer`, `BM25Index.index/delete_doc`).
- **Lặp lại:** config chunker parse ở 2 script, map suffix ↔ format ở 3 nơi, cùng một kiểm tra chạy ở 2–3 tầng.

Quy tắc để không tái phát: [`CLAUDE.md`](../CLAUDE.md).

## Luồng đích

```text
ingest ──► Postgres (documents, chunks) ──► export ──► processed/ (chunks.jsonl + snapshot.json)
                                                            │  nguồn chunk DUY NHẤT cho retrieval
build_index ──► đọc snapshot ──► embed chunk còn thiếu ──► pgvector (chunk_embeddings)
load_retrievers (chỉ đọc) ──► BM25 từ snapshot · dense từ pgvector
                          └► thiếu vector → lỗi "chạy build_index" · dư vector → lỗi "export lại"
```

## Tổng quan tiến độ

| Phase | Nội dung | Rủi ro | Owner chính | Trạng thái |
|---|---|---|---|---|
| 0 | Lưới an toàn: baseline + smoke test | Thấp | Cả team | ☐ |
| 1 | Dọn nhỏ, không đổi hành vi | Thấp | Ingestion | ☐ |
| 2 | Thống nhất cách đọc config | Thấp–TB | Ingestion | ☐ |
| 3 | Luồng một chiều, một backend vector | **Cao — cần team chốt** | Retrieval | ☐ |
| 4 | Bỏ API viết sẵn (YAGNI) | TB | Ingestion + Retrieval | ☐ |
| 5 | Sắp lại module, bỏ kiểm tra trùng | Thấp | Cả team | ☐ |

**Điều kiện chung cho mọi phase** (Definition of Done):

- [ ] `ruff check .` sạch
- [ ] `python -m pytest tests/unit -q` pass
- [ ] Integration test pass trên **Postgres local** (`docker compose up -d`; không trỏ `TEST_DATABASE_URL` vào Supabase pooler — xem [QUICKSTART](QUICKSTART.md))
- [ ] Smoke test của Phase 0 pass: `python -m pytest tests -q -m smoke` (cần `TEST_DATABASE_URL` như trên — xem [INGESTION](INGESTION.md))
- [ ] Docs liên quan (`INGESTION.md`, `RETRIEVAL.md`, `QUICKSTART.md`, `README.md`) khớp với code
- [ ] Đã chạy `/simplify` trên diff

---

## Phase 0 — Lưới an toàn

**Mục tiêu:** có thước đo để biết các phase sau không làm hỏng gì.

- [ ] Chạy unit test, ghi lại số test pass/fail hiện tại vào mô tả PR
- [ ] Chạy integration test trên Postgres local, ghi lại kết quả
- [x] Thêm smoke test end-to-end (đánh dấu `integration`): ingest file mẫu → `export_snapshot` → `load_snapshot` → `load_retrievers(methods=["bm25"])` → search trả đúng chunk mong đợi — [`tests/integration/test_smoke_ingest_retrieval.py`](../tests/integration/test_smoke_ingest_retrieval.py)
- [x] Thêm smoke test không cần DB: `load_snapshot` trên fixture → BM25 search → kiểm tra rank đầu — [`tests/unit/test_smoke_snapshot_bm25.py`](../tests/unit/test_smoke_snapshot_bm25.py)

**Xong khi:** smoke test chạy được trên `main` hiện tại, không sửa code production.

---

## Phase 1 — Dọn nhỏ, không đổi hành vi

**Mục tiêu:** bỏ phần lặp và đặt lại chỗ cho đúng, không thay đổi output.

- [x] [`export.py`](../src/ingestion/export.py): tính `chunks_sha256` một lần; bỏ key trùng (đã có trong `**identity`)
- [x] [`export.py`](../src/ingestion/export.py): bỏ lọc lại chunk theo config hash (`read_snapshot` đã lọc)
- [x] Map suffix ↔ format chỉ ở `validate.SUPPORTED_SUFFIXES`; [`scripts/ingest.py`](../scripts/ingest.py) và [`paths.py`](../scripts/scape/common/paths.py) import từ đó
- [x] Chuyển khai báo bảng `chunk_embeddings` từ [`vector_store.py`](../src/indexing/vector_store.py) sang [`storage/models.py`](../src/storage/models.py)
- [x] Model / số chiều / base URL embedding mặc định chỉ khai báo trong `Settings`; bỏ `DEFAULT_MODEL`, `DEFAULT_DIM`, `OPENROUTER_BASE_URL` trùng trong [`embedder.py`](../src/retrieval/embedder.py) (migration `0002` giữ hằng riêng — migration phải bất biến)
- [x] `DocumentWriteResult` trả `status` (`stored` / `duplicate` / `rechunked` / `metadata_updated`) thay cho 3 boolean; [`pipeline.py`](../src/ingestion/pipeline.py) dùng thẳng
- [x] Sửa docstring lỗi thời trong [`ingestion_v2_sections.py`](../migrations/versions/ingestion_v2_sections.py) (không còn cần merge revision)

**Xong khi:** `snapshot_id` export trên cùng dữ liệu **giống hệt** trước khi sửa (so sánh `snapshot.json`).

---

## Phase 2 — Thống nhất cách đọc config

**Mục tiêu:** mọi script đọc env + YAML qua `src/core/config.py`.

- [ ] Thêm `IngestionConfig` (chunker, chunk_size, chunk_overlap) và `load_ingestion_config()` vào [`core/config.py`](../src/core/config.py), cạnh `RetrievalConfig`
- [ ] Thêm `make_chunker(config)` — nơi duy nhất tạo `FixedSizeChunker` từ config
- [ ] [`scripts/ingest.py`](../scripts/ingest.py): dùng `get_settings()`; bỏ `dotenv_values`, `_app_path`, `APP_DIR`
- [ ] [`scripts/build_index.py`](../scripts/build_index.py): bỏ hàm `chunk_config_hash` tự viết, dùng `make_chunker`
- [ ] Gom thông báo lỗi `SQLAlchemyError` (đang copy ở `ingest`, `build_index`, `ask`, `run_retrieval`) về một helper
- [ ] Unit test cho `load_ingestion_config` (thiếu mục, giá trị sai, chunker khác `fixed`)

**⚠️ Đổi hành vi:** đường dẫn tương đối resolve theo **CWD** thay vì thư mục app. Docs đã yêu cầu chạy từ thư mục gốc repo; báo team trong PR.

**Xong khi:** `scripts.ingest` và `scripts.build_index` cho cùng `chunk_config_hash` với cùng file config; không còn `yaml.safe_load` trong `scripts/`.

---

## Phase 3 — Luồng một chiều, một backend vector

**Mục tiêu:** retrieval chỉ có một nguồn chunk (snapshot) và một nơi lưu vector (pgvector); load không có side effect.

**Cần chốt trong buổi sync trước khi bắt đầu:**

- [ ] Team đồng ý bỏ backend file `.npz` (dense luôn cần `DATABASE_URL`; vốn đã cần API key để embed query nên file store không thực sự offline)
- [ ] Owner Generation/API xác nhận không dùng `vector_store="file"`

**Checklist:**

- [ ] [`build_index.py`](../scripts/build_index.py): embed chunk của **snapshot** (`load_snapshot`), không dùng `list_chunks` từ DB
- [ ] [`factory.py`](../src/retrieval/factory.py): `load_retrievers` chỉ đọc — kiểm tra độ phủ vector, thiếu → `RetrievalError("chạy build_index")`, dư → `RetrievalError("export lại snapshot")`; bỏ gọi `VectorIndexer` khi load
- [ ] Kiểm tra độ phủ vector chỉ chạy khi `methods` có `dense`/`hybrid_rrf`; `load_retrievers(methods=["bm25"])` vẫn không cần DB (smoke test Phase 0 dựa vào điều này)
- [ ] Bỏ tham số `vector_store`, `embeddings_cache` khỏi `load_retrievers`; bỏ flag `--vector-store`, `--embeddings-cache` khỏi [`ask.py`](../scripts/ask.py), [`run_retrieval.py`](../scripts/run_retrieval.py)
- [ ] [`vector_store.py`](../src/indexing/vector_store.py): bỏ Protocol `VectorStore`, `InMemoryVectorStore`, các method `retain`, `update_chunks`, `save`, `load`
- [ ] [`vector.py`](../src/indexing/vector.py): `VectorIndexer` bỏ nhánh `changed_meta` (pgvector đọc metadata thẳng từ bảng `chunks`)
- [ ] `DenseRetriever` nhận `PgVectorStore`; unit test dùng fake trong [`tests/unit/fakes.py`](../tests/unit/fakes.py)
- [ ] Cập nhật test: `test_vector_store`, `test_vector_index`, `test_dense_retriever`, `test_hybrid`, `test_runfile`, `integration/test_pg_vector_store`, `integration/test_openrouter_embedder`
- [ ] Cập nhật [`RETRIEVAL.md`](RETRIEVAL.md) và [`QUICKSTART.md`](QUICKSTART.md): thứ tự bắt buộc `ingest → build_index → ask/run_retrieval`
- [ ] Viết ADR ngắn trong [`docs/adr/`](adr) ghi lý do bỏ file store

**Xong khi:** `scripts.ask` chạy hai lần liên tiếp không gọi API embed cho chunk (chỉ embed query); `load_retrievers` không ghi DB; bớt khoảng 150–200 dòng.

---

## Phase 4 — Bỏ API viết sẵn (YAGNI)

**Mục tiêu:** Protocol chỉ chứa method có code production gọi.

**Trước khi xoá:**

- [ ] Đối chiếu [`SPEC.md`](../SPEC.md) và kế hoạch API/UI tuần tới: có cần xoá tài liệu (`delete_doc`) hay lấy chunk theo ID (`get_chunk`) không? Cần thì **giữ và ghi lý do** trong docstring

**Checklist:**

- [ ] Thu gọn Protocol `DocumentStore` trong [`ports.py`](../src/domain/ports.py) còn `write`, `list_chunks`, `read_snapshot`
- [ ] Bỏ `PostgresDocumentStore.add`, `get_document`, `get_chunk`, `list_documents`, `delete_doc` nếu không thuộc diện giữ
- [ ] Bỏ Protocol `Indexer`; bỏ `BM25Index.index()` và `delete_doc()` (production chỉ dùng `rebuild()`)
- [ ] Integration test assert qua `read_snapshot` thay cho `get_document` / `list_documents`
- [ ] Giữ `BM25Index.idf()` (dùng trong [`inspect_tokens.py`](../scripts/inspect_tokens.py))

**Xong khi:** `grep` mỗi method public trong `src/` đều thấy ít nhất một chỗ gọi ngoài `tests/`.

---

## Phase 5 — Sắp lại module, bỏ kiểm tra trùng

**Mục tiêu:** mỗi module một việc, mỗi kiểm tra một chỗ.

- [ ] Chuyển `Snapshot`, `load_snapshot`, `load_chunks` từ [`runfile.py`](../src/retrieval/runfile.py) sang `src/ingestion/snapshot.py` (đọc cạnh ghi); `runfile.py` chỉ còn chạy câu hỏi và ghi run file
- [ ] Cập nhật import `load_snapshot` trong smoke test Phase 0 (`tests/unit/test_smoke_snapshot_bm25.py`, `tests/integration/test_smoke_ingest_retrieval.py`) và `tests/unit/test_runfile.py`
- [ ] Kiểm tra "metadata chunk khớp document": giữ ở store (biên ghi DB), bỏ ở [`export.py`](../src/ingestion/export.py)
- [ ] Kiểm tra số chiều vector: giữ ở embedder, bỏ ở `PgVectorStore.add` (khớp docstring của `Embedder` trong `ports.py`)
- [ ] Thống nhất ngôn ngữ comment / thông báo lỗi sang tiếng Việt
- [ ] Rà lại `README.md` mục cấu trúc thư mục

**Xong khi:** không còn import chéo `retrieval → runfile` chỉ để lấy `Snapshot`.

---

## Không đụng tới

Các phần dưới đây phức tạp nhưng có lý do, chỉ đổi tên biến nếu cần cho dễ đọc:

- Markdown parser (stack heading, `section_id` chống trùng)
- Advisory lock + `SELECT … FOR UPDATE` trong `PostgresDocumentStore.write`
- Ghi file atomic khi export / fetch / ghi run file
- `snapshot_id` tất định (để tái lập eval)
- Validation nguồn: checksum, NUL, NFC, đánh số trang PDF
