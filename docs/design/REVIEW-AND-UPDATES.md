# Human review, cập nhật nguồn và tạo nội dung

[Kiến trúc](../ARCHITECTURE.md) · [Mô hình dữ liệu](DATA-MODEL.md) · [Agent & tools](AGENT-TOOLS.md) · [Vận hành](OPERATIONS.md)

**Status:** `Proposed` · Ngày: 2026-11-08 · Triển khai: review ở tuần 4, phần còn lại ở tuần 5

---

## 1. Tổng quan

Có ba luồng cần con người duyệt, dùng chung một cơ chế:

| Luồng | Nguồn tạo | Kết quả khi Admin duyệt |
|---|---|---|
| Yêu cầu bảo hành / lái thử | Agent (`draft_request`) | Đánh dấu `approved`; liên hệ khách ngoài hệ thống |
| Cập nhật dữ liệu nguồn, conflict, mô tả ảnh | Worker / ingestion | Snapshot ứng viên thành active |
| Nội dung sinh (FAQ, bài so sánh) | Admin tạo brief, LLM viết nháp | Xuất bản |

Một bảng `review_items`, một state machine, một `audit_log`, một màn hình "Hàng đợi duyệt" lọc theo `kind` và trạng thái. Schema: [DATA-MODEL §7](DATA-MODEL.md#7-bảng-vận-hành).

---

## 2. Human review

### 2.1 State machine

```text
            submit                approve              publish*
  draft ───────────► in_review ───────────► approved ──────────► published
    │                  │   ▲                   │
    │ cancel           │   │ edit (rev mới)    │ edit (rev mới)
    ▼                  │   └───────────────────┘
 cancelled             │ reject (bắt buộc reason)
                       ▼
                    rejected ── edit (rev mới) ──► draft
  * publish chỉ áp dụng cho source_update (= kích hoạt snapshot) và generated_content
```

| Chuyển | Thực hiện bởi | Điều kiện |
|---|---|---|
| `draft → in_review` | Người tạo | Payload đủ trường bắt buộc của `kind`; với `*_request` phải có `contact` |
| `in_review → approved` | Admin | Ghi `rev` được duyệt. Với `source_update`: regression gate `pass` hoặc Admin ghi lý do override |
| `in_review → rejected` | Admin | `reason` không rỗng |
| `approved → published` | Admin | `rev` hiện tại = `rev` đã duyệt |
| `* → in_review` qua edit | Admin | Tạo `rev` mới; mọi duyệt trước đó mất hiệu lực |
| `draft → cancelled` | Người tạo hoặc Admin | — |

- Cài trong `review/service.py`; mỗi chuyển kiểm tra `version` (optimistic lock) để hai người duyệt cùng lúc không ghi đè nhau. Xung đột → HTTP 409.
- Mỗi chuyển ghi một dòng `audit_log` trong **cùng transaction** với cập nhật trạng thái.
- Bản nháp `*_request` ở `draft` quá 7 ngày không có `contact` → worker chuyển `cancelled` (actor `worker`, reason "hết hạn").

### 2.2 Payload theo `kind`

| `kind` | `payload` (trong `review_revisions`) |
|---|---|
| `warranty_request` | `model`, `purchase_date`, `odometer_km`, `component_group`, `summary` (đã mask), `warranty_check` (kết quả tool), `policy_doc_id` |
| `test_drive_request` | `model`, `preferred_city`, `preferred_date`, `location_ref?` |
| `source_update` | `doc_family`, `old_doc_id`, `new_doc_id`, `diff_summary`, `diff` (§3.3), `candidate_snapshot_id`, `gate` (§4) |
| `data_conflict` | `doc_ids`, `type` (`near_duplicate` / `value_conflict`), `similarity`, `field_diffs`, `suggested_action` |
| `asset_caption` | `asset_id`, `caption`, `extracted_values` (số liệu đọc từ ảnh đề xuất ghi vào `specs`) |
| `generated_content` | `brief`, `outline`, `draft_markdown`, `citations`, `checks` (§5.3) |

### 2.3 Màn hình duyệt

Mọi màn hình duyệt có: nội dung `rev` hiện tại, diff so với `rev` trước, bằng chứng (citation có thể bấm mở), lịch sử `audit_log`, các nút theo quyền. Người duyệt **sửa được** nội dung (tạo `rev` mới), không chỉ bấm approve / reject.

---

## 3. Theo dõi và cập nhật nguồn

### 3.1 Luồng

```text
python -m scripts.source_watch [--family X] [--force]
 │
 ├─ 1. chọn nguồn đến hạn: source_checks where last_checked_at + check_every < now()
 ├─ 2. HEAD / GET có điều kiện (ETag, Last-Modified); tôn trọng robots, nghỉ giữa request
 │      ├─ 304 / checksum không đổi → last_status = unchanged
 │      ├─ 403 / 429 / chặn       → last_status = blocked, alert; KHÔNG thử vượt
 │      └─ đổi                    → tiếp
 ├─ 3. ingest như tài liệu mới: doc_id = <family>-<version_slug>, supersedes = bản hiện hành
 │      (parse → validate → dedup → mask → chunk/extract → store)
 │      validate failed → alert + review_items(data_conflict) — dừng ở đây
 ├─ 4. diff với bản hiện hành (§3.3) + conflict check (§3.4)
 ├─ 5. build snapshot ứng viên = snapshot active − bản cũ của family + bản mới
 │      export → build_index (chỉ embed chunk mới)
 ├─ 6. regression gate (§4) trên snapshot ứng viên
 └─ 7. tạo review_items(kind=source_update, state=in_review)
```

- Worker idempotent: chạy lại khi bản mới đã ingest (checksum trùng) thì chỉ cập nhật `source_checks`, không tạo đề xuất trùng (khóa: `new_doc_id` đang có đề xuất mở).
- Nhiều thay đổi cùng lúc: mỗi family một đề xuất, mỗi đề xuất một snapshot ứng viên tách biệt. Khi duyệt một đề xuất, các ứng viên còn lại được build lại trên snapshot active mới (worker chạy lại bước 5–6).
- Upload thủ công qua `/ingest` cũng đi qua bước 4–7, không vào thẳng snapshot active (từ tuần 5).

### 3.2 Chu kỳ kiểm tra

| Loại nguồn | `check_every` | Lý do |
|---|---|---|
| Bảng giá, khuyến mãi công bố | 1 ngày | Thay đổi thường xuyên, ảnh hưởng trực tiếp câu trả lời |
| Locator | 7 ngày | Thêm / bớt trạm dần dần |
| Chính sách bảo hành, thuế phí | 7 ngày | Ít đổi nhưng rủi ro cao khi sai |
| Owner manual, spec sheet | 30 ngày | Đổi theo đời xe |

### 3.3 Diff

| Dạng dữ liệu | Cách diff | `diff_summary` |
|---|---|---|
| Văn bản | Căn theo `section_path`; trong mỗi mục so sánh đoạn (difflib trên câu đã chuẩn hóa). Báo mục thêm / bỏ / sửa | "Sửa 2 mục: <mục> (<câu cũ> → <câu mới>), …" — dạng chuỗi, nội dung lấy từ diff |
| Bảng | Ghép dòng theo khóa logic (`version_key`, `attribute`, `fee_type`, `entity_id`, …). Báo dòng thêm / bỏ / đổi giá trị kèm % thay đổi | "VF 9 Eco: <giá cũ> → <giá mới> (<±x%>)" |
| Locator | Ghép theo `entity_id` của nguồn; so sánh trường đổi (địa chỉ, giờ mở cửa, `charging_status` không tính là thay đổi nội dung) | "Hà Nội: +<n> trạm sạc ô tô, −<n> showroom xe máy điện" |

`diff_summary` do code sinh từ diff có cấu trúc, không nhờ LLM tóm tắt (tránh tóm tắt sai). LLM chỉ được dùng để viết thêm một câu mô tả tùy chọn, gắn nhãn `generated`.

### 3.4 Conflict check

| Quy tắc | Hành động |
|---|---|
| Giá đổi > 10% hoặc thông số đổi với cùng đời xe | Đánh dấu `high_impact` trong đề xuất, yêu cầu reason khi approve |
| Chính sách bảo hành giảm quyền lợi (thời hạn / km giảm) | `high_impact` |
| Bản mới có `effective_date` sớm hơn bản hiện hành | Chặn: có thể là tài liệu cũ đăng lại; cần Admin xác nhận |
| Bản mới không có `effective_date` | Cảnh báo; câu trả lời sau này sẽ nói "không rõ ngày hiệu lực" |
| Near-duplicate với tài liệu thuộc family khác | `review_items(data_conflict)` riêng; không tự gộp, không tự xóa |
| Nguồn `secondary` mâu thuẫn với `official` | Giữ `official` cho tool; ghi conflict để người xem |

---

## 4. Regression gate

### 4.1 Chạy gì

`updates/regression_gate.py` chạy trên snapshot ứng viên, so với snapshot active, cùng commit, config, model:

1. Retrieval eval (BM25, dense, hybrid) trên **bộ dev cố định** + bộ câu cập nhật (§4.3).
2. Agent eval rút gọn trên các câu thuộc `task_group` bị ảnh hưởng bởi family thay đổi (vd. đổi bảng giá → nhóm `price`, `compare`).
3. Kiểm tra tool tất định: chạy lại bộ test bảng kỳ vọng của tool trên dữ liệu mới; với bảng đã đổi, kỳ vọng được cập nhật trong bộ câu cập nhật.

Bộ `test` **không** dùng cho gate (giữ nguyên để báo cáo cuối khóa không bị tuning gián tiếp).

### 4.2 Ngưỡng (chốt trước khi chạy lần đầu, lưu trong config)

```yaml
regression:
  max_recall_drop: 0.03          # hybrid Recall@5 trên bộ dev, tuyệt đối
  max_mrr_drop: 0.03
  abstain_to_answer: 0           # câu kỳ vọng abstain mà thành answer
  min_citation_valid_rate: 0.95
  max_task_success_drop: 0.05    # agent, trên nhóm bị ảnh hưởng
  update_questions_must_pass: true
```

Kết quả: `pass` / `fail` + bảng chi tiết, lưu vào `snapshots.eval_summary` và payload đề xuất. `fail` không chặn cứng: Admin có thể approve với reason (vd. câu dev đã lỗi thời vì chính sách đổi), nhưng hành động này được đánh dấu trong audit và dashboard.

### 4.3 Câu hỏi cập nhật

Mỗi kịch bản thay đổi dữ liệu trong bộ synthetic có câu hỏi riêng kỳ vọng **giá trị mới**: "Giá VF 9 Eco hiện tại?" phải trả giá của trang mới, và cùng câu hỏi với `as_of` trước ngày đổi phải trả giá cũ. Bộ synthetic tạo phiên bản giá đổi từ trang VF 9 đã cào (ghi `source_tier = synthetic`), không dùng giá bịa cho mẫu chưa có dữ liệu. Đây là cách kiểm tra "chunk cũ không lẫn vào truy vấn bản hiện hành" của tuần 2 và yêu cầu tuần 5.

---

## 5. Luồng tạo nội dung

Tạo FAQ hoặc bài so sánh mẫu xe có citation, theo đúng chuỗi của chương trình tuần 5: brief → bằng chứng → outline → người chỉnh / duyệt → bản nháp có citation → kiểm tra → duyệt xuất bản.

### 5.1 Luồng

```text
Admin: tạo brief ─► POST /content
 {type: "faq"|"comparison", topic, models[], audience, must_cover[], length}
 │
 ├─ 1. evidence: content/brief.py gọi tools (search_docs, compare_specs, document_versions …)
 │      theo loại nội dung — dùng lại tool của agent, không truy cập DB riêng
 ├─ 2. outline: LLM đề xuất mục + bằng chứng dự kiến cho từng mục
 │      → review_items(generated_content, draft), rev 1
 ├─ 3. NGƯỜI sửa outline (thêm/bớt/sắp lại mục, đổi brief) → rev mới
 │      bấm "viết nháp"
 ├─ 4. draft: LLM viết từng mục chỉ từ bằng chứng của mục đó, citation [n]
 ├─ 5. checks tự động (§5.3) → gắn vào payload
 ├─ 6. NGƯỜI sửa nội dung → rev mới → checks chạy lại
 ├─ 7. submit → in_review → approve (rev cụ thể)
 └─ 8. publish → nội dung xuất bản (§5.4)
```

Mỗi bước LLM dùng prompt có version (`configs/prompts/content_outline.v1.md`, `content_draft.v1.md`) và được ghi trace như một câu hỏi agent (`origin = content`).

### 5.2 Brief

| Trường | Ví dụ |
|---|---|
| `type` | `comparison` |
| `topic` | "So sánh VF 9 Eco và VF 9 Plus cho gia đình 6–7 người ở Hà Nội" |
| `models` | `["VF 9 Eco", "VF 9 Plus"]` |
| `audience` | Người mua lần đầu |
| `must_cover` | giá và phí cố định, quãng đường WLTP, số chỗ, trang bị khác biệt |
| `length` | ~600 từ |

### 5.3 Kiểm tra tự động

| Kiểm tra | Cách làm | Mức |
|---|---|---|
| Citation hợp lệ | Mọi `[n]` trỏ tới nguồn trong evidence | Chặn submit |
| Câu không có citation | Câu chứa số / khẳng định thông số mà không có `[n]` | Chặn submit |
| Số liệu khớp nguồn | Như post-check của agent ([AGENT-TOOLS §3.3](AGENT-TOOLS.md#33-post-check-code-sau-loop)) | Chặn submit |
| Nguồn còn hiện hành | Mọi nguồn thuộc snapshot active và đang hiệu lực | Chặn publish (nếu snapshot đổi sau khi duyệt → phải duyệt lại) |
| Phủ `must_cover` | Mỗi mục trong `must_cover` có ít nhất một đoạn đề cập | Cảnh báo |
| Ngoài phạm vi | Có nội dung tư vấn vay / chẩn đoán an toàn | Cảnh báo |
| Nguồn phụ | Có dùng `source_tier=secondary` | Cảnh báo, hiển thị rõ trong bài |

### 5.4 Xuất bản

- Nội dung đã xuất bản được lưu thành `documents` với `content_origin = 'approved_generated'`, `source_tier = 'generated'`, `doc_type = faq | comparison_article`, kèm `review_id` và `rev` trong metadata; được hiển thị cho người dùng trong UI (mục "Bài viết").
- **Không dùng làm bằng chứng.** `search_docs` loại `approved_generated` khỏi tập bằng chứng, để hệ thống không trích dẫn chính nội dung mình sinh ra như nguồn đã xác minh. Citation trong bài trỏ về nguồn gốc.
- Khi một nguồn mà bài viết trích dẫn được thay bằng phiên bản mới (snapshot đổi), worker gắn cờ bài viết `stale` và tạo `review_items` để Admin cập nhật hoặc gỡ.

---

## 6. Audit

- Mọi chuyển trạng thái, kích hoạt snapshot, rollback, override gate đều ghi `audit_log` (ai, khi nào, đối tượng, `rev`, diff tóm tắt, lý do).
- `audit_log` chỉ insert. Không route nào sửa hay xóa.
- UI tab "Nguồn & snapshot" hiển thị lịch sử snapshot với người kích hoạt, gate, đề xuất liên quan; tab "Hàng đợi duyệt" hiển thị lịch sử từng item.
- Câu hỏi audit phải trả lời được bằng một truy vấn: "Ai duyệt giá VF 9 mới, khi nào, dựa trên diff nào, gate ra sao?" → `audit_log` ⋈ `review_items` ⋈ `review_revisions` ⋈ `snapshots`.

---

## 7. Rollback

```text
Admin: chọn snapshot đích (thường là parent của active) ─► POST /snapshots/{id}/activate {reason}
 ├─ 1. kiểm tra: snapshot đích tồn tại, status ∈ {retired}, đủ embedding cho embedding_model hiện tại
 ├─ 2. transaction: active → retired; đích → active; activated_at/by; audit_log(action=rollback, reason)
 ├─ 3. API reload retriever (LiveRetrievers.reload) — BM25 build lại từ snapshot đích
 ├─ 4. smoke check: 5 câu cố định qua search + tool → so với kết quả lưu của snapshot đích
 └─ 5. các đề xuất source_update đang mở được đánh dấu cần build lại ứng viên
```

- Không xóa dữ liệu của snapshot vừa bị retired; có thể kích hoạt lại.
- Nhất quán: chunk, embedding, dòng bảng đều theo `doc_id` ∈ snapshot ([DATA-MODEL §6](DATA-MODEL.md#6-snapshot-và-phát-hành)), nên đổi snapshot là đổi đồng thời mọi thứ.
- Bài viết đã xuất bản trích nguồn không còn trong snapshot active → gắn `stale` như §5.4.
- Yêu cầu bảo hành đã duyệt không bị ảnh hưởng; payload lưu `policy_doc_id` tại thời điểm tạo.
- Demo tuần 5: duyệt bảng giá mới → câu hỏi trả giá mới → rollback → câu hỏi trả giá cũ → audit hiển thị cả hai sự kiện.
