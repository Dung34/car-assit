# Nguồn phí lăn bánh (`fee_rules`) — chờ đăng ký và duyệt

Tra ngày 2026-11-18. Phí lăn bánh lưu vào bảng `fee_rules` (dữ liệu có cấu trúc). Tool lăn bánh
(`src/tools/costs.py`) cộng các khoản bằng code; khoản chưa có dòng nguồn sẽ báo "chưa gồm".
Văn bản gốc có thể ingest thêm vào corpus để `search_docs` trích dẫn, nhưng không lấy số từ RAG.

**Đã xác minh** nghĩa là đã đọc con số trong văn bản gốc (bản Công báo có lớp chữ).
**Đọc từ ảnh** nghĩa là văn bản gốc chỉ có bản scan: đã render trang thành ảnh và đọc bảng bằng
mắt (không OCR hàng loạt). Các dòng này ghi `from_image: true`; người duyệt cần đối chiếu lại với
trang gốc.

## 1. Văn bản đang hiệu lực tại 2026-11-18

| `fee_type` | Văn bản | Hiệu lực | Trạng thái | URL văn bản gốc |
|---|---|---|---|---|
| `registration_tax` | Nghị định 51/2025/NĐ-CP (sửa điểm c khoản 5 Điều 8 Nghị định 10/2022/NĐ-CP) | 01/03/2025 → hết 28/02/2027 | Đã xác minh | https://congbaocdn.chinhphu.vn/CongBaoCP/VanBan/2025/3/44397/55344-1-2025493-49451-2025-nd-cp.pdf |
| `plate_fee` | Thông tư 155/2025/TT-BTC (thay Thông tư 60/2023/TT-BTC) | từ 01/01/2026 | Đã xác minh | https://congbaocdn.chinhphu.vn/180507251028987904/2026/1/19/155signed-17688179776971709387288.pdf |
| `compulsory_insurance_1y` | Nghị định 67/2023/NĐ-CP, Phụ lục I | từ 06/09/2023 | Đã xác minh | https://congbaocdn.chinhphu.vn/CongBaoCP/VanBan/2023/9/40096/46430-1-20231017-101867-2023-nd-cp.pdf |
| `road_maintenance_fee_1y` | Nghị định 364/2025/NĐ-CP (thay Nghị định 90/2023/NĐ-CP) | từ 01/01/2026 | Đọc từ ảnh (Phụ lục I, trang 15–16) | https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/01/364-ndcp.signed.pdf |
| `inspection_fee` | Quyết định 1838/QĐ-BXD (giá tối đa dịch vụ kiểm định, miễn kiểm định lần đầu) | từ 26/10/2026 | Đã xác minh (có lớp chữ) | https://moc.gov.vn/Images/FileVanBan/BXD_1838-Q%C4%90-BXD_26102026.pdf |
| `inspection_certificate_fee` | Thông tư 156/2025/TT-BTC (lệ phí cấp giấy chứng nhận kiểm định) | từ 01/01/2026 | Đọc từ ảnh (Công báo số 25, trang 5–6) | https://congbaocdn.chinhphu.vn/180507251028987904/2026/1/21/156btcsigned-17689882631501236800531.pdf |

Văn bản sửa đổi đã kiểm tra:
- Nghị định 220/2026/NĐ-CP (sửa Nghị định 67/2023, hiệu lực 01/07/2026) chỉ sửa phần bảo hiểm công
  trình xây dựng. Toàn văn không có 437.000/794.000, nên Phụ lục I về xe cơ giới giữ nguyên.
- Nghị định 202/2026/NĐ-CP (theo báo chí): ô tô điện chạy pin nộp lệ phí trước bạ 0% đến hết
  31/12/2030, hiệu lực từ 01/03/2027. Chưa đọc văn bản gốc. Cần nạp trước 01/03/2027.
- Thông tư 117/2026/TT-BTC (theo cổng Chính phủ): miễn một số khoản lệ phí cho công dân số qua
  VNeID, có dẫn chiếu Thông tư 155/2025. Chưa đọc văn bản gốc.

## 2. Con số đã đọc trong văn bản gốc

**Lệ phí trước bạ** (Nghị định 51/2025, Điều 1):
> "c) Ô tô điện chạy pin: Kể từ ngày Nghị định này có hiệu lực thi hành đến hết ngày 28 tháng 02
> năm 2027: nộp lệ phí trước bạ lần đầu với mức thu là 0%".

**Lệ phí cấp mới chứng nhận đăng ký và biển số** (Thông tư 155/2025, Biểu mức thu, đồng/lần/xe):

| Mục | Khu vực I | Khu vực II |
|---|---:|---:|
| I.1 Xe ô tô, trừ điểm 2 và 3 (vd. xe tải, van chở hàng) | 350.000 | 100.000 |
| I.2 Xe ô tô chở người từ 9 chỗ trở xuống (bao gồm cả xe con pick-up) | 14.000.000 | 140.000 |

Khu vực I là Hà Nội và TP.HCM, gồm mọi xã, phường thuộc thành phố, **trừ đặc khu trực thuộc
cấp tỉnh**. Khu vực II là các tỉnh, thành còn lại, cộng với các đặc khu ở khu vực I (Điều 4
khoản 2).

**Bảo hiểm bắt buộc TNDS** (Nghị định 67/2023, Phụ lục I, mục A, phí 1 năm **chưa gồm VAT**):

| Mục | Phí (đồng) |
|---|---:|
| IV.1 Xe ô tô không kinh doanh vận tải dưới 6 chỗ | 437.000 |
| IV.2 Xe ô tô không kinh doanh vận tải từ 6 đến 11 chỗ | 794.000 |
| IV.5 Xe vừa chở người vừa chở hàng (Pickup, minivan) | 437.000 |
| V.1 Xe kinh doanh vận tải dưới 6 chỗ theo đăng ký | 756.000 |
| VI.1 Xe ô tô chở hàng (xe tải) dưới 3 tấn (không tách kinh doanh/không kinh doanh) | 853.000 |

Doanh nghiệp bảo hiểm được tăng hoặc giảm tối đa 15% theo lịch sử bồi thường (theo cổng Chính
phủ, chưa trích điều khoản).

## 3. Con số đọc từ ảnh scan

**Phí sử dụng đường bộ** (Nghị định 364/2025, Phụ lục I, mục 1, nghìn đồng):

| Hàng | Loại xe | 1 tháng | 12 tháng |
|---|---|---:|---:|
| 1 | Xe chở người đến 8 chỗ (không kể chỗ người lái) không kinh doanh vận tải | 130 | 1.560 |
| 2 | Xe chở người đến 8 chỗ kinh doanh vận tải; xe tải, xe chuyên dùng khối lượng toàn bộ dưới 4.000 kg; xe buýt | 180 | 2.160 |

Theo ghi chú của Phụ lục, năm thứ 2 tính bằng 92% và năm thứ 3 bằng 85% mức một tháng. Thời gian
tính phí bắt đầu từ khi đăng kiểm. Văn bản **không ghi riêng xe pick-up**. Quyết định team
(2026-11-18): **giả định** VF Wild đăng kiểm là ô tô tải pick-up, khối lượng toàn bộ dưới 4.000 kg,
nên tạm áp hàng 2 (2.160.000 đ/12 tháng). Cần sửa khi có giấy chứng nhận kiểm định của VF Wild.

**Đăng kiểm xe mới** (hai khoản, hai văn bản, tách thành hai `fee_type` từ migration 0014):

- `inspection_fee` = 54.500 đ: QĐ 1838/QĐ-BXD, Biểu giá STT 1 "Cấp giấy chứng nhận kiểm định, tem
  kiểm định đối với xe cơ giới … được miễn kiểm định lần đầu"; giá tối đa, **chưa gồm VAT**.
- `inspection_certificate_fee` = 40.000 đ/giấy: TT 156/2025, Điều 1 (Số TT 4); Điều 3 bỏ mức giảm
  50% cho ô tô dưới 10 chỗ. Lệ phí, không VAT.

Giả định: xe mua mới được miễn kiểm định lần đầu (Thông tư 47/2024/TT-BGTVT: xe chưa qua sử dụng,
nộp hồ sơ dưới 2 năm kể từ năm sản xuất; theo trang tư vấn luật, chưa đọc văn bản gốc). Nếu phải
kiểm định thì giá là STT 22 (xe chở người đến 8 chỗ năng lượng sạch, 272.700 đ) hoặc STT 12 (xe tải
2 trục dưới 4.000 kg năng lượng sạch, 300.000 đ), chưa nạp.

`moc.gov.vn` không gửi chứng chỉ trung gian (GlobalSign RSA OV SSL CA 2018): trình duyệt mở được,
Python/curl thì không. Máy chưa có `raw/fees/vn-inspection-price--qd-1838-2026.pdf` cần tải bằng trình duyệt.

## Khoản nào đổi theo nơi đăng ký

- **Biển số**: khu vực I (Hà Nội, TP.HCM, trừ đặc khu) 14.000.000 đ; nơi khác 140.000 đ (ô tô
  chở người ≤ 9 chỗ). Đây là khoản duy nhất hiện khác giữa các tỉnh: VF 8 Eco lăn bánh ở Hà Nội
  914.140.650 đ, ở Đà Nẵng 900.280.650 đ.
- **Trước bạ**: xe điện chạy pin 0% ở mọi tỉnh đến hết 28/02/2027 (NĐ 51/2025). Với xe xăng, mức
  thu do từng tỉnh quyết (10–15%); nếu sau này xe điện tính theo tỉ lệ của xe xăng thì phải nạp
  dòng `registration_tax` theo `region`.
- Phí đường bộ, TNDS, đăng kiểm: mức chung toàn quốc.

## 4. Quyết định đã chốt (2026-11-18)

1. **Nguồn:** `official_uri(..., government=True)` nhận thêm `chinhphu.vn` và subdomain (commit
   `353ba64`).
2. **Phân loại xe (`vehicle_class`)**, khóa chung cho mọi khoản phí, suy ra từ số chỗ:
   `passenger_lt6` (VF 3, VF 5, VF 6, VF 7, VF 8…), `passenger_6_9` (VF 9 6–7 chỗ, MPV 7,
   Limo Green), `pickup` (VF Wild), `cargo_van` (EC Van). TNDS của van chở hàng tính theo tải
   trọng: EC Van tải 650 kg nên áp mục VI.1 (dưới 3 tấn).
3. **Không dùng `condition`.** Trường hợp đặc biệt tách thành `vehicle_class`/`region` riêng khi
   cần. Hiện chỉ nạp mức cho xe cá nhân, không kinh doanh vận tải. Chưa nạp: xe kinh doanh vận
   tải, đặc khu thuộc Hà Nội/TP.HCM (áp mức khu vực II), miễn lệ phí công dân số (TT 117/2026).
4. **VAT:** `fee_rules` lưu đúng số văn bản (chưa VAT). Tool `estimate_on_road_cost` trả mỗi khoản
   một số đã gồm VAT và ghi một lần trong `assumptions`: giá xe vinfastvn đã gồm VAT; TNDS và giá
   dịch vụ đăng kiểm cộng 10% (`VAT_RATE`, `VAT_FEE_TYPES` trong `src/tools/costs.py`); thuế, phí,
   lệ phí còn lại không chịu VAT.
5. **Loại xe tự suy:** tool lấy `vehicle_class` từ nhóm xe trong catalog (`VEHICLE_CLASS_BY_GROUP`,
   ngoại lệ VF 9 ở `VEHICLE_CLASS_BY_MODEL`), người dùng không phải chọn.

## 5. Bundle đã tạo (chờ duyệt)

Mỗi văn bản một file `reviewed/fees/<doc_id>.yaml` (`reviewed_by: chua-duyet`); dòng nào cũng có
`source_locator = <URL Công báo>#page=N` và câu nguồn. Manifest: `manifest/fee_regulations.yaml`.
Test `tests/unit/test_fee_bundles.py` chạy các dòng qua `on_road_items`.

| fee_type | region | vehicle_class | calc | giá trị | valid_from | valid_to |
|---|---|---|---|---:|---|---|
| registration_tax | * | cả 4 lớp | rate_of_price | 0 | 2025-03-01 | 2027-02-28 |
| plate_fee | hanoi, hcmc | passenger_lt6, passenger_6_9, pickup | fixed_vnd | 14.000.000 | 2026-01-01 | |
| plate_fee | * | passenger_lt6, passenger_6_9, pickup | fixed_vnd | 140.000 | 2026-01-01 | |
| plate_fee | hanoi, hcmc | cargo_van | fixed_vnd | 350.000 | 2026-01-01 | |
| plate_fee | * | cargo_van | fixed_vnd | 100.000 | 2026-01-01 | |
| compulsory_insurance_1y | * | passenger_lt6, pickup | fixed_vnd | 437.000 | 2023-09-06 | |
| compulsory_insurance_1y | * | passenger_6_9 | fixed_vnd | 794.000 | 2023-09-06 | |
| compulsory_insurance_1y | * | cargo_van | fixed_vnd | 853.000 | 2023-09-06 | |
| road_maintenance_fee_1y | * | passenger_lt6, passenger_6_9 | fixed_vnd | 1.560.000 | 2026-01-01 | |
| road_maintenance_fee_1y | * | cargo_van, pickup | fixed_vnd | 2.160.000 | 2026-01-01 | |
| inspection_fee | * | cả 4 lớp | fixed_vnd | 54.500 | 2026-10-26 | |
| inspection_certificate_fee | * | cả 4 lớp | fixed_vnd | 40.000 | 2026-01-01 | |

Nạp bằng `python -m scripts.tool_data sync` (đăng ký 6 văn bản rồi nạp bundle). Lệnh lẻ:

```bash
python -m scripts.tool_data import --bundle ../../data/team-4.1/reviewed/fees/<doc_id>.yaml --reviewed-by <tên>
```

Trước 01/03/2027 cần nạp mức trước bạ theo Nghị định 202/2026/NĐ-CP (0% đến hết 2030).
