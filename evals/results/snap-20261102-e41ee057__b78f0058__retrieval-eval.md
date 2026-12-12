# Retrieval evaluation — Theon

Snapshot: `snap-20261102-e41ee057`. Config hash: `b78f0058`.

Bộ dev; báo cáo này chỉ chấm retrieval. Kết quả generation nằm trong [bảng chấm generation](generation-review.md).

| Method | Số câu | Recall@5 | MRR@5 | Đủ evidence | Latency TB (ms) |
|---|---:|---:|---:|---:|---:|
| bm25 | 21 | 0.9286 | 0.7103 | 19 | 0.05 |
| dense | 21 | 0.8651 | 0.6500 | 17 | 1391.86 |
| hybrid_rrf | 21 | 0.8968 | 0.7714 | 18 | 4.86 |

Ba câu abstain/clarify được loại khỏi metric retrieval. Latency chỉ trên câu được chấm, theo run file; không phải benchmark kiểm soát cache/mạng.

## Câu thiếu bằng chứng trong top 5

### bm25

- `q-multi_hop-001`: Recall@5=0.0000; thiếu vinfast-theon-2021-manual-vi@p34, vinfast-theon-2021-manual-vi@p35, vinfast-theon-2021-manual-vi@p36.
- `q-multi_hop-003`: Recall@5=0.5000; thiếu vinfast-theon-2021-manual-vi@p73.

### dense

- `q-multi_hop-001`: Recall@5=0.6667; thiếu vinfast-theon-2021-manual-vi@p34.
- `q-manual-009`: Recall@5=0.0000; thiếu vinfast-theon-2021-manual-vi@p69.
- `q-manual-011`: Recall@5=0.0000; thiếu vinfast-theon-2021-manual-vi@p71.
- `q-multi_hop-003`: Recall@5=0.5000; thiếu vinfast-theon-2021-manual-vi@p73.

### hybrid_rrf

- `q-multi_hop-001`: Recall@5=0.3333; thiếu vinfast-theon-2021-manual-vi@p34, vinfast-theon-2021-manual-vi@p35.
- `q-manual-009`: Recall@5=0.0000; thiếu vinfast-theon-2021-manual-vi@p69.
- `q-multi_hop-003`: Recall@5=0.5000; thiếu vinfast-theon-2021-manual-vi@p73.

## Giới hạn và provenance

q-manual-013 và q-manual-016 gần trùng nội dung; xem thêm điểm theo task_group trong JSON. Page-level match chưa chứng minh chunk chứa đúng đoạn hỗ trợ đáp án.

Commit lúc chấm: `350f3e69b00384da4a9df5cd279b58d45923bc40`; working tree dirty: `True`. Commit/model lúc tạo run chưa được ghi trong RunRecord; cần bổ sung thủ công trước bài nộp. File JSON kèm SHA-256 dataset/run và điểm từng câu.
