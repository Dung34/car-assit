# Kiểm chứng trích tự động từ brochure

| PDF | Phương pháp | Trang PDF | Khớp | Thiếu | Khác | Thừa |
|---|---|---:|---:|---:|---:|---:|
| vf2-brochure-vi--v1 | Lớp chữ PDF | 2 | 8 | 0 | 0 | 0 |
| vf3-brochure-vi--2026-06 | OCR | 9 | 8 | 0 | 0 | 0 |
| vf5-brochure-vi--2026-04 | Lớp chữ PDF | 12 | 8 | 0 | 0 | 0 |
| vf6-brochure-vi--2026-05 | Lớp chữ PDF | 11 | 16 | 0 | 0 | 0 |
| vf-mpv7-brochure-vi--2026-02 | Lớp chữ PDF | 7 | 8 | 0 | 0 | 0 |
| vf7-brochure-vi--2026-04 | Lớp chữ PDF | 13 | 22 | 0 | 0 | 0 |
| vf8-brochure-vi--2026-02 | Lớp chữ PDF | 18 | 16 | 0 | 0 | 0 |
| vf8-new-gen-brochure-vi--2026-05 | Lớp chữ PDF | 6 | 8 | 0 | 0 | 0 |
| vf9-brochure-vi--v1 | Lớp chữ PDF | 14 | 16 | 0 | 0 | 0 |
| **Tổng** | | | 110 | 0 | 0 | 0 |


Đối chiếu theo tài liệu, tên phiên bản và mã trường. Một dòng khớp khi giá trị
số hoặc khoảng, đơn vị, chu trình đo và trang nguồn đều khớp với
[`brochures.yaml`](brochures.yaml). VF 7 Plus và Plus AWD có dòng quãng đường
ghi “Cập nhật sau” trong PDF, nên không phát sinh hai giá trị này.

Chạy với Tesseract 5.3.4 và model `vie+eng`. Hai lần chạy cho báo cáo và bundle
giống nhau. Kiểm thử thiếu Tesseract trả mã 1, báo thiếu 8 trường của VF 3 và
vẫn trích được 102 trường từ PDF có lớp chữ.

Nhánh trích tự động sinh bundle ứng viên để review. Các con số trên đo độ khớp
trên chín PDF đã có bản đối chiếu. Chạy lại từ `app/team-4.1` sau khi tải brochure
(`python -m scripts.scrape brochures`): `python -m scripts.extract_brochure_auto` (cần Poppler
`pdftotext` và Tesseract 5 với `vie`, `eng`; `--tesseract` nếu ngoài PATH).
