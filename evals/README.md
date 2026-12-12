# evals — Car Assistant

[Evaluation guidelines](../docs/course/EVALUATION.md) · [Quickstart](../docs/QUICKSTART.md)

Dataset/rubric đã được Nguyễn Quang Huy duyệt. Retrieval đã chấm; generation Hybrid đã chạy đủ 24 câu, điểm nội dung/citation đã được Nguyễn Quang Huy review và chấp thuận.

- Báo cáo evaluation tuần 1.
- [Failure analysis](results/REVIEW-NOTES.md).
- [Bảng chấm 24 câu và output](results/generation-review.md).
- [Dataset đã duyệt](datasets/snap-20261102-e41ee057.jsonl).

Không sửa artifact của team khác nếu chưa thống nhất.

```text
evals/
├── datasets/<snapshot_id>.jsonl                       # Bộ câu hỏi, mỗi dòng một EvalQuestion
└── results/runs/<snapshot_id>__<method>__<config_hash>.jsonl   # Run file do scripts.run_retrieval ghi
```

Snapshot mẫu dùng chung khi phát triển: `snap-20261102-e41ee057` (sách hướng dẫn VinFast Theon, 127 chunk), tạo theo [Quickstart](../docs/QUICKSTART.md).

## Bộ câu hỏi

Mỗi dòng là một `EvalQuestion` ([evaluation.py](../src/domain/evaluation.py)). Ví dụ trên snapshot mẫu (đã kiểm tra hợp lệ):

```json
{"id": "q-manual-001", "question": "Áp suất lốp trước và sau của xe Theon là bao nhiêu?", "task_group": "manual", "snapshot_id": "snap-20261102-e41ee057", "expected_behavior": "answer", "reference_answer": "Lốp trước 190 kPa, lốp sau 210 kPa.", "rubric": ["Nêu đúng áp suất lốp trước", "Nêu đúng áp suất lốp sau"], "evidence": [{"doc_id": "vinfast-theon-2021-manual-vi", "page": 76, "quote": "100/80-16; 50P; 190 kPa"}], "split": "dev", "labeler": "D", "reviewer": "B"}
{"id": "q-manual-002", "question": "Khởi động xe bằng chìa khóa thông minh như thế nào?", "task_group": "manual", "snapshot_id": "snap-20261102-e41ee057", "expected_behavior": "answer", "reference_answer": "Mang chìa khóa trong bán kính khoảng 1 m, nhấn nút đa chức năng để mở khóa, rồi nhấn nút khởi động.", "rubric": ["Nêu bước mở khóa", "Nêu bước bật xe"], "evidence": [{"doc_id": "vinfast-theon-2021-manual-vi", "page": 35}], "split": "dev", "labeler": "D", "reviewer": "B"}
{"id": "q-missing_info-001", "question": "Xe Theon đi được bao nhiêu km sau một lần sạc đầy?", "task_group": "missing_info", "snapshot_id": "snap-20261102-e41ee057", "expected_behavior": "abstain", "split": "dev", "labeler": "D", "reviewer": "B"}
```

| Trường | Quy tắc |
|---|---|
| `id` | `q-<task_group>-<3 số>`, vd. `q-manual-001`, `q-missing_info-001` |
| `task_group` | `manual`, `compare`, `price`, `warranty`, `maintenance`, `multi_hop`, `missing_info`, `out_of_scope` |
| `snapshot_id` | Snapshot câu hỏi được gán nhãn trên (`processed/snapshot.json`) |
| `expected_behavior` | `answer`, `clarify` hoặc `abstain` |
| `evidence[].page` | PDF: **thứ tự trang trong file PDF** (số trang của trình xem PDF), không phải số in trên trang; sách Theon lệch 6 trang |
| `evidence[].section` | Markdown: tên heading cấp 1, thay cho `page` |
| `evidence[].quote` | Tùy chọn: câu gốc copy nguyên văn để reviewer đối chiếu |
| `evidence` | Để rỗng với câu `abstain` |

Evidence so theo **trang/mục**, không theo chunk: hit khớp khi `evidence_units` của chunk chứa `<doc_id>@p<trang>` (PDF) hoặc `<doc_id>@s<mục>` (Markdown). Nhờ vậy đổi chunk size không làm hỏng nhãn.

## Chạy retrieval

Từ thư mục gốc repo (đã tạo dữ liệu theo Quickstart):

```bash
python -m scripts.run_retrieval \
    --questions evals/datasets/snap-20261102-e41ee057.jsonl \
    --vector-store pg
```

Chạy `bm25`, `dense`, `hybrid_rrf` theo `configs/base.yaml`, mỗi method một run file trong `results/runs/`. `--methods bm25` chạy không cần API key; bỏ `--vector-store pg` thì dense dùng file cache `.npz`, không cần DB.

## Run file

Mỗi dòng là một `RunRecord`:

```json
{"qid": "q-manual-001", "method": "hybrid_rrf", "snapshot_id": "snap-20261102-e41ee057", "config_hash": "b78f0058", "hits": [{"rank": 1, "chunk_id": "vinfast-theon-2021-manual-vi#5c941c6d#00098", "doc_id": "vinfast-theon-2021-manual-vi", "score": 0.032266458495966696, "evidence_units": ["vinfast-theon-2021-manual-vi@p58"]}], "latency_ms": 10}
```

(Ví dụ chỉ giữ hit đầu; file thật có đủ `top_k` hit.)

- Mỗi câu hỏi một record, kể cả câu `abstain` (tự loại khi tính Recall@5/MRR@5).
- `hits` tối đa `top_k` (mặc định 5). Recall@5/MRR@5: so `hits[].evidence_units` với `evidence` của câu hỏi, theo [Evaluation guidelines](../docs/course/EVALUATION.md#retrieval).
- `config_hash` đổi khi đổi `top_k`, `rrf_k`, `candidates` hoặc model embedding, nên kết quả cũ không bị ghi đè.
- Câu lỗi API không được ghi (không tính là miss); khi đó file có đuôi `.partial.jsonl` và lệnh trả exit code 1. Không dùng file `.partial` để báo cáo.
