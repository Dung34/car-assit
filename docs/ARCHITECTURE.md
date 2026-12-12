# Thiết kế hệ thống — Car Buying & Ownership Assistant

[README app](../README.md) · [Spec](../SPEC.md) · [Data contract](DATA-CONTRACT.md) · [Refactor roadmap](REFACTOR-ROADMAP.md) · [Chương trình](course/CURRICULUM.md)

**Status:** `Proposed` · Ngày: 2026-11-08

Tài liệu này mô tả **hệ thống đích ở cuối tuần 5**: toàn bộ thành phần, dữ liệu, luồng và cách vận hành. Code được thêm dần theo tuần (mục 9), nhưng thiết kế được chốt trước để các tuần sau không phải đập lại phần đã làm.

## Bộ tài liệu thiết kế

| Tài liệu | Nội dung |
|---|---|
| **ARCHITECTURE.md** (tài liệu này) | Tổng quan: mục tiêu, năng lực, kiến trúc, module, quyết định, lộ trình, rủi ro |
| [design/DATA-MODEL.md](design/DATA-MODEL.md) | Toàn bộ schema, định danh, version, snapshot, thứ tự migration |
| [design/AGENT-TOOLS.md](design/AGENT-TOOLS.md) | Agent loop, chính sách hỏi lại/từ chối, đặc tả 8 tool, trace, an toàn |
| [design/REVIEW-AND-UPDATES.md](design/REVIEW-AND-UPDATES.md) | Human review, cập nhật nguồn, regression gate, tạo nội dung, audit, rollback |
| [design/OPERATIONS.md](design/OPERATIONS.md) | Evaluation, monitoring/alert, triển khai, bảo mật, kiểm thử, runbook |
| [design/DIAGRAMS.md](design/DIAGRAMS.md) | Sơ đồ Mermaid: bối cảnh, container, phụ thuộc module, luồng agent, cập nhật nguồn, ERD, vòng đời trạng thái |

Tài liệu đã có, mô tả phần đã triển khai: [DATA-CONTRACT](DATA-CONTRACT.md) (contract v1), [INGESTION](INGESTION.md), [RETRIEVAL](RETRIEVAL.md), [GENERATION](GENERATION.md), [QUICKSTART](QUICKSTART.md).

Quy ước nhãn: **[Có]** = đã có code trên `main` · **[Đang]** = đang làm trên branch · **[Tn]** = thiết kế, sẽ triển khai ở tuần n.

---

## 1. Mục tiêu và ràng buộc

### 1.1 Mục tiêu thiết kế

1. **Mọi câu trả lời truy được về nguồn.** Citation trỏ tới trang, mục hoặc dòng bảng cụ thể, kèm phiên bản và ngày hiệu lực.
2. **Số liệu không do LLM tự nghĩ ra.** Giá, thông số, chi phí lăn bánh, điều kiện bảo hành, mốc bảo dưỡng được tính bằng code từ dữ liệu có cấu trúc. LLM chọn tool và diễn đạt kết quả.
3. **Tái lập được.** Cùng snapshot, config và commit cho cùng kết quả retrieval và tool. Đây là nền cho eval, regression gate và rollback.
4. **Con người duyệt trước mọi tác động.** Bản nháp yêu cầu bảo hành, yêu cầu lái thử, cập nhật dữ liệu và nội dung sinh đều đi qua hàng đợi duyệt. Không tool nào gửi dữ liệu ra ngoài.
5. **Phân biệt được ba loại nội dung:** dữ liệu nguồn, nội dung LLM sinh, và nội dung sinh đã được duyệt.
6. **Đo được.** Mọi câu hỏi có trace; mọi thay đổi dữ liệu có kết quả eval trước và sau.

### 1.2 Ràng buộc

| Ràng buộc | Hệ quả thiết kế |
|---|---|
| 5 tuần, nhiều module phát triển song song | Ranh giới module theo Protocol trong `src/domain/ports.py`; fixture cho mọi biên |
| Python 3.11, FastAPI, Streamlit, Supabase (Postgres + pgvector) | Một database cho văn bản, vector, bảng có cấu trúc, review, trace, audit. Không thêm hạ tầng (queue, cache, vector DB riêng) |
| [CLAUDE.md](../CLAUDE.md): không viết trước cho tương lai, không thêm dependency khi chưa hỏi | Thiết kế chốt trước, code chỉ viết khi đến tuần. Agent loop và scheduler tự viết, không kéo framework |
| Dữ liệu công khai; không commit tài liệu gốc hay PII thật | Manifest + script tải lại; `raw/`, `processed/` gitignore; PII giả lập trong dữ liệu kiểm thử |
| Không sửa file chung của repo (`.github/`, `docs/` gốc) | Regression gate chạy bằng script local, không dựa vào CI chung |
| Một số nguồn không chính thức (`vinfastvn.vn`) | Mỗi tài liệu có `source_tier`; tool tính toán chỉ dùng dữ liệu `official` hoặc đã qua duyệt |

---

## 2. Năng lực hệ thống

Hệ thống có hai phía truy cập, theo persona trong [SPEC §2.4](../SPEC.md): **phía người dùng** (người mua xe, chủ xe) và **phía Admin** (duyệt, cập nhật dữ liệu, tạo nội dung, theo dõi). Phía Admin cần API key ([OPERATIONS §4](design/OPERATIONS.md#4-bảo-mật)).

| # | Năng lực | Phía | Thành phần chính | Tuần |
|---|---|---|---|---|
| C1 | Hỏi đáp hướng dẫn sử dụng, đèn cảnh báo, có citation | Người dùng | `search_docs` + generation | [Có] → T3 (filter đời xe) |
| C2 | So sánh mẫu xe / phiên bản theo thông số và giá | Người dùng | `compare_specs` | T4 |
| C3 | Ước tính chi phí lăn bánh, kèm breakdown và ngày hiệu lực (theo tỉnh khi có nguồn lệ phí) | Người dùng | `estimate_on_road_cost` | T4 — một phần, chờ nguồn lệ phí |
| C4 | Kiểm tra điều kiện bảo hành theo đúng phiên bản chính sách tại ngày mua | Người dùng | `check_warranty` | T4 — chờ chính sách chính thức |
| C5 | Tra mốc bảo dưỡng kế tiếp | Người dùng | `maintenance_schedule` | T4 — chờ lịch chính thức |
| C6 | Tra showroom, xưởng dịch vụ, trạm sạc, tủ đổi pin theo loại xe (Hà Nội, TP.HCM) | Người dùng | `find_location` | T4 — đã có dữ liệu |
| C7 | Tạo bản nháp yêu cầu bảo hành / lái thử để nhân viên duyệt | Người dùng → Admin | `draft_request` + review | T4 |
| C7b | Trả lời câu hỏi về thay đổi giữa các phiên bản tài liệu (giá cũ / mới, chính sách đổi gì) | Người dùng | `document_versions` + `as_of` | T4 |
| C8 | Hỏi lại khi thiếu dữ kiện, báo thiếu dữ liệu, từ chối ngoài phạm vi | Người dùng | Chính sách hành vi của agent | [Có] một phần → T4 |
| C9 | Theo dõi nguồn: phát hiện thay đổi → diff → eval → duyệt → cập nhật index | Admin | source watch + regression gate | T5 |
| C10 | Tạo FAQ / bài so sánh có citation qua brief → outline → nháp → duyệt | Admin | content pipeline | T5 |
| C11 | Audit, rollback về snapshot nhất quán | Admin | snapshots + audit_log | T5 |
| C12 | Dashboard chất lượng, chi phí, hàng chờ, freshness; xem trace | Admin | traces + metrics | T4–T5 |

Ngoài phạm vi (theo [SPEC §2.3](../SPEC.md)): chẩn đoán sự cố an toàn, tư vấn pháp lý / tài chính / khoản vay, hãng hoặc mẫu xe ngoài corpus.

---

## 3. Bối cảnh hệ thống

```text
 Người mua xe ─┐                                       ┌──── Nguồn công khai (chỉ đọc)
 Chủ xe ───────┤     ┌──────────────────────────────┐  │  · vinfastauto.com: manual, bảo hành, bảng giá
               ├────►│ Car Buying & Ownership       │◄─┤  · CDN locator VinFast: showroom, xưởng, trạm sạc
 Admin ────────┘     │ Assistant                    │  │  · vinfastvn.vn: trang xe (nguồn phụ, phải đối chiếu)
                     └──────────────┬───────────────┘  └──── Văn bản thuế phí công bố
                                    │ chỉ nội dung đã mask PII
                                    ▼
                    LLM + Embedding provider (OpenAI-compatible: OpenAI / OpenRouter / Gemini)
```

Hệ thống không ghi ra bất kỳ hệ thống bên ngoài nào. "Gửi yêu cầu bảo hành" nghĩa là tạo bản ghi chờ nhân viên duyệt trong chính hệ thống.

---

## 4. Kiến trúc đích

### 4.1 Container và tiến trình

```text
┌──────────────────────────────────── UI (Streamlit) ─────────────────────────────────────┐
│ Người dùng: Hỏi đáp + bằng chứng                                                        │
│ Nội bộ:     So sánh truy xuất · Tài liệu · Hàng đợi duyệt · Nội dung · Nguồn & snapshot │
│             · Trace · Dashboard                                                          │
└───────────────────────────────────────────┬─────────────────────────────────────────────┘
                                            │ HTTP /api/v1 (X-API-Key cho route nội bộ)
┌───────────────────────────────────────────▼────────────────────────── API (FastAPI) ─────┐
│ chat · search · ingest · documents · reviews · content · sources · snapshots · traces ·  │
│ metrics · health                                                                         │
└──┬──────────────┬─────────────────┬────────────────────┬──────────────────┬──────────────┘
   │              │                 │                    │                  │
┌──▼─────┐  ┌─────▼──────┐  ┌───────▼────────┐  ┌────────▼────────┐  ┌──────▼──────┐
│ agent  │─►│ tools      │  │ review         │  │ content         │  │ monitoring  │
│ loop,  │  │ 8 tool     │  │ state machine, │  │ brief→outline→  │  │ metrics,    │
│ budget,│  │ thuần +    │  │ revision,      │  │ draft→check     │  │ alert rules │
│ policy │  │ schema     │  │ audit          │  │                 │  │             │
└──┬─────┘  └─┬────┬─────┘  └───────┬────────┘  └────────┬────────┘  └──────┬──────┘
   │          │    │                │                    │                  │
┌──▼──────────▼┐ ┌─▼───────────┐    │     ┌──────────────▼──────────────────┐ │
│ generation   │ │ retrieval   │    │     │ updates (worker)                │ │
│ prompt, LLM, │ │ BM25, dense,│    │     │ source watch → diff → candidate │ │
│ citation     │ │ RRF, filter │    │     │ snapshot → regression gate      │ │
└──────────────┘ └──────┬──────┘    │     └──────┬──────────────────────────┘ │
                        │           │            │ dùng lại                   │
                        │           │     ┌──────▼──────┐  ┌──────────────┐   │
                        │           │     │ ingestion   │─►│ indexing     │   │
                        │           │     │ fetch→parse→│  │ embed, BM25  │   │
                        │           │     │ validate→…  │  │              │   │
                        │           │     └──────┬──────┘  └──────┬───────┘   │
┌───────────────────────▼───────────▼────────────▼────────────────▼───────────▼───────────┐
│ Supabase Postgres + pgvector                                                             │
│ Nguồn: documents · chunks · chunk_embeddings · assets · bảng có cấu trúc (5 + chờ nguồn) │
│ Phát hành: snapshots · snapshot_documents · source_checks                                │
│ Vận hành: review_items · review_revisions · audit_log · traces · alerts                  │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

Ba tiến trình chạy độc lập, cùng một codebase và một database:

| Tiến trình | Lệnh | Chức năng |
|---|---|---|
| API | `uvicorn src.api.main:app` | Phục vụ UI và eval |
| UI | `streamlit run ui/app.py` | Giao diện người dùng và nội bộ |
| Worker | `python -m scripts.source_watch` (chạy tay hoặc theo lịch của OS) | Kiểm tra nguồn, build snapshot ứng viên, chạy regression gate |

Worker không chạy liên tục; nó là CLI chạy một lượt rồi thoát. Lý do: không cần thêm scheduler hay queue, chạy lại an toàn (idempotent theo checksum), dễ demo. Chi tiết: [REVIEW-AND-UPDATES §3](design/REVIEW-AND-UPDATES.md#3-theo-dõi-và-cập-nhật-nguồn).

### 4.2 Một đường trả lời: agent

Từ tuần 4, `/chat` chỉ có một đường: agent loop. Retrieval (RAG) là tool `search_docs`, ngang hàng với các tool khác; agent tự quyết khi nào cần truy xuất văn bản, khi nào cần tool có cấu trúc, và viết câu trả lời **một lần** ở cuối.

`search_docs` chỉ trả chunk gốc (có `ref`, trang, `quote`), không tự sinh câu trả lời. Nếu tool tự viết câu trả lời, agent sẽ phải diễn đạt lại văn của LLM, citation mất độ chính xác đến trang, post-check không còn dữ liệu gốc để đối chiếu, và mỗi lần gọi tool tốn thêm một lượt LLM.

**Baseline RAG** (`retrieve → answer_question`, có từ tuần 1) không nằm trong API. Nó chỉ chạy trong script eval để so sánh với agent theo yêu cầu tuần 4 ([OPERATIONS §1.3](design/OPERATIONS.md#13-runner)). Trước tuần 4, `/chat` vẫn dùng đường RAG này như hiện tại.

### 4.3 Cấu trúc module đích

```text
src/
├── core/          config, logging, errors, auth (role từ API key)                 [Có] + T4
├── domain/        Model thuần + Protocol                                         [Có] + mở rộng
│   ├── documents.py   Document, Chunk, SearchFilter (+ as_of, source_tier)
│   ├── structured.py  VehicleTrim, Price, Spec, FeeRule, WarrantyRule, …         T2
│   ├── tools.py       ToolResult, ToolSource, ToolError                          T4
│   ├── agent.py       AgentStep, AgentBudget, Trace                              T4
│   ├── review.py      ReviewItem, ReviewState, Revision, AuditEntry              T4
│   └── ports.py       Parser, Chunker, DocumentStore, Embedder, Retriever, LLMClient, Tool
├── ingestion/     fetchers, parsers (pdf, markdown, html, table, image), chunkers,
│                  validate, dedup, pii, units, pipeline, export, snapshot        [Có] + T2
├── indexing/      bm25, vector                                                   [Có]
├── retrieval/     bm25, dense, hybrid, filters, factory                          [Có] + T3
├── generation/    llm, prompts, citation, answer                                 [Có] + T4 (tool-calling)
├── tools/         search_docs, compare_specs, on_road_cost, warranty,
│                  maintenance, locations, versions, draft_request, registry      T4
├── agent/         loop, policy (clarify/abstain/safety), budget                  T4
├── tracing/       recorder, mask                                                 T4
├── review/        service (state machine), repository                            T4
├── content/       brief, outline, draft, checks                                  T5
├── updates/       source_watch, diff, candidate, regression_gate                 T5
├── monitoring/    metrics, alerts                                                T5
├── storage/       db, models, repositories/                                      [Có] + mỗi tuần
└── api/           main, deps, routes/, schemas/                                  [Có] + mỗi tuần
```

### 4.4 Quy tắc phụ thuộc

```text
api ─► agent ─► tools ─► retrieval, generation ─► storage ─► domain
api ─► review, content, monitoring ─────────────► storage ─► domain
content ─► tools (search_docs), generation, review
updates ─► ingestion ─► indexing ───────────────► storage ─► domain
updates ─► review (tạo đề xuất), eval runner
core: dùng ở mọi nơi · domain: không import module nào khác
```

- `agent/` không gọi thẳng `storage/`. Mọi truy cập dữ liệu đi qua tool để trace ghi đủ.
- `tools/` là hàm thuần nhận input Pydantic, trả `ToolResult`; không biết LLM tồn tại. Nhờ vậy test tool không cần LLM, và eval tool chính xác (đúng phép tính) tách khỏi eval agent (chọn đúng tool).
- `review/` là nơi duy nhất đổi trạng thái `review_items` và ghi `audit_log`. Route API, agent, content, updates đều gọi qua nó.
- Chỉ `updates/` (qua `review/` sau khi duyệt) được kích hoạt snapshot.

---

## 5. Dữ liệu — tóm tắt

Chi tiết đầy đủ: [design/DATA-MODEL.md](design/DATA-MODEL.md).

**Ba nhóm dữ liệu, ba cách biểu diễn:**

| Nhóm | Biểu diễn | Dùng bởi |
|---|---|---|
| Văn bản (manual, chính sách, FAQ) | `documents` → `chunks` → embedding | `search_docs` |
| Bảng (giá, thông số, phí cố định, địa điểm; bảo hành, bảo dưỡng, lệ phí khi có nguồn) | Bảng Postgres có kiểu, mỗi dòng có provenance; đồng thời sinh chunk mô tả bảng | Tool SQL / tính toán + `search_docs` |
| Nhóm khó (đèn cảnh báo, sơ đồ, infographic) | `assets` giữ ảnh gốc; mô tả LLM sinh thành chunk `content_origin=generated`; số liệu đọc từ ảnh chỉ vào bảng sau khi duyệt | `search_docs` (hiển thị ảnh gốc) |

**Version và phát hành:**

- Mỗi phiên bản tài liệu là một `doc_id` riêng; các phiên bản cùng tài liệu chung `doc_family`.
- **Snapshot** là tập `doc_id` được phát hành cùng nhau, kèm config chunker và embedding model. Đúng một snapshot `active` tại một thời điểm.
- Mọi truy vấn (chunk lẫn bảng) chỉ thấy tài liệu thuộc snapshot active. Trong một family, bản hiện hành là bản có `effective_date` lớn nhất ≤ ngày truy vấn (`as_of`, mặc định hôm nay). `effective_until` được **suy ra** từ bản kế tiếp, không lưu, nên không có trạng thái lệch.
- Rollback = đổi snapshot active. Chunk, embedding và dòng bảng của bản cũ vẫn còn, nên không cần ingest hay embed lại.

---

## 6. Các luồng chính — tóm tắt

| Luồng | Tóm tắt | Chi tiết |
|---|---|---|
| Ingest | fetch → parse → validate → dedup → mask PII → chunk / trích bảng → store (1 transaction) → snapshot ứng viên | [DATA-MODEL §5](design/DATA-MODEL.md#5-pipeline-ingestion-đích) |
| Hỏi đáp agent | mask → policy check → loop (LLM chọn tool → chạy → trace) → post-check citation và số liệu → `Answer` | [AGENT-TOOLS §2](design/AGENT-TOOLS.md#2-agent-loop) |
| Yêu cầu bảo hành / lái thử | `check_warranty` → `draft_request` → `review_items(draft)` → Admin duyệt → `approved` | [REVIEW §2](design/REVIEW-AND-UPDATES.md#2-human-review) |
| Cập nhật nguồn | source watch → diff → snapshot ứng viên → regression gate → Admin duyệt → kích hoạt | [REVIEW §3–4](design/REVIEW-AND-UPDATES.md#3-theo-dõi-và-cập-nhật-nguồn) |
| Tạo nội dung | brief → bằng chứng → outline (người sửa) → nháp có citation → kiểm tra tự động → duyệt → xuất bản | [REVIEW §5](design/REVIEW-AND-UPDATES.md#5-luồng-tạo-nội-dung) |
| Rollback | chọn snapshot trước → kiểm tra → kích hoạt → reload retriever → audit | [REVIEW §7](design/REVIEW-AND-UPDATES.md#7-rollback) |

Ví dụ một câu hỏi đi qua toàn hệ thống, dùng dữ liệu đã cào (trang VF 9 trên vinfastvn.vn, locator `2529`):

```text
"So sánh VF 9 Eco và Plus về quãng đường và giá, rồi chỉ showroom ô tô gần Cầu Giấy."
 1. mask PII (không có) · policy: trong phạm vi
 2. LLM → compare_specs{versions:["VF 9 Eco","VF 9 Plus"], attributes:["range_wltp_km"]}
    tool: range_wltp_km 626 / 602; giá gốc 1.348.000.000 / 1.529.000.000; cảnh báo nguồn phụ
 3. LLM → find_location{kind:"showroom", vehicle_segment:"car", city:"hanoi", near_address:"Cầu Giấy"}
    tool: danh sách showroom ô tô khớp địa chỉ, kèm hotline, cờ needs_review
 4. LLM → final (có citation); post-check: mọi số khớp ToolResult
 5. Trả lời kèm nguồn, ngày lấy dữ liệu và ghi chú "giá theo trang phân phối, chưa xác minh với hãng"
```

Luồng bảo hành (`check_warranty` → `draft_request` → Admin duyệt) giữ nguyên thiết kế nhưng chỉ chạy được khi đã có chính sách bảo hành chính thức ([AGENT-TOOLS §4.5](design/AGENT-TOOLS.md#45-check_warranty--chờ-nguồn)).

---

## 7. Vấn đề xuyên suốt — tóm tắt

| Vấn đề | Thiết kế | Chi tiết |
|---|---|---|
| PII | Mask ở biên vào (ingestion, câu hỏi, form yêu cầu) trước embedding, LLM call, log, trace. Thông tin liên hệ thật của yêu cầu chỉ nằm trong `review_items.contact`, không bao giờ vào prompt | [OPERATIONS §4](design/OPERATIONS.md#4-bảo-mật) |
| Prompt injection | Kết quả tool là dữ liệu có đánh dấu; tool ghi chỉ chạy khi rule ngoài LLM xác nhận người dùng yêu cầu | [AGENT-TOOLS §6](design/AGENT-TOOLS.md#6-an-toàn) |
| Giới hạn | max 6 bước, 45 s, ngân sách token / USD mỗi câu, chống lặp tool | [AGENT-TOOLS §2.3](design/AGENT-TOOLS.md#23-giới-hạn) |
| Quan sát | Trace mỗi câu; metrics + alert; dashboard | [OPERATIONS §2](design/OPERATIONS.md#2-monitoring-và-alert) |
| Tái lập | Ghi commit, config hash, snapshot, prompt version, model cho mọi eval và trace | [OPERATIONS §1](design/OPERATIONS.md#1-evaluation) |
| Config | Một chỗ: `src/core/config.py` + `configs/base.yaml` (thêm `agent:`, `regression:`, `monitoring:`) | [OPERATIONS §3](design/OPERATIONS.md#3-triển-khai-và-cấu-hình) |

---

## 8. Quyết định kiến trúc (ADR cần viết)

| # | Quyết định | Đề xuất | Lý do chính | Hạn |
|---|---|---|---|---|
| 0003 | Backend vector | Chỉ pgvector, bỏ file `.npz` | Một nguồn vector, load không side effect ([REFACTOR Phase 3](REFACTOR-ROADMAP.md)) | Đầu T2 |
| 0004 | Bảng có cấu trúc | Bảng Postgres có kiểu + chunk mô tả bảng; chỉ tạo bảng khi đã có nguồn | Điều kiện cho mục tiêu 2 | Ngày 2 T2 |
| 0005 | Mô hình version | `doc_id` mỗi phiên bản, `doc_family`, `effective_until` suy ra | Không có trạng thái lệch; rollback rẻ | Ngày 2 T2 |
| 0006 | Phương pháp chuyên sâu T3 | Metadata filter (`model`, `model_year`, `doc_type`, `as_of`) | Sửa lỗi lẫn đời xe; nền cho tool `search_docs` | Ngày 1 T3 |
| 0007 | Agent | Một agent, tự viết trên function calling, không framework | ≤8 tool, cần trace chi tiết, không thêm dependency | Ngày 1 T4 |
| 0008 | Trace | Bảng Postgres, không dùng dịch vụ ngoài | Cùng DB, dễ mask, không thêm hạ tầng | Ngày 1 T4 |
| 0009 | Hàng đợi duyệt | Một bảng `review_items` cho mọi loại + `review_revisions` | Một state machine, một audit, một màn hình | Ngày 1 T4 |
| 0010 | Phát hành | Snapshot active + regression gate trước khi kích hoạt | Rollback nhất quán giữa chunk và bảng | Ngày 1 T5 |
| 0011 | Worker | CLI chạy một lượt, không scheduler / queue | Đơn giản, idempotent, đủ cho demo | Ngày 1 T5 |
| 0012 | Xác thực | API key Admin trong `.env` | Đủ để tách phía người dùng và phía Admin trong phạm vi khóa học | Ngày 1 T4 |

Mẫu: [templates/ADR.md](course/ADR.md). Đặt trong [docs/adr/](adr).

---

## 9. Lộ trình triển khai

| Tuần | Thêm vào hệ thống | Schema | Phụ thuộc | Nghiệm thu |
|---|---|---|---|---|
| 1 [Có] | ingestion PDF/MD, BM25 / dense / RRF, generation có citation, API, UI 3 tab | `documents`, `chunks`, `chunk_embeddings` | — | Upload → hybrid → answer + citation; baseline Recall@5 / MRR@5 |
| 2 | Parser HTML / bảng / ảnh; dedup; mask PII; kiểm tra đơn vị; trích bảng có cấu trúc; scraper → bảng; snapshot có bảng `snapshots` | Cột version / quality trên `documents`; `assets`; 5 bảng có cấu trúc đã có nguồn (`vehicle_versions`, `prices`, `specs`, `fixed_fees`, `locations`); `snapshots`, `snapshot_documents` | REFACTOR Phase 3 | 3 nhóm dữ liệu; data quality report; so sánh 2 chunking; demo ingest lặp + phiên bản mới |
| 3 | `retrieval/filters.py`: metadata + `as_of`; lọc theo snapshot active; chunk mô tả bảng vào ablation | — | Bảng có dữ liệu ≥2 mẫu hoặc ≥2 phiên bản | Ablation BM25 / Dense / RRF / RRF + filter trên ≥40 câu, theo nhóm câu hỏi |
| 4 | `tools/` (8 tool), `agent/`, `tracing/`, `review/` (yêu cầu bảo hành / lái thử), API key Admin, tab Hàng đợi duyệt + Trace | `review_items`, `review_revisions`, `audit_log`, `traces` | Bảng có cấu trúc; filter T3 | Agent vs RAG trên ≥50 câu (≥10 câu test); 9 kịch bản demo SPEC |
| 5 | `updates/` (source watch, diff, regression gate), `content/`, `monitoring/`, rollback, tab Nguồn & snapshot + Nội dung + Dashboard | `source_checks`, `alerts` | Snapshot T2, review T4, eval runner | Đổi giá / chính sách → diff → duyệt → index mới; tạo FAQ có citation qua duyệt; rollback; audit |

Mỗi tuần vẫn tuân thủ quy tắc CLAUDE.md: chỉ tạo module, bảng, route khi tuần đó có code production dùng tới. Thiết kế ở đây là đích để hướng tới, không phải lý do viết code trước.

---

## 10. Rủi ro và câu hỏi mở

**Câu hỏi mở cần team / mentor chốt:**

1. **Trả góp:** SPEC §1 có "Dự toán trả góp", §2.3 lại xếp tài chính và trả góp ngoài phạm vi. Thiết kế này để **ngoài phạm vi**. Nếu muốn giữ, có thể thêm một tool tính trả góp đều với lãi suất do người dùng nhập; tool chỉ ra con số theo công thức, không tư vấn khoản vay.
2. **Lái thử / tư vấn:** thiết kế gộp vào `draft_request(kind=test_drive_request)` cùng luồng duyệt với yêu cầu bảo hành. Cần xác nhận có làm không.
3. **Nguồn chính thức cho giá và thông số:** `vinfastvn.vn` không phải kênh của hãng. Nếu không có nguồn `official`, `compare_specs` và `estimate_on_road_cost` phải nói rõ nguồn phụ và ngày lấy dữ liệu.
4. **Phạm vi mẫu xe:** tuần 1 dùng manual Theon (xe máy điện). Cần chọn mẫu xe có ít nhất 2 phiên bản tài liệu để test version và conflict, và có đủ bảng giá + chính sách bảo hành để demo tool.
5. **Nguồn còn thiếu cho tool:** chính sách bảo hành, lịch bảo dưỡng, lệ phí trước bạ / biển số theo tỉnh. Trang VF 9 trên vinfastvn.vn có mâu thuẫn nội bộ (giá ở tiêu đề khác bảng giá, pin 92 / 123 kWh, bảo hành 7 năm / 160.000 km vs 10 năm / 200.000 km), nên không dùng làm nguồn cho các bảng này. `check_warranty`, `maintenance_schedule` và phần lệ phí của `estimate_on_road_cost` chỉ triển khai khi đã có văn bản chính thức.

**Rủi ro:**

| Rủi ro | Ảnh hưởng | Giảm thiểu |
|---|---|---|
| Thông số chỉ có trong infographic | `specs` thiếu → so sánh sai | Đọc ảnh bằng vision → đề xuất → duyệt rồi mới ghi `specs`; tool trả "không có dữ liệu" thay vì đoán |
| `province_id` locator nhiễu | `find_location` sai thành phố | Suy ra từ tọa độ + địa chỉ, gắn `needs_review` [Đang]; tool hiển thị cảnh báo |
| `charging_status` là trạng thái tức thời | Trả lời "trạm đang trống" sai | Chỉ nêu kèm thời điểm lấy dữ liệu; không cam kết trạng thái hiện tại |
| Agent chậm, đắt hơn RAG | Không chứng minh được lợi ích T4 | Budget, giới hạn bước; so sánh theo nhóm câu hỏi để chỉ ra nhóm nào agent có lợi |
| Bộ eval nhỏ | Kết luận nhiễu | ≥40 câu trước T3, ≥50 trước T4; báo số mẫu theo nhóm |
| Schema mở rộng làm vỡ contract | Chặn làm song song | PR contract riêng, bump `CONTRACT_VERSION`, cập nhật fixture ([DATA-CONTRACT §8](DATA-CONTRACT.md)) |
| Phạm vi T4–T5 quá rộng | Không kịp demo | Thứ tự ưu tiên trong mỗi tuần: luồng chính trước (C2–C5, C7, C9), phần mở rộng sau (C6, C10 bài so sánh, dashboard đầy đủ) |
