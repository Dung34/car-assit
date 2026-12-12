# Fixture retrieval

Dữ liệu **giả lập** (không phải nội dung tài liệu VinFast thật), prefix `fx-`, cho unit test của tokenizer, BM25 và RRF. Schema `Chunk` theo [DATA-CONTRACT](../../../docs/DATA-CONTRACT.md); fixture dùng chung giữa các module vẫn ở [`../contract/`](../contract/README.md).

`chunks.jsonl` gồm 28 chunk, 6 tài liệu. Mỗi tài liệu tiếng Việt có một bản tiếng Anh song song: cùng nội dung, cùng trang hoặc mục, cùng thứ tự `seq` (vd. `manual-vi#…#00004` và `manual-en#…#00004` đều là AUTO HOLD).

| `doc_id` | Ngôn ngữ | Loại | Trường hợp cần test |
|---|---|---|---|
| `fx-vf6-2025-manual-vi` | vi | PDF, có trang | Chữ in hoa, viết tắt (TPMS, AUTO HOLD), số thập phân dấu phẩy (2,3 bar) |
| `fx-vf6-2025-manual-en` | en | PDF, có trang | Bản tiếng Anh của manual; số thập phân dấu chấm (2.3 bar) |
| `fx-vf6-warranty-vi` | vi | Markdown, chỉ `section_path` | Số có dấu chấm nghìn (160.000 km), câu hỏi bảo hành |
| `fx-vf6-warranty-en` | en | Markdown, chỉ `section_path` | Số có dấu phẩy nghìn (160,000 km) |
| `fx-vf6-2025-maintenance-vi` | vi | PDF, có trang | Mốc km gần giống nhau (12.000 / 24.000) |
| `fx-vf6-2025-maintenance-en` | en | PDF, có trang | Bản tiếng Anh của lịch bảo dưỡng |

Dùng cặp song song để kiểm tra: thuật ngữ giữ nguyên (AUTO HOLD, TPMS) khớp cả hai ngôn ngữ; query tiếng Việt không khớp bản tiếng Anh với BM25 (dense nên khớp được).
