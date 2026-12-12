# Quy tắc cho AI agent — Car Assistant

Phạm vi: toàn bộ repo — code ở thư mục gốc, dữ liệu ở `data/`, đánh giá ở `evals/`.

## Viết code đơn giản

- **Diff nhỏ nhất đủ giải quyết yêu cầu.** Mỗi dòng thay đổi phải truy được về yêu cầu; không tiện tay refactor code không liên quan (thấy thì ghi chú lại).
- **Không viết trước cho tương lai.** Không thêm method, Protocol, flag CLI, config hay backend mà chưa có code production gọi. Chỉ test gọi tới không đủ lý do để giữ.
- **Không tạo abstraction cho thứ chỉ có một implementation.** Ba dòng lặp lại tốt hơn một helper đoán trước.
- **Một nguồn sự thật.** Hằng số, map (vd. suffix ↔ format), cách đọc config đặt một chỗ rồi import; không copy sang script khác. Config đọc qua `src/core/config.py` (`get_settings()`, `load_*_config`).
- **Kiểm tra ở biên, một lần.** Validate input tại nơi dữ liệu đi vào (parser, CLI, store). Không kiểm tra lại bất biến mà chính code mình vừa tạo ra.
- **Hàm tên `load_*`/`get_*` chỉ đọc**, không gọi API hay ghi DB.
- **Theo pattern có sẵn** trong module gần nhất (tên, cách xử lý lỗi, ngôn ngữ comment). Không thêm dependency mới khi chưa hỏi.

## Không được bỏ để "cho gọn"

Validation dữ liệu nguồn, checksum, khóa/transaction trong `src/storage/`, ghi file atomic, xử lý lỗi che credentials (`SQLAlchemyError`), và các kiểm tra trong `docs/DATA-CONTRACT.md`. Giảm phạm vi, không giảm độ đúng.

## Trước khi xong

- Làm rõ giả định trước khi code; có cách đơn giản hơn thì nói ra.
- Chạy `ruff check .` và `python -m pytest tests/unit -q` (từ thư mục gốc repo, không cần DB).
- Chạy `/simplify` trên diff trước khi mở PR.
