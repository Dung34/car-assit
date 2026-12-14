# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# Quy tắc cho AI agent — Car Assistant

Phạm vi: toàn bộ repo — code ở thư mục gốc, dữ liệu ở `data/`, đánh giá ở `evals/`.

Trợ lý mua/sử dụng xe VinFast theo Agentic RAG. Python 3.11, FastAPI, PostgreSQL + pgvector (Supabase; local qua `docker compose up -d`). Docs và comment viết tiếng Việt.

## Lệnh

Mọi lệnh chạy từ thư mục gốc repo; import dạng `from src.<module> import ...` (pytest đã set `pythonpath = ["."]`).

```bash
pip install -r requirements-dev.txt     # Windows: đặt PYTHONUTF8=1 (requirements có comment tiếng Việt)
ruff check .
PYTHONUTF8=1 python -m pytest tests/unit -q                 # không cần DB; Windows cần PYTHONUTF8=1
python -m pytest tests/unit/test_hybrid.py::test_name -q    # một test
python -m pytest tests/integration -q    # cần TEST_DATABASE_URL (env hoặc .env); thiếu thì skip
python -m pytest tests -q -m smoke       # smoke ingest → retrieval, cũng cần TEST_DATABASE_URL
python -m alembic upgrade head
uvicorn src.api.main:app --reload        # POST /api/v1/agent/chat; cần DB + snapshot active + LLM_*
```

Luồng dữ liệu (docs/QUICKSTART.md): `scripts.registry import` (đọc `data/registry/registry.yaml`) → lấy file nguồn (`scripts.registry download`, `scripts.fetch_om`, `scripts.scrape vinfastvn`) → `scripts.ingest --pending --embed` (hoặc `--doc <doc_id>`) → `scripts.tool_data sync` (dữ kiện bảng + snapshot active; cần mọi phiên bản approved đã có chunk) → `scripts.ask_agent "câu hỏi"` hoặc `scripts.ask "câu hỏi" --method bm25|dense|hybrid_rrf` (chỉ retrieval). Eval: `scripts.run_retrieval --questions evals/datasets/<snapshot>.jsonl [--vector-store pg]` (xem `evals/README.md`). Thu thập nguồn: `python -m scripts.scrape <brochures|manuals|warranty|sales|locators|vinfastvn> ...`.

## Kiến trúc

- Chiều import kiểm bằng `tests/unit/test_architecture.py` (`ALLOWED`): `agent ─► tools, generation`; `tools ─► retrieval, review, storage`; `review ─► ingestion, storage`; `ingestion`, `retrieval ─► storage ─► domain`; `core` dùng mọi nơi, `domain` không import gì, `api` là điểm vào. `src/` không import `scripts`.
- Agent (`src/agent/loop.py`, prompt `configs/prompts/agent.vN.md`) gọi 7 tool đọc trong `src/tools/registry.py`; `search_docs` là đường tìm văn bản duy nhất. Tool bảng đọc dữ kiện của **snapshot active** (`src/storage/repositories/snapshots.py`), tạo bằng `scripts.tool_data`. `src/api/real.py` dựng service thật, `deps.py` cache chúng; không có service giả, UI hay lưu hội thoại.
- Danh mục phiên bản tài liệu nằm trong DB (nạp từ `data/registry/registry.yaml`); đường dẫn file nguồn của mỗi phiên bản do `src/ingestion/source_paths.py` quyết định, dùng chung cho collector, download và ingest.
- Thu thập (HTTP, discovery, catalog) nằm ở `scripts/scape/`, không ở `src/`. `src/ingestion/` không import collector hay HTTP client; `scripts/scape/inputs.py` validate catalog rồi bàn giao `(Path, Document)` local cho pipeline. `scripts.ingest` chỉ đọc file đã có.
- Retrieval: BM25 tính trong Python, dense qua pgvector (hoặc cache `.npz`), hybrid bằng RRF. Generation qua client OpenAI-compatible (OpenAI/OpenRouter/Gemini), citation dạng `[n]`. Tham số mặc định ở `configs/base.yaml`.
- Tái lập: `chunk_id` tất định theo input + config hash; eval gắn với `snapshot_id` + config hash + commit. Evidence eval so theo trang/mục (`<doc_id>@p<trang>` / `@s<mục>`), không theo chunk. Trang PDF là thứ tự trong file, không phải số in.
- `data/raw/`, `data/processed/` bị gitignore; file tải lại theo registry/manifest trong `data/registry/`, `data/manifest/`. Dữ kiện đã duyệt (phí, thông số, OCR, hiệu lực) commit trong `data/reviewed/`.
- Thiết kế đích và lộ trình theo tuần: `docs/ARCHITECTURE.md` (nhãn [Có]/[Tn]). Module của tuần sau chỉ thêm khi đến tuần đó.

## Viết code đơn giản

- **Diff nhỏ nhất đủ giải quyết yêu cầu.** Mỗi dòng thay đổi phải truy được về yêu cầu; không tiện tay refactor code không liên quan (thấy thì ghi chú lại).
- **Không viết trước cho tương lai.** Không thêm method, Protocol, flag CLI, config hay backend mà chưa có code production gọi. Chỉ test gọi tới không đủ lý do để giữ.
- **Không tạo abstraction cho thứ chỉ có một implementation.** Ba dòng lặp lại tốt hơn một helper đoán trước.
- **Một nguồn sự thật.** Hằng số, map (vd. suffix ↔ format), cách đọc config đặt một chỗ rồi import; không copy sang script khác. Config đọc qua `src/core/config.py` (`get_settings()`, `load_*_config`).
- **Kiểm tra ở biên, một lần.** Validate input tại nơi dữ liệu đi vào (parser, CLI, store). Không kiểm tra lại bất biến mà chính code mình vừa tạo ra.
- **Hàm tên `load_*`/`get_*` chỉ đọc**, không gọi API hay ghi DB.
- **Theo pattern có sẵn** trong module gần nhất (tên, cách xử lý lỗi, ngôn ngữ comment). Không thêm dependency mới khi chưa hỏi.

## Không được bỏ để "cho gọn"

Validation dữ liệu nguồn, checksum, khóa/transaction trong `src/storage/`, ghi file atomic, xử lý lỗi che credentials (`SQLAlchemyError`), và các kiểm tra trong `docs/DATA-CONTRACT.md`. Giảm phạm vi, không giảm độ đúng.

## Trước khi xong

- Làm rõ giả định trước khi code; có cách đơn giản hơn thì nói ra.
- Chạy `ruff check .` và `python -m pytest tests/unit -q` (từ thư mục gốc repo, không cần DB).
- Chạy `/simplify` trên diff trước khi mở PR.
