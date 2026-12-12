# Debug behavior — phản hồi trước parse

Chạy lại riêng 3 câu bằng cùng retrieval Hybrid, prompt answer.v2 và model đã cấu hình; không sửa prompt/parser. Baseline hybrid-02 và điểm đã review được giữ nguyên.

| QID | Prefix raw | Behavior parser | Kết luận lần chạy này |
|---|---|---|---|
| [q-maintenance-003](q-maintenance-003.json) | ABSTAIN: | abstain | LLM đã phát prefix; parser giữ đúng nhãn theo contract. |
| [q-manual-005](q-manual-005.json) | ABSTAIN: | abstain | LLM đã phát prefix; parser giữ đúng nhãn theo contract. |
| [q-manual-012](q-manual-012.json) | ABSTAIN: | abstain | LLM đã phát prefix; parser giữ đúng nhãn theo contract. |

Không đủ dữ liệu để suy ra prefix của baseline cũ. Lần chạy mới xác nhận cơ chế lỗi tái xuất hiện ở cả ba câu, không chứng minh chính xác nguyên nhân bên trong model. Hướng thử tiếp theo cho owner C là làm rõ prompt: từ chối một thao tác bị cấm vẫn là câu trả lời có bằng chứng, khác với abstain do thiếu dữ liệu. Chưa thay prompt hoặc chấm lại toàn bộ baseline.
