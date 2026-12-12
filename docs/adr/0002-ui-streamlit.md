# ADR 0002: Dùng Streamlit cho giao diện tuần 1

- Ngày: 2026-11-02
- Status: Proposed
- Owner và reviewer: E (Minh); reviewer: chưa điền

## Context

Tuần 1 cần UI chạy upload → ingest → hỏi → citation và hiển thị raw chunks của BM25, Dense, RRF ([DATA-CONTRACT](../DATA-CONTRACT.md) mục 6). Team 5 người, 5 ngày, toàn bộ stack là Python.

## Alternatives and trade-offs

| Lựa chọn | Ưu | Nhược |
|---|---|---|
| Streamlit | Python thuần, có sẵn chat/tabs/uploader, dựng nhanh | Ít tùy biến, rerun toàn trang |
| Gradio | Nhanh, có chat sẵn | Layout nhiều cột kém linh hoạt |
| React/Next.js | Linh hoạt, đẹp | Thêm toolchain Node, vượt phạm vi tuần 1 |

## Decision and evidence

Chọn Streamlit, gọi FastAPI qua `httpx` (`ui/client.py`); UI không import code của A/B/C. `streamlit==1.41.1` vì bản >=1.42 yêu cầu starlette mới, xung đột với `fastapi==0.115.6` đã pin. API chạy được với service giả (`USE_FAKES=1`) nên UI không phụ thuộc tiến độ module khác. Kiểm chứng: `tests/unit/test_api_fakes.py` và chạy `streamlit.testing.v1.AppTest` trên `ui/app.py`.

## Consequences, limitations and review triggers

- Review lại nếu cần admin/review queue/dashboard (tuần 4–5) hoặc cần giao diện nhiều người dùng đồng thời.
- Nâng Streamlit khi nâng FastAPI/starlette.
