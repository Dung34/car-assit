# Fixture contract v1.0

Dữ liệu **giả lập** (không phải nội dung tài liệu VinFast thật), prefix `fx-`, dùng để mỗi module làm song song theo [DATA](../../../docs/DATA.md). Sửa schema thì cập nhật fixture trong cùng PR.

| File | Kiểu | Dùng bởi |
|---|---|---|
| `documents.jsonl` | `Document` | A, B |
| `catalog.json` | danh mục xe `{model, group, aliases}` (dạng `snapshots.catalog`) | nhận diện xe (`test_vehicles`) |
| `chunks.jsonl` | `Chunk` | B (index/search), E (mock API) |
| `retrieved.json` | `list[RetrievedChunk]` | C (generation), E |
| `eval_questions.jsonl` | `EvalQuestion` | D |
| `run_sample.jsonl` | `RunRecord` | D (metric) |
