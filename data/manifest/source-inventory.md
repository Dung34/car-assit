# Phân loại tài liệu nguồn và cách xử lý

Cập nhật 2026-11-12, đối chiếu DB local (chunk config `03375488`, có mask PII) và file trên máy.
File gốc nằm ở `data/team-4.1/raw/` (git bỏ qua). Danh mục xe và nhóm: bảng `vehicle_models` trong DB, bản export [registry.yaml](../registry/registry.yaml).

Trạng thái: **Đã ingest** là đã có chunk và vector trong DB local. **Chưa có file** là có manifest
nhưng file chưa có trên máy. **Chờ OCR** là chưa đọc được chữ. **Chưa có** là chưa có tài liệu.

## 1. Loại tài liệu

| Loại | `doc_type` | Đã ingest | Chunk | Trạng thái chung |
|---|---|---:|---:|---|
| Hướng dẫn sử dụng | `manual` | 13 cuốn | 13.604 | 11 HTML + President, EB 10 (PDF). 4 HTML chưa có file, 3 PDF chờ OCR |
| Sổ bảo hành | `warranty_policy` | 20 sổ | 813 | 17 sổ ô tô + 3 sổ xe buýt EB 6/8/10 |
| Chính sách bảo hành chung | `warranty_policy` | 1 | 33 | Đã ingest |
| Dịch vụ bảo dưỡng, sửa chữa | `service_policy` | 2 | 30 | Đã ingest |
| Trang xe vinfastvn (giá, màu, thông số) | `vehicle_profile` | 15 trang | 535 | Đã ingest; giá cũng nạp vào bảng tool |
| Hình trong tài liệu | bảng `figures` | 2.915 hình | 374 | Chỉ hình có chú giải mới có chunk `figure_caption` |

Tổng (không tính 3 sổ pin xe máy điện, ngoài phạm vi ô tô): 51 tài liệu, 15.015 chunk. DB local
vẫn còn 3 sổ đó (54 tài liệu, 15.093 chunk).

## 2. Dữ liệu dạng bảng cho tool

Không vào index tìm kiếm; đọc qua tool từ snapshot đã duyệt.

| Dữ liệu | Số dòng | Nguồn | Tool |
|---|---:|---|---|
| Showroom | 332 | Locator VinFast | `find_location` |
| Xưởng dịch vụ | 427 | Locator VinFast | `find_location` |
| Trạm sạc | 6.534 | Locator VinFast | `find_location` |
| Trạm đổi pin | 10.785 | Locator VinFast | `find_location` |
| Phiên bản, giá niêm yết | 15 trang xe | vinfastvn | `get_vehicle_info`, `estimate_on_road_cost` |
| Chính sách bán hàng | 30 mục trong manifest | `sales_policies.yaml` | `document_versions` |

## 3. Cách xử lý theo dạng nguồn

| Case | Dạng nguồn | Nhận biết | Cách xử lý | Rủi ro chính |
|---|---|---|---|---|
| A | HTML qua API `omapi` | API trả `html` theo mục | `scripts.fetch_om`, gộp `.html`, `OmHtmlParser`, chunker `structured`; hình: chú giải là bảng sau hình | Icon thành `[biểu tượng]`; chữ trong ảnh không đọc được |
| B | PDF có chữ thật | Trung vị ≥ 30 từ mỗi trang | `StructuredPDFParser`, chunker `structured`; hình: cắt PNG, ghép chú giải bằng code, **không dùng VLM** | Header/footer khác nhau giữa các file; số liệu sát mép lặp ≥ 3 trang bị xóa nhầm |
| C | PDF mất chữ | Trung vị dưới 30 từ mỗi trang | Render trang, OCR, đối chiếu mẫu, kiểm tra tay trang số liệu | Đọc sai nhưng câu vẫn trôi chảy (`xuống/xưởng`) |
| D | Trang web chặn truy cập tự động | Lỗi 403 từ Cloudflare | Chủ dự án lưu HTML từ trình duyệt, chuyển sang Markdown | Có giá trị tại một thời điểm; cần ghi ngày lưu |

Mọi nguồn đi qua bước mask PII trước khi chunk (`processing_version …-pii-v8`). Xem quy tắc ở mục 6.

## 4. Tài liệu theo từng xe

| Xe | Nhóm | Đời | Hướng dẫn | Bảo hành | Trang vinfastvn |
|---|---|---|---|---|---|
| VF 2 | MINICAR | 2026 | A, **đã ingest** | **Chưa có** | Đã ingest |
| VF 3 | MINICAR | 2026 | A, **đã ingest** | Đã ingest | Đã ingest |
| VF 5 | SUV | 2026 | A, **đã ingest** | Đã ingest | Đã ingest |
| VF 6 | SUV | 2026 | A, **đã ingest** | Đã ingest | Đã ingest |
| VF 7 | SUV | 2026 | A, **đã ingest** | Đã ingest | Đã ingest |
| VF 8 | SUV | 2026 | A, **đã ingest** | Đã ingest | Đã ingest (2 trang: VF 8, VF 8 The All New) |
| VF 9 | SUV | 2026 | A, **đã ingest** | Đã ingest | Đã ingest |
| VF e34 | SUV | 2024 | A, **đã ingest** | **Chưa có** (chỉ có ở trang chung) | — |
| Lạc Hồng 900 LX | SUV | 2026 | A, **đã ingest** (thiếu ảnh 6 hình) | Đã ingest | — |
| Minio Green | MINICAR | 2026 | A, **chưa có file** | Đã ingest | Đã ingest |
| Herio Green | SUV | 2026 | A, **chưa có file** | Đã ingest | Đã ingest |
| Nerio Green | SUV | 2026 | A, **chưa có file** | Đã ingest | Đã ingest |
| Limo Green | MPV | 2026 | A, **đã ingest** | Đã ingest | Đã ingest |
| VF MPV 7 | MPV | 2026 | A, **đã ingest** | Đã ingest | Đã ingest |
| VF EC VAN | VAN | 2026 | A, **chưa có file** | Đã ingest | Đã ingest |
| Fadil | CUV | 2019 | C, chờ OCR | Đã ingest | — |
| LUX A2.0 | SEDAN | 2019 | C, chờ OCR (108 trang) | Đã ingest | — |
| LUX SA 2.0 | SUV | 2019 | C, chờ OCR (218 trang) | Đã ingest | — |
| President V8 | SUV | 2020 | B, **đã ingest** (184 trang) | Đã ingest | — |
| VF Wild | PICKUP | — | **Chưa có** | **Chưa có** | Đã ingest (chưa có trong danh mục) |
| EB 6 / EB 8 / EB 10 | E-BUS | 2021 | EB 10: B, **đã ingest**; EB 6/8: **chưa có** | Đã ingest cả 3 | — |

Xe máy điện nằm ngoài phạm vi (chỉ ô tô). HDSD Theon không còn trong DB.

## 5. Tài liệu chung

| File | Nội dung | Trạng thái | Xử lý |
|---|---|---|---|
| `shared-warranty-policy-vi--2026-11-06.md` | Chính sách bảo hành chung | Đã ingest | `model: null`. Câu hỏi về xe cụ thể ưu tiên sổ của xe đó; hai nguồn khác nhau thì nêu cả hai |
| `shared-repair-service-vi--2026-11-06.md` | Dịch vụ sửa chữa | Đã ingest | `model: null`. Không có số ngày cam kết và bảng giá, không được suy đoán |
| `shared-maintenance-service-vi--2026-11-06.md` | Dịch vụ bảo dưỡng | Đã ingest | `model: null`, kèm link ảnh lịch 10 xe |

## 6. Quy tắc riêng cho từng loại

**Sổ bảo hành và chính sách.** Xe mua trước ngày hiệu lực áp dụng chính sách tại thời điểm mua, nên câu trả lời phải nêu rõ nguồn và có thể cần hỏi ngày mua.

**Hình.** Không gọi VLM (`ingest --skip-figures`). Hình có chú giải đánh số hoặc chú thích bước được một chunk `figure_caption` gồm chữ nguồn; `figures.chunk_id` trỏ tới chunk đó. Hình không có chú giải (87%) chỉ lưu ảnh, không tìm được.

**Mask PII khi ingest.** Đang mask cả số công khai trong tài liệu nguồn: 52 chunk / 34 tài liệu có hotline 1800/1900 thành `<HOTLINE>` (gồm tổng đài 1900 23 23 89), 99 chunk có `<PHONE>`. Index `03375488` vì vậy không trả lời được số tổng đài. **Chờ chốt** có loại trừ số công khai của doanh nghiệp khỏi bước mask hay không. App đang ghim `CHUNK_CONFIG_HASH=2b6fa32c` (chưa mask).

**Metadata chung.** Không điền `effective_date` bằng ngày thu thập. Chưa rõ đời xe thì để `model_year: null`.

## 7. Việc còn thiếu

| Việc | Người thực hiện |
|---|---|
| Chốt quy tắc mask PII cho số công khai (hotline, số showroom) | Chủ dự án |
| Tải HDSD HTML Herio Green, Nerio Green, Minio Green, EC Van (`fetch_om`) | Claude, sau khi được đồng ý |
| Tải ảnh 6 hình còn thiếu của Lạc Hồng 900 LX (`fetch_om --images-only`) | Claude, sau khi được đồng ý |
| Xác nhận `VF 8 The All New` với `VF 8 Thế hệ mới` có phải một xe, nhóm nào | Chủ dự án |
| Xác nhận thêm `VF Wild` (PICKUP) và `EBus` (E-BUS) vào danh mục | Chủ dự án |
| Link sổ bảo hành VF 2, VF e34 | Chủ dự án |
| Chọn công cụ OCR cho Fadil, LUX A2.0, LUX SA 2.0 | Chủ dự án |
