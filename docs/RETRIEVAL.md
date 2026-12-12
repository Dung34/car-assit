# Retrieval

[README](../README.md) · [Quickstart](QUICKSTART.md) · [Data contract](DATA-CONTRACT.md)

Dành cho Generation, UI và API: gọi retrieval, đọc kết quả, giới hạn hiện tại. Cần đã tạo dữ liệu theo [Quickstart](QUICKSTART.md).

## Luồng dữ liệu

```text
scripts.ingest      → bảng documents, chunks + data/processed/ (chunks.jsonl, snapshot.json)
scripts.build_index → bảng chunk_embeddings (pgvector)
load_retrievers()   → BM25 dựng trong RAM từ chunks.jsonl; dense đọc pgvector; hybrid_rrf ghép hai bên
```

Retrieval luôn làm việc trên **một snapshot**: BM25 và dense dùng cùng bộ chunk trong `snapshot.json`. Ingest thêm tài liệu thì phải export lại snapshot (`scripts.ingest` tự export) rồi khởi tạo lại retriever.

## Gọi từ code

[`load_retrievers`](../src/retrieval/factory.py) dựng sẵn cả ba method theo `configs/base.yaml` và `.env`:

```python
from src.core.config import get_settings
from src.retrieval.factory import load_retrievers

with load_retrievers(get_settings()) as retrievers:
    results = retrievers["hybrid_rrf"].search("Áp suất lốp bao nhiêu kPa?", top_k=5)
```

- App chạy lâu (API): gọi `load_retrievers` một lần lúc khởi động, `retrievers.close()` lúc tắt; không dựng lại mỗi request.
- `retrievers.snapshot_id`, `retrievers.config.top_k`: ghi kèm câu trả lời/log để truy lại kết quả.
- Chỉ cần BM25 (không DB, không API key): `load_retrievers(settings, methods=["bm25"])`.
- Mọi lỗi API embedding/thiếu cấu hình là `RetrievalError` (`src.core.errors`).

Kiểm tra nhanh từ terminal: `python -m scripts.ask "câu hỏi" [--method bm25|dense|hybrid_rrf] [--top-k N]`.

## Kết quả: `RetrievedChunk`

Mỗi phần tử ([documents.py](../src/domain/documents.py)) gồm `rank` (1..n), `score`, `method` và `chunk`:

| Trường | Dùng để |
|---|---|
| `chunk.text` | Đưa vào prompt (đã chuẩn hóa NFC) |
| `chunk.doc_id`, `chunk.page_start`, `chunk.page_end` | Citation với PDF |
| `chunk.section_path` | Citation với Markdown (PDF thì rỗng) |
| `chunk.chunk_id` | Hiển thị raw chunk trên UI, debug |
| `chunk.doc_type`, `model`, `model_year`, `language` | Metadata tài liệu, hiển thị nguồn |

Cần lưu ý:

- **Số trang là thứ tự trang trong file PDF** (bắt đầu từ 1), không phải số in ở chân trang. Sách Theon lệch 6 trang; hiển thị citation theo số trang PDF để người dùng mở đúng chỗ.
- **`score` của `hybrid_rrf` là điểm RRF** (~0.016–0.033 với `rrf_k=60`), chỉ dùng để xếp hạng. Không dùng làm ngưỡng "đủ tin cậy để trả lời"; dense trả về cosine, BM25 trả điểm BM25, ba thang khác nhau.
- Dense (và vì thế hybrid) luôn trả đủ `top_k` nếu corpus đủ chunk, kể cả khi không chunk nào liên quan; BM25 chỉ trả chunk có từ khớp nên có thể ít hơn. Kết quả có chunk không có nghĩa là tài liệu có câu trả lời: quyết định `abstain` thuộc về Generation.

## Filter

```python
from src.domain.documents import SearchFilter

retrievers["hybrid_rrf"].search(q, top_k=5, filters=SearchFilter(doc_ids=["vinfast-theon-2021-manual-vi"]))
```

Tuần 1 chỉ có `doc_ids`. Các trường `doc_type`, `model`, `model_year`, `language` có trong model nhưng **bị bỏ qua** (chỉ log warning, kết quả như không lọc); đừng dựa vào chúng trên UI.

## Giới hạn hiện tại

Thấy trên tài liệu Theon, sẽ cải thiện ở các tuần sau:

- Text trích từ PDF đôi khi tách dấu tiếng Việt (`N ếu`, `s ự`), làm BM25 khớp kém hơn.
- Header và số trang lẫn vào đầu chunk (`BẢO DƯỠNG VÀ ĐIỀU CHỈNH ĐỊNH KỲ 52 ...`).
- Bảng thông số bị chunk thành dãy số liền nhau: câu hỏi tra số liệu xếp hạng thấp (câu áp suất lốp ở hạng 4 với hybrid, ngoài top 5 với BM25/dense riêng lẻ).
