# Fixture contract v1.0

Dữ liệu **giả lập** (không phải nội dung tài liệu VinFast thật), prefix `fx-`, dùng để mỗi module làm song song theo [DATA-CONTRACT](../../../docs/DATA-CONTRACT.md). Sửa schema thì cập nhật fixture trong cùng PR.

| File | Kiểu | Dùng bởi |
|---|---|---|
| `documents.jsonl` | `Document` | A, B |
| `chunks.jsonl` | `Chunk` | B (index/search), E (mock API) |
| `retrieved.json` | `list[RetrievedChunk]` | C (generation), E |
| `eval_questions.jsonl` | `EvalQuestion` | D |
| `run_sample.jsonl` | `RunRecord` | D (metric) |
