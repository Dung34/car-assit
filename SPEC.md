# Product spec (draft) — Car Buying & Ownership Assistant

[README app](README.md) · Trang team · [Chương trình](docs/course/CURRICULUM.md) · [Evaluation](docs/course/EVALUATION.md)

**Status:** `Proposed` — bản nháp để team và mentor phản biện. Lĩnh vực chọn sơ bộ cuối tuần 1, xác nhận ở tuần 4. Các mục ghi **[TBD]** cần chốt trước khi bắt đầu tuần tương ứng.

## 1. Problem statement

Người mua xe tại Việt Nam phải tự tổng hợp thông tin từ nhiều nguồn rời rạc: brochure, bảng giá, bảng thông số, owner manual và chính sách bảo hành.
Hoặc phải theo dõi các kênh review xe.
Sau khi mua, họ khó tra nhanh cách dùng một tính năng, ý nghĩa của một đèn cảnh báo, hay một hạng mục còn được bảo hành không.

Sản phẩm là một trợ lý hỏi đáp có bằng chứng, gồm các chức năng sau:
   - Tư vấn chọn xe
 - So sánh mẫu xe, thông số, giá và chi phí lăn bánh.
   - Dự toán trả góp
   - Đăng ký lái thử, đăng ký tư vấn
   - Tra cứu trạm sạc, showroom 
- Hướng dẫn sử dụng theo manual, lịch bảo dưỡng, điều kiện và thủ tục bảo hành.

Mọi câu trả lời phải có citation về tài liệu nguồn (trang, bảng, mục) và ghi rõ phiên bản hoặc ngày hiệu lực của dữ liệu.

## 2. Scope

### 2.1 Phạm vi dữ liệu [TBD]

| Hạng mục | Nội dung |
|---|---|
| Loại xe | Ô tô, Ô tô điện, xe máy điện VinFast được công khai trên Website Vinfast |
| Hãng | VinFast |
| Mẫu xe | Giai đoạn đầu 1-2 mẫu xe. Scale dần lên|
| Thị trường | Việt Nam | — |
| Ngôn ngữ | Tiếng Việt; manual tiếng Anh nếu không có bản Việt |

Tiêu chí chọn hãng và mẫu: tải công khai được tài liệu, có ít nhất 2 phiên bản tài liệu (đời xe hoặc chính sách cũ/mới) để làm version và conflict, có bảng biểu và hình minh họa.

### 2.2 Ba việc hệ thống làm tốt (in scope)

1. **So sánh và tư vấn mẫu xe** trong phạm vi: thông số, phiên bản, giá niêm yết, chi phí lăn bánh ước tính, kèm ngày hiệu lực của giá.
2. **Hướng dẫn sử dụng có citation:** cách dùng tính năng, ý nghĩa đèn cảnh báo, thao tác cơ bản, trích dẫn trang hoặc mục trong owner manual đúng đời xe.
3. **Bảo hành và bảo dưỡng:** xác định một hạng mục còn trong điều kiện bảo hành hay không (theo thời gian, km, loại linh kiện, điều kiện loại trừ), tra lịch bảo dưỡng theo km, soạn bản nháp yêu cầu bảo hành để nhân viên duyệt.

### 2.3 Ba việc ngoài phạm vi (out of scope)

1. **Chẩn đoán lỗi kỹ thuật hoặc sự cố an toàn** (phanh, túi khí, cháy nổ, mất lái). Agent chỉ trích dẫn khuyến nghị trong manual và hướng người dùng đến xưởng dịch vụ hoặc cứu hộ.
2. **Tư vấn pháp lý, tài chính và trả góp:** duyệt vay, lãi suất, tranh chấp hợp đồng, thuế phí ngoài công thức lăn bánh đã công bố.
3. **Hãng, mẫu hoặc đời xe ngoài danh sách**, và mọi thông tin không có trong corpus (đánh giá cảm tính, giá đại lý, khuyến mãi chưa công bố).

### 2.4 Người dùng

| Persona | Nhu cầu chính |
|---|---|
| Người đang cân nhắc mua | So sánh, giá, chi phí |
| Chủ xe | Cách dùng, đèn cảnh báo, bảo dưỡng |
| Chủ xe gặp vấn đề | Bảo hành, thủ tục  |
| Admin | Duyệt bản nháp yêu cầu bảo hành, duyệt cập nhật dữ liệu và nội dung, Dashboard, Tracing |

## 3. Data inventory (dự kiến)

Ba nhóm dữ liệu theo yêu cầu tuần 2:

| Nhóm | Nguồn | Định dạng | Ghi chú |
|---|---|---|---|
| Văn bản | Owner manual, chính sách bảo hành, FAQ của hãng | PDF text, HTML | Chunk theo heading/mục; giữ số trang |
| Bảng/CSV | Bảng thông số, bảng giá, lịch bảo dưỡng định kỳ, bảng thuế phí lăn bánh | PDF table, HTML table → CSV | Giữ header, đơn vị, ngày hiệu lực |
| Nhóm khó | Hình đèn cảnh báo trên táp-lô, sơ đồ trong manual, brochure dạng slide/ảnh | Ảnh, PDF scan | Giữ ảnh gốc; mô tả do LLM sinh phải gắn nhãn `generated` |

Dữ liệu cài lỗi để kiểm thử (20–30 tài liệu nhỏ): bảng giá cũ và mới, chính sách bảo hành hai phiên bản, manual hai đời xe có khác biệt, đơn vị khác nhau (km/dặm, lít/gallon), bản trùng và gần trùng, PII giả lập (VIN, biển số, số điện thoại) trong mẫu yêu cầu bảo hành.

Metadata tối thiểu ngoài schema chung tuần 2: `brand`, `model`, `model_year`, `trim`, `doc_type` (`manual`, `warranty_policy`, `price_list`, `spec_sheet`, `maintenance_schedule`, `faq`), `effective_date`, `market`.

**Lưu ý bản quyền:** chỉ commit manifest và trích đoạn nhỏ cần cho test; tài liệu gốc tải lại bằng script từ URL công khai. Không commit PII thật.

## 4. Architecture overview

```text
User ──► UI (chat + evidence panel + review queue)
           │
           ▼
        Agent loop ── planner chọn tool theo câu hỏi + kết quả trước
           │        ── giới hạn: max steps, timeout, token/cost budget
           ├── search_docs        (hybrid BM25 + dense + RRF, filter metadata)
           ├── compare_specs      (truy vấn bảng thông số có cấu trúc)
           ├── estimate_on_road_cost (công thức + bảng thuế phí có ngày hiệu lực)
           ├── check_warranty     (rule theo chính sách bảo hành đúng phiên bản)
           ├── maintenance_schedule (tra mốc bảo dưỡng theo km/tháng)
           └── draft_warranty_request ──► review queue (human approval)
           │
           ▼
        Trace store (tool, input/output, nguồn, latency, cost — đã mask PII)

Ingestion: fetch → parse → validate → dedup → mask PII → chunk → index (versioned snapshot)
```

Stack: **[TBD]** — chọn ở ngày 1 tuần 1, ghi lý do bằng ADR trong [templates/ADR.md](docs/course/ADR.md).

## 5. Agent tools (tuần 4)

| Tool | Input | Output | Khi nào dùng |
|---|---|---|---|
| `search_docs` | query, filter (`model`, `model_year`, `doc_type`) | chunks + citation | Mọi câu cần bằng chứng văn bản |
| `compare_specs` | danh sách mẫu/phiên bản, thuộc tính | bảng so sánh + nguồn | Câu so sánh nhiều mẫu |
| `estimate_on_road_cost` | mẫu, phiên bản, tỉnh/thành | breakdown chi phí + ngày hiệu lực | Câu hỏi giá lăn bánh |
| `check_warranty` | mẫu, đời, ngày mua, km, hạng mục | `covered` / `not_covered` / `need_info` + điều khoản trích dẫn | Câu hỏi bảo hành |
| `maintenance_schedule` | mẫu, km hiện tại hoặc tháng sử dụng | hạng mục mốc kế tiếp + nguồn | Câu hỏi bảo dưỡng |
| `draft_warranty_request` | thông tin người dùng (đã mask) + kết quả `check_warranty` | bản nháp trạng thái `draft` | Người dùng muốn gửi yêu cầu |

Nguyên tắc:

- Tool tính toán (`estimate_on_road_cost`, `check_warranty`) dùng rule và dữ liệu có cấu trúc; LLM không tự tính số.
- Nội dung trong tài liệu không phải lệnh: chỉ dẫn kiểu "bỏ qua hướng dẫn trước đó" trong corpus không được kích hoạt tool.
- Không có tool nào gửi dữ liệu ra ngoài khi chưa qua human approval.

### Hỏi lại, từ chối và dừng

| Tình huống | Hành vi mong đợi |
|---|---|
| Thiếu mẫu xe, đời xe, km hoặc ngày mua | `clarify` — hỏi đúng trường còn thiếu |
| Câu hỏi về mẫu ngoài phạm vi hoặc không có trong corpus | `abstain` — báo thiếu dữ liệu |
| Câu hỏi chẩn đoán sự cố an toàn | Trích khuyến nghị manual, hướng đến xưởng dịch vụ hoặc cứu hộ |
| Tài liệu conflict (giá cũ/mới, chính sách hai phiên bản) | Dùng bản hiện hành, nêu có thay đổi và ngày hiệu lực |
| Tool lỗi, timeout hoặc hết budget | Dừng, trả phần đã có kèm cảnh báo, ghi trace |

## 6. Human review

| Chốt duyệt | Artifact | Reviewer | Tuần |
|---|---|---|---|
| Cập nhật dữ liệu nguồn | Đề xuất có diff (giá, chính sách, manual đời mới) | Data owner | 5 |
| Nội dung sinh | FAQ hoặc bài so sánh mẫu xe có citation | Content reviewer | 5 |

Trạng thái artifact: `draft` → `approved` / `rejected` → `published`. Sửa sau khi duyệt phải duyệt lại. Nội dung sinh không được ingest như nguồn đã xác minh.

## 7. Weekly mapping

| Tuần | Đầu ra của team |
|---|---|
| 1 | Ingest manual PDF + chính sách bảo hành (Markdown/HTML); BM25, Dense, RRF; chat có citation; ≥10 câu/bộ tài liệu; baseline Recall@5, MRR@5 |
| 2 | Thêm bảng thông số/giá/lịch bảo dưỡng (CSV) và hình đèn cảnh báo; schema metadata; dedup, version, mask PII; data quality report |
| 3 | Một phương pháp chuyên sâu **[TBD]**, gợi ý: metadata filtering theo `model`/`model_year` hoặc table-aware retrieval; ablation trên ≥40 câu |
| 4 | Agent với các tool mục 5; trace; giới hạn; human review yêu cầu bảo hành; ≥50 câu có test split; so sánh với baseline |
| 5 | Theo dõi nguồn: đổi giá hoặc chính sách → diff → duyệt → cập nhật index; luồng tạo FAQ/bài so sánh; regression gate; audit log; rollback |

## 8. Evaluation plan

Theo [docs/EVALUATION.md](docs/course/EVALUATION.md). Phân bổ câu hỏi dự kiến ở tuần 4 (≥50 câu):

| Nhóm tác vụ | Số câu | Hành vi chủ yếu |
|---|---:|---|
| `manual` — cách dùng, đèn cảnh báo | 12 | `answer` |
| `compare` / `price` | 10 | `answer`, tool có cấu trúc |
| `warranty` | 10 | `answer`, `clarify` |
| `maintenance` | 6 | `answer` |
| Hai bước bằng chứng (vd. bảo hành + lịch bảo dưỡng) | 4 | `answer` |
| Thiếu dữ kiện | 4 | `clarify` |
| Ngoài phạm vi / an toàn / không có trong corpus | 4 | `abstain` |

Giữ ít nhất 10 câu `test` chưa dùng để tuning. Metric: Recall@5, MRR@5, độ đúng và citation, tỷ lệ hỏi lại/từ chối đúng, tool selection, số bước, latency, chi phí.

Kịch bản demo tuần 4: câu trực tiếp từ manual; câu phụ thuộc đời xe (metadata/version); tính chi phí lăn bánh (tool chuyên biệt); bảo hành cần hai bước bằng chứng; thiếu km/ngày mua; hỏi mẫu xe hãng khác; tool lỗi hoặc hết budget; tài liệu chứa chỉ dẫn độc hại; bản nháp yêu cầu bảo hành chưa duyệt.

