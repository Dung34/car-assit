# Độ phủ thông số brochure và đối chiếu HDSD

Tám trường ưu tiên gồm dài, rộng, cao, trục cơ sở, gầm không tải, công suất, mô-men và quãng đường. Khoảng giá trị tính là có nguồn. Phiên bản trống nghĩa là bảng có một cột và không ghi tên phiên bản.

| Mẫu | Tài liệu | Phiên bản trong bảng | Độ phủ | Thiếu | Trường đối chiếu được |
|---|---|---|---:|---|---|
| VF 2 | vf2-brochure-vi--v1 | — | 8/8 | — | ground_clearance, height, length, motor_power_max, wheelbase, width |
| VF 3 | vf3-brochure-vi--2026-06 | — | 8/8 | — | ground_clearance, height, length, motor_power_max, wheelbase |
| VF 5 | vf5-brochure-vi--2026-04 | — | 8/8 | — | ground_clearance, height, length, motor_power_max, motor_torque_max, wheelbase |
| VF 6 | vf6-brochure-vi--2026-05 | ECO | 8/8 | — | ground_clearance, height, length, motor_power_max, wheelbase |
| VF 6 | vf6-brochure-vi--2026-05 | PLUS | 8/8 | — | ground_clearance, height, length, motor_power_max, wheelbase |
| VF MPV 7 | vf-mpv7-brochure-vi--2026-02 | — | 8/8 | — | ground_clearance, height, length, motor_power_max, motor_torque_max, wheelbase, width |
| VF 7 | vf7-brochure-vi--2026-04 | Eco | 8/8 | — | ground_clearance, height, length, motor_power_max, wheelbase, width |
| VF 7 | vf7-brochure-vi--2026-04 | Plus | 7/8 | range_km | ground_clearance, height, length, motor_power_max, wheelbase, width |
| VF 7 | vf7-brochure-vi--2026-04 | Plus AWD | 7/8 | range_km | ground_clearance, height, length, wheelbase, width |
| VF 8 | vf8-brochure-vi--2026-02 | ECO | 8/8 | — | ground_clearance, height, length, wheelbase, width |
| VF 8 | vf8-brochure-vi--2026-02 | PLUS | 8/8 | — | ground_clearance, height, length, wheelbase, width |
| VF 8 | vf8-new-gen-brochure-vi--2026-05 | — | 8/8 | — | — |
| VF 9 | vf9-brochure-vi--v1 | ECO | 8/8 | — | ground_clearance, height, length, motor_power_max, wheelbase |
| VF 9 | vf9-brochure-vi--v1 | PLUS | 8/8 | — | ground_clearance, height, length, motor_power_max, wheelbase |

## Chênh lệch cần xác minh

So số cùng trường, đơn vị và chu trình với HDSD HTML có tại máy; so nhãn phiên bản khi cả hai nguồn có nhãn. Dòng lệch là ứng viên cần đối chiếu đời xe, pin, kiểu dẫn động và điều kiện đo. Giá trị ở cả hai nguồn đều được giữ. Trường thiếu cặp số cùng đơn vị hoặc phiên bản chưa rõ có thể cần kiểm tra HDSD thủ công.

- VF 8 All New có bảng riêng và chưa có ánh xạ HDSD. Giữ khoảng 480–500 km NEDC.
- VF 7 Plus và Plus AWD ghi “Cập nhật sau” cho quãng đường.
- VF 3 đọc trực tiếp bảng ảnh trang PDF 9.
- Tên phiên bản giữ theo nguồn, chờ duyệt ánh xạ `version_key` trước khi tích hợp.

| Mẫu | Trường | Brochure | HDSD |
|---|---|---|---|
| VF 7 | length (mm) | 4545 [Eco / Dài x Rộng x Cao (mm) / 4,545 x 1,890 x 1,635.75](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 4550 [Kích thước bên ngoài / Chiều dài xe / 4550](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-0/row-0) |
| VF 7 | width (mm) | 1890 [Eco / Dài x Rộng x Cao (mm) / 4,545 x 1,890 x 1,635.75](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 1893 [Kích thước bên ngoài / Chiều rộng xe / 1893](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-0/row-2) |
| VF 7 | height (mm) | 1635.75 [Eco / Dài x Rộng x Cao (mm) / 4,545 x 1,890 x 1,635.75](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 1590 [Kích thước bên ngoài / Chiều cao xe / 1590](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-0/row-1) |
| VF 7 | length (mm) | 4545 [Plus / Dài x Rộng x Cao (mm) / 4,545 x 1,890 x 1,635.75](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 4550 [Kích thước bên ngoài / Chiều dài xe / 4550](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-0/row-0) |
| VF 7 | width (mm) | 1890 [Plus / Dài x Rộng x Cao (mm) / 4,545 x 1,890 x 1,635.75](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 1893 [Kích thước bên ngoài / Chiều rộng xe / 1893](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-0/row-2) |
| VF 7 | height (mm) | 1635.75 [Plus / Dài x Rộng x Cao (mm) / 4,545 x 1,890 x 1,635.75](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 1590 [Kích thước bên ngoài / Chiều cao xe / 1590](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-0/row-1) |
| VF 7 | length (mm) | 4545 [Plus AWD / Dài x Rộng x Cao (mm) / 4,545 x 1,890 x 1,635.75](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 4550 [Kích thước bên ngoài / Chiều dài xe / 4550](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-0/row-0) |
| VF 7 | width (mm) | 1890 [Plus AWD / Dài x Rộng x Cao (mm) / 4,545 x 1,890 x 1,635.75](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 1893 [Kích thước bên ngoài / Chiều rộng xe / 1893](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-0/row-2) |
| VF 7 | height (mm) | 1635.75 [Plus AWD / Dài x Rộng x Cao (mm) / 4,545 x 1,890 x 1,635.75](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 1590 [Kích thước bên ngoài / Chiều cao xe / 1590](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-0/row-1) |
| VF 7 | ground_clearance (mm) | 190 [Eco / Khoảng sáng gầm xe không tải (mm) / 190](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 184 [Kích thước bên ngoài / Khoảng sáng gầm xe (Không tải trọng) / 184](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-0/row-4) |
| VF 7 | ground_clearance (mm) | 190 [Plus / Khoảng sáng gầm xe không tải (mm) / 190](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 184 [Kích thước bên ngoài / Khoảng sáng gầm xe (Không tải trọng) / 184](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-0/row-4) |
| VF 7 | ground_clearance (mm) | 190 [Plus AWD / Khoảng sáng gầm xe không tải (mm) / 190](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 184 [Kích thước bên ngoài / Khoảng sáng gầm xe (Không tải trọng) / 184](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-0/row-4) |
| VF 7 | motor_power_max (kW) | 150 [Plus / Công suất tối đa (kW) / 150](https://static-cms-prod.vinfastauto.com/statics/shared/10042026-Brochur-%20VF-7.pdf#page=13) | 260 [Động cơ điện / Công suất lớn nhất / VF 7 ECO - 130kW VF 7 PLUS - 260kW](https://om.vinfastauto.com/vi_vn/detail?car=VF7&year=2026#article-1345346/table-4/row-0) |
| VF 8 | ground_clearance (mm) | 162 [ECO / Khoảng sáng gầm xe không tải (mm) / 162](https://storage.googleapis.com/vinfast-data-01/brochure/VF8_Brochure_03022026.pdf#page=18) | 175 [Kích thước bên ngoài / Khoảng sáng gầm xe(không tải) / 175 (CATL Battery) 179 (SDI battery)](https://om.vinfastauto.com/vi_vn/detail?car=VF8&year=2026#article-1375706/table-0/row-4) |
| VF 8 | ground_clearance (mm) | 162 [ECO / Khoảng sáng gầm xe không tải (mm) / 162](https://storage.googleapis.com/vinfast-data-01/brochure/VF8_Brochure_03022026.pdf#page=18) | 179 [Kích thước bên ngoài / Khoảng sáng gầm xe(không tải) / 175 (CATL Battery) 179 (SDI battery)](https://om.vinfastauto.com/vi_vn/detail?car=VF8&year=2026#article-1375706/table-0/row-4) |
| VF 8 | ground_clearance (mm) | 157 [PLUS / Khoảng sáng gầm xe không tải (mm) / 157](https://storage.googleapis.com/vinfast-data-01/brochure/VF8_Brochure_03022026.pdf#page=18) | 175 [Kích thước bên ngoài / Khoảng sáng gầm xe(không tải) / 175 (CATL Battery) 179 (SDI battery)](https://om.vinfastauto.com/vi_vn/detail?car=VF8&year=2026#article-1375706/table-0/row-4) |
| VF 8 | ground_clearance (mm) | 157 [PLUS / Khoảng sáng gầm xe không tải (mm) / 157](https://storage.googleapis.com/vinfast-data-01/brochure/VF8_Brochure_03022026.pdf#page=18) | 179 [Kích thước bên ngoài / Khoảng sáng gầm xe(không tải) / 175 (CATL Battery) 179 (SDI battery)](https://om.vinfastauto.com/vi_vn/detail?car=VF8&year=2026#article-1375706/table-0/row-4) |
| VF 9 | height (mm) | 1697 [ECO / Dài x Rộng x Cao (mm) / 5.119 x 2.254 x 1.697](https://storage.googleapis.com/vinfast-data-01/brochure/VF%209_%20Brochure.pdf#page=14) | 1696 [Kích thước bên ngoài / Chiều cao xe / 1696](https://om.vinfastauto.com/vi_vn/detail?car=VF9&year=2026#article-1372747/table-0/row-1) |
| VF 9 | height (mm) | 1697 [PLUS / Dài x Rộng x Cao (mm) / 5.119 x 2.254 x 1.697](https://storage.googleapis.com/vinfast-data-01/brochure/VF%209_%20Brochure.pdf#page=14) | 1696 [Kích thước bên ngoài / Chiều cao xe / 1696](https://om.vinfastauto.com/vi_vn/detail?car=VF9&year=2026#article-1372747/table-0/row-1) |
| VF 9 | wheelbase (mm) | 3149 [ECO / Chiều dài cơ sở (mm) / 3.149](https://storage.googleapis.com/vinfast-data-01/brochure/VF%209_%20Brochure.pdf#page=14) | 3148 [Kích thước bên ngoài / Khoảng cách trục / 3148](https://om.vinfastauto.com/vi_vn/detail?car=VF9&year=2026#article-1372747/table-0/row-4) |
| VF 9 | wheelbase (mm) | 3149 [PLUS / Chiều dài cơ sở (mm) / 3.149](https://storage.googleapis.com/vinfast-data-01/brochure/VF%209_%20Brochure.pdf#page=14) | 3148 [Kích thước bên ngoài / Khoảng cách trục / 3148](https://om.vinfastauto.com/vi_vn/detail?car=VF9&year=2026#article-1372747/table-0/row-4) |
| VF 9 | ground_clearance (mm) | 174 [ECO / Khoảng sáng gầm xe không tải (mm) / 174](https://storage.googleapis.com/vinfast-data-01/brochure/VF%209_%20Brochure.pdf#page=14) | 194 [Kích thước bên ngoài / Khoảng sáng gầm xe - không tải / VF 9 ECO 194 (Pin SDI) 175 (Pin CATL) VF 9 PLUS 194 (Pin SDI) 175 (Pin CATL)](https://om.vinfastauto.com/vi_vn/detail?car=VF9&year=2026#article-1372747/table-0/row-5) |
| VF 9 | ground_clearance (mm) | 174 [ECO / Khoảng sáng gầm xe không tải (mm) / 174](https://storage.googleapis.com/vinfast-data-01/brochure/VF%209_%20Brochure.pdf#page=14) | 175 [Kích thước bên ngoài / Khoảng sáng gầm xe - không tải / VF 9 ECO 194 (Pin SDI) 175 (Pin CATL) VF 9 PLUS 194 (Pin SDI) 175 (Pin CATL)](https://om.vinfastauto.com/vi_vn/detail?car=VF9&year=2026#article-1372747/table-0/row-5) |
| VF 9 | ground_clearance (mm) | 184 [PLUS / Khoảng sáng gầm xe không tải (mm) / 184](https://storage.googleapis.com/vinfast-data-01/brochure/VF%209_%20Brochure.pdf#page=14) | 194 [Kích thước bên ngoài / Khoảng sáng gầm xe - không tải / VF 9 ECO 194 (Pin SDI) 175 (Pin CATL) VF 9 PLUS 194 (Pin SDI) 175 (Pin CATL)](https://om.vinfastauto.com/vi_vn/detail?car=VF9&year=2026#article-1372747/table-0/row-5) |
| VF 9 | ground_clearance (mm) | 184 [PLUS / Khoảng sáng gầm xe không tải (mm) / 184](https://storage.googleapis.com/vinfast-data-01/brochure/VF%209_%20Brochure.pdf#page=14) | 175 [Kích thước bên ngoài / Khoảng sáng gầm xe - không tải / VF 9 ECO 194 (Pin SDI) 175 (Pin CATL) VF 9 PLUS 194 (Pin SDI) 175 (Pin CATL)](https://om.vinfastauto.com/vi_vn/detail?car=VF9&year=2026#article-1372747/table-0/row-5) |
