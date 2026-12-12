# Vận hành: evaluation, monitoring, triển khai, bảo mật

[Kiến trúc](../ARCHITECTURE.md) · [Mô hình dữ liệu](DATA-MODEL.md) · [Agent & tools](AGENT-TOOLS.md) · [Review & cập nhật](REVIEW-AND-UPDATES.md) · [Evaluation chung](../course/EVALUATION.md)

**Status:** `Proposed` · Ngày: 2026-11-08

---

## 1. Evaluation

### 1.1 Dataset

Một file mỗi snapshot nhãn: `evals/datasets/<snapshot_id>.jsonl`, mỗi dòng một `EvalQuestion` ([DATA-CONTRACT §7](../DATA-CONTRACT.md)). Bổ sung trường từ tuần 3–4:

| Trường | Ý nghĩa |
|---|---|
| `split` | `dev` / `test` / `update` (câu kiểm tra cập nhật dữ liệu, [REVIEW §4.3](REVIEW-AND-UPDATES.md#43-câu-hỏi-cập-nhật)) |
| `question_type` | `direct`, `metadata`, `calculation`, `temporal`, `multi_step`, `insufficient` (phân loại của tuần 3) |
| `expected_tools` | Tập tool kỳ vọng, vd. `["check_warranty", "maintenance_schedule"]` |
| `expected_values` | Giá trị tất định kỳ vọng (tổng chi phí, `coverage`, mốc km) để chấm tự động |
| `as_of` | Ngày giả định của câu hỏi (để kết quả không đổi theo ngày chạy) |
| `labeler`, `reviewer` | Người gán nhãn và người review |

Quy mô theo tuần:

| Tuần | Tổng | Ghi chú |
|---|---:|---|
| 1 [Có] | 24 (21 chấm retrieval) | Manual Theon |
| 3 | ≥40 | Có `question_type`; phủ metadata / temporal |
| 4 | ≥50 | Phân bổ theo [SPEC §8](../../SPEC.md); ≥10 câu `test` chốt trước tuning, không ai sửa prompt / config dựa trên kết quả `test` |
| 5 | +`update` | Mỗi kịch bản thay đổi dữ liệu ≥2 câu (giá trị mới, giá trị theo `as_of` cũ) |

### 1.2 Metric

| Lớp | Metric | Chấm |
|---|---|---|
| Retrieval | Recall@5, MRR@5 theo evidence unit; đủ evidence cho câu nhiều bước | Tự động [Có] |
| Tool | Đúng giá trị (`expected_values`) | Tự động |
| Agent | Tool selection precision / recall; số bước; `stop_reason` | Tự động |
| Behavior | Đúng `answer` / `clarify` / `abstain` | Tự động |
| Generation | Độ đúng / đủ theo rubric; citation hỗ trợ phát biểu | Người chấm + LLM judge |
| Chi phí | Latency p50 / p95, token, USD mỗi câu | Tự động từ trace |

**LLM judge:** prompt có version (`configs/prompts/judge.v1.md`), model khác model sinh câu trả lời nếu có thể, output JSON theo rubric. Mỗi lần chạy, người chấm đối chiếu ngẫu nhiên ≥20% câu; báo cáo tỷ lệ đồng thuận. Judge không phải ground truth.

### 1.3 Runner

- `scripts/run_eval.py` [Có] cho retrieval; `scripts/run_generation_eval.py` [Có] cho generation. Tuần 4 thêm `--pipeline baseline|agent` vào runner generation thay vì viết runner mới. `baseline` gọi thẳng `retrieve → answer_question` trong script (không qua API) và là nơi duy nhất còn dùng đường RAG cố định.
- Mỗi lần chạy ghi `manifest.json`: commit, working tree sạch hay không, snapshot, config hash, prompt version, model, thời điểm, SHA-256 dataset. Kết quả trong `evals/results/<run_id>/`.
- Trace sinh từ eval mang `eval_run_id` để tách khỏi số liệu người dùng trên dashboard.
- Regression gate gọi cùng runner ([REVIEW §4](REVIEW-AND-UPDATES.md#4-regression-gate)).

### 1.4 Thí nghiệm

Theo [EVALUATION chung](../course/EVALUATION.md): cố định câu hỏi, snapshot, generation khi so retrieval; thay từng yếu tố trong ablation; báo cáo theo `question_type` và `task_group` kèm số mẫu; ghi giả thuyết trước khi chạy (`templates/EXPERIMENT.md`). Failure case theo mẫu: câu hỏi → kỳ vọng → thực tế → bằng chứng → bước lỗi → nguyên nhân → cách sửa → kết quả chạy lại.

---

## 2. Monitoring và alert

### 2.1 Metric vận hành

Tính bằng truy vấn SQL trên `traces`, `review_items`, `source_checks`, `documents`, `snapshots` — không thêm hệ thống metric riêng. `GET /metrics?window=24h` trả JSON cho dashboard.

| Nhóm | Metric | Nguồn |
|---|---|---|
| Ingestion | Số tài liệu `failed` / `needs_review`; lỗi schema bảng | `documents.quality_status` |
| Freshness | Tuổi lần kiểm tra thành công gần nhất theo family so với `check_every`; nguồn `blocked` | `source_checks` |
| Dữ liệu | Near-duplicate / conflict đang mở | `review_items(kind=data_conflict)` |
| Hàng chờ | Số item `in_review` theo `kind`; tuổi item cũ nhất | `review_items` |
| Chất lượng | Tỷ lệ citation hợp lệ; tỷ lệ `abstain`; câu bị post-check gỡ số | `traces.steps` |
| Agent | Phân bố `stop_reason`; tỷ lệ tool error theo tool | `traces` |
| Hiệu năng | Latency p50 / p95 | `traces.latency_ms` |
| Chi phí | USD / ngày, USD / câu | `traces.cost_usd` |
| Phát hành | Gate gần nhất pass / fail; override gate | `snapshots.eval_summary`, `audit_log` |

### 2.2 Quy tắc alert

`monitoring/alerts.py` chạy ở cuối mỗi lượt worker và khi mở dashboard. Ngưỡng chốt trong `configs/base.yaml` trước tuần 5 (giá trị dưới là đề xuất ban đầu):

| Rule | Điều kiện | Mức |
|---|---|---|
| `source_blocked` | Nguồn trả 403 / 429 / robots chặn | warn |
| `source_stale` | Family quá 2 × `check_every` chưa kiểm tra thành công | warn |
| `ingest_failed` | Có tài liệu `failed` mới | warn |
| `review_backlog` | Item `in_review` cũ hơn 48 giờ | warn |
| `gate_failed` | Regression gate `fail` | warn |
| `gate_overridden` | Approve dù gate `fail` | info |
| `citation_drop` | Tỷ lệ citation hợp lệ 24 giờ < 0,95 (≥20 câu) | critical |
| `tool_errors` | Tool error rate 24 giờ > 5% (≥20 call) | critical |
| `cost_spike` | USD 24 giờ > 2 × trung bình 7 ngày | warn |
| `latency_p95` | p95 agent > 20 s (≥20 câu) | warn |

Chống alert lặp: mỗi alert có `dedup_key` (rule + đối tượng). Alert đang mở cùng key chỉ tăng `count` và `last_at`, không tạo mới. Alert tự đóng khi điều kiện hết đúng ở lần kiểm tra sau. Chỉ đặt rule cho tình huống cần hành động; ngưỡng tối thiểu số mẫu tránh báo động khi ít traffic.

### 2.3 Dashboard

Tab "Dashboard" trong Streamlit (phía Admin): thẻ chỉ số chính (câu hỏi 24 giờ, citation hợp lệ, abstain, p95, USD), alert đang mở, hàng chờ duyệt theo loại, freshness theo family, lịch sử snapshot + kết quả gate, biểu đồ theo ngày cho chất lượng / chi phí. Tab "Trace": tìm theo `trace_id`, xem từng bước, nguồn, latency.

---

## 3. Triển khai và cấu hình

### 3.1 Môi trường

| Môi trường | Database | Dùng cho |
|---|---|---|
| Local | `docker compose` (Postgres 16 + pgvector) hoặc Supabase cá nhân | Phát triển, integration test |
| Team | Supabase chung | Tích hợp, eval chính thức, demo |
| Fake | Không DB, không key (`USE_FAKES=1`) [Có] | UI / demo offline |

Không có môi trường production thật; "phát hành" trong khóa học là kích hoạt snapshot trên database team.

### 3.2 Tiến trình

| Tiến trình | Lệnh | Ghi chú |
|---|---|---|
| API | `uvicorn src.api.main:app` | Một worker process (BM25 trong RAM, reload khi đổi snapshot) |
| UI | `streamlit run ui/app.py` | Gọi API qua HTTP |
| Worker | `python -m scripts.source_watch` | Chạy tay khi demo; tùy chọn Task Scheduler / cron mỗi giờ |
| Eval | `python -m scripts.run_eval …` | Chạy tay; ghi kết quả vào `evals/` |

Khi worker kích hoạt snapshot (sau duyệt qua API), API reload ngay vì việc kích hoạt đi qua route của chính API. Nếu kích hoạt bằng CLI, API kiểm tra `snapshot_id` active ở mỗi request `/chat` / `/search` (một truy vấn nhẹ, cache 30 s) và reload khi khác.

### 3.3 Cấu hình

- Một chỗ đọc: `src/core/config.py`. Secret trong `.env` (không commit); tham số trong `configs/base.yaml` (commit, hash vào manifest eval).
- Các nhóm config: `ingestion`, `retrieval`, `generation` [Có]; `agent` (T4), `regression`, `monitoring`, `sources` (T5).
- Đổi config ảnh hưởng chất lượng = chạy lại eval dev và ghi kết quả trước khi merge.

---

## 4. Bảo mật

### 4.1 Xác thực và phân quyền

- Route người dùng (`/chat`, `/search`, `/documents` chỉ đọc, `/reviews/{id}/contact` với token một lần trả về khi tạo bản nháp): không cần đăng nhập trong phạm vi demo.
- Route Admin: header `X-API-Key`. `.env` khai báo một hoặc nhiều key, mỗi key gắn một tên để ghi audit:

  ```text
  ADMIN_API_KEYS="<tên>=<key>,<tên>=<key>"
  ```

  `core/auth.py` ánh xạ key → `actor`; `actor` ghi vào `audit_log`. Key so sánh bằng `hmac.compare_digest`.
- UI Streamlit hỏi key một lần ở sidebar cho các tab Admin; key chỉ giữ trong session state.

Route cần key Admin: `POST /ingest`, `/reviews…`, `/content…`, `POST /sources/check`, `POST /snapshots/{id}/activate`, `GET /traces/{id}`, `GET /metrics`.

### 4.2 Dữ liệu cá nhân

| Nơi | Biện pháp |
|---|---|
| Tài liệu nguồn | Mask khi ingest, trước chunk / embedding ([DATA-MODEL §5](DATA-MODEL.md#5-pipeline-ingestion-đích)) |
| Câu hỏi người dùng | Mask trước LLM, trace, log |
| Thông tin liên hệ yêu cầu | Chỉ trong `review_items.contact`; không vào prompt, trace, log, export; chỉ đọc được qua API bằng key Admin |
| Log ứng dụng | Không log body request `/chat` và `/reviews/*/contact`; log `trace_id` thay vì nội dung |
| Kiểm tra | Test tự động: chạy bộ câu có PII giả lập rồi grep `traces`, log, `processed/` — không được còn mẫu PII |

Lưu ý: regex không bắt được mọi PII (vd. tên người). Thiết kế giảm rủi ro bằng cách tách thông tin liên hệ khỏi luồng agent, không dựa hoàn toàn vào mask.

### 4.3 Secret

`.env` không commit; `.env.example` chỉ có placeholder [Có]. Lỗi DB không lộ connection string (`SQLAlchemyError` được bọc) [Có]. Lộ key → xem runbook §6.

### 4.4 Nguồn bên ngoài

Scraper và worker: tôn trọng robots.txt, User-Agent chung không chứa thông tin cá nhân, nghỉ giữa request, dừng khi bị chặn [Có]. Chỉ commit manifest và trích đoạn nhỏ cho test.

---

## 5. Chiến lược kiểm thử

| Lớp | Phạm vi | Chạy khi | Lệnh |
|---|---|---|---|
| Unit | Parser, chunker, validate, pii, units, tool, agent loop (LLM fake), policy, post-check, review state machine, diff, alert rules | Mọi PR | `python -m pytest tests/unit -q` |
| Contract | Fixture `tests/fixtures/contract/` khớp model domain | Mọi PR | (nằm trong unit) |
| Integration | Store, snapshot, truy vấn hiện hành theo `as_of`, rollback, review + audit trong transaction | PR chạm `storage/`, `updates/`, `review/` | `python -m pytest tests/integration -q` (Postgres local) |
| Smoke | ingest → export → retrieve [Có]; thêm ingest → agent một câu | Trước demo, sau migration | `python -m pytest tests -q -m smoke` |
| LLM | 9 kịch bản demo SPEC với LLM thật | Trước demo tuần 4–5 | `python -m pytest tests -q -m llm` |
| Eval | Dataset dev / test / update | Đổi prompt, config, chunker, model, dữ liệu | `scripts/run_eval.py`, `run_generation_eval.py` |

Kiểm thử dữ liệu cài lỗi (tuần 2): `data/synthetic/labels.yaml` ghi lỗi cài sẵn của từng file; test so sánh lỗi pipeline phát hiện với nhãn → số phát hiện / bỏ sót / báo nhầm cho data quality report.

---

## 6. Runbook

| Tình huống | Làm gì |
|---|---|
| Câu trả lời sai sau khi kích hoạt snapshot mới | Rollback ([REVIEW §7](REVIEW-AND-UPDATES.md#7-rollback)) với reason; mở failure case; thêm câu vào bộ `update` |
| LLM provider lỗi / hết quota | Đổi `LLM_PROVIDER` trong `.env` sang provider dự phòng (OpenRouter / Gemini đã hỗ trợ) rồi khởi động lại API |
| Embedding provider lỗi | Hỏi đáp vẫn chạy với BM25 (`method=bm25`); không ingest / kích hoạt snapshot mới cho tới khi hồi phục |
| Nguồn bị chặn | Không vượt chặn. Giữ snapshot hiện tại; alert `source_blocked`; Admin tải tay nếu được phép và ingest qua `/ingest` |
| Lộ API key / DB password | Thu hồi và tạo lại trên provider / Supabase; cập nhật `.env` các máy; kiểm tra git history, nếu đã commit thì báo mentor để xử lý |
| Phát hiện PII trong trace / log | Xóa bản ghi liên quan (ngoại lệ duy nhất cho phép xóa trace), sửa mask, thêm case vào test PII |
| Hàng chờ duyệt dồn | Dashboard lọc theo tuổi; ưu tiên `source_update` `high_impact` và `warranty_request` |
