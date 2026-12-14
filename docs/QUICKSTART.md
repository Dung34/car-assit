# Quickstart

[README](../README.md) · [Retrieval](RETRIEVAL.md) · [Ingestion](INGESTION.md) · [Eval](../evals/README.md)

Dựng môi trường local, nạp danh mục tài liệu từ [`data/registry/registry.yaml`](../data/registry/registry.yaml),
ingest, phát hành snapshot dữ kiện rồi hỏi agent. Mọi lệnh chạy từ thư mục gốc repo.

## 1. Cài đặt

Cần Python 3.11, Docker (Docker Desktop trên Windows/macOS) và OpenRouter API key.

```bash
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt    # Windows: đặt PYTHONUTF8=1 trước nếu pip lỗi encoding
cp .env.example .env                   # Windows: copy .env.example .env
```

Trong `.env`: dùng dòng `DATABASE_URL` local (`...@localhost:5432/carassist`), điền
`OPENROUTER_API_KEY`, `LLM_MODEL` và `LLM_API_KEY` (agent cần model gọi tool tốt; nhóm 4.1 dùng
`openai/gpt-5.6-luna` qua OpenRouter, `gpt-4o-mini` hay hết lượt mà không trả lời được).

```bash
docker compose up -d                   # Postgres + pgvector; chạy lại mỗi lần bật máy
python -m alembic upgrade head
python -m scripts.registry import      # danh mục xe, họ tài liệu, phiên bản → DB trống
```

## 2. Lấy file nguồn

File nguồn không nằm trong Git; mỗi phiên bản có checksum ghim trong registry và được đọc từ đường
dẫn do `src/ingestion/source_paths.py` quy định.

```bash
python -m scripts.registry download [--model vf3]   # PDF (sổ bảo hành, brochure, HDSD PDF, CSBH)
python -m scripts.fetch_om --car VF3 --version 2026 --chapter <id> --doc-id <doc_id>  # HDSD HTML
python -m scripts.scrape vinfastvn                  # trang xe vinfastvn.vn (giá, thông số)
python -m scripts.registry status [--model vf3]     # độ phủ tài liệu theo xe, số chunk
```

Trang web đổi nội dung thì checksum không khớp và ingest báo `Checksum mismatch`: cần cập nhật
phiên bản trong registry, không sửa checksum cho khớp.

## 3. Ingest và phát hành snapshot

```bash
python -m scripts.ingest --pending --embed           # mọi phiên bản có file nhưng chưa có chunk
python -m scripts.ingest --doc <doc_id> --embed [--profile brochure_vlm]
python -m scripts.tool_data sync                     # phí, giá, thông số → snapshot mới (kích hoạt)
```

`tool_data sync` tải văn bản phí từ cổng Chính phủ, nạp bundle trong `data/reviewed/` rồi tạo
snapshot. Snapshot chỉ tạo được khi **mọi phiên bản approved** đã có chunk (và vector nếu bật
embedding), nên cần lấy đủ file ở bước 2 trước.

## 4. Hỏi agent

```bash
python -m scripts.ask_agent "VF 3 bảo hành bao nhiêu năm?" [--debug]
python -m scripts.ask "câu hỏi" --method bm25|dense|hybrid_rrf     # chỉ xem kết quả tìm kiếm
uvicorn src.api.main:app --reload                                 # POST /api/v1/agent/chat
```

## Lỗi thường gặp

| Thông báo | Cách xử lý |
|---|---|
| `connection refused` / `Database operation failed` | `docker compose up -d`; kiểm tra `DATABASE_URL` trỏ localhost |
| `relation ... does not exist` | `python -m alembic upgrade head` |
| `DB đã có danh mục xe` | `registry import` chỉ dùng cho DB trống |
| `cần LLM_MODEL` / `cần LLM_API_KEY trong .env` | Điền `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` |
| `Nguồn chưa có chunk: ...` khi `tool_data sync` | Lấy file và ingest các phiên bản được liệt kê (bước 2–3) |
| `Checksum mismatch` | File nguồn đã đổi so với registry |
| `CERTIFICATE_VERIFY_FAILED` (moc.gov.vn) | Máy chủ thiếu chứng chỉ trung gian: tải PDF bằng trình duyệt vào `data/raw/fees/<doc_id>.pdf` |

> **Integration test chỉ chạy trên Postgres local.** Đặt `TEST_DATABASE_URL` trỏ tới Supabase Session pooler sẽ khiến test chạy thẳng trên schema `public` và xóa bảng, vì pooler bỏ qua `search_path`.
