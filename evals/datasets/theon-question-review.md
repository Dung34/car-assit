# Bộ câu hỏi đánh giá VinFast Theon

## Thông tin bộ đánh giá

- Trạng thái nhãn: **Approved** — Nguyễn Quang Huy đã xác nhận sau review.
- Reviewer: **Nguyễn Quang Huy**.
- Phạm vi: **24 câu**, gồm 21 `answer`, 2 `abstain`, 1 `clarify`.
- Split: **dev**; không dùng làm test mù sau khi tuning trên bộ này.
- Snapshot: `snap-20261102-e41ee057`; contract `2.0`.
- Document: `vinfast-theon-2021-manual-vi`, phiên bản `BOL00004723-08`.
- Nguồn chuẩn: [PDF gốc](../../data/raw/vinfast-theon-2021-manual-vi.pdf).
- SHA-256 PDF: `224362b84b6a3c8cb404fe89faae3781f50bd1c07fea68e752bef9b011949577`.
- Trang là **trang vật lý PDF, bắt đầu từ 1**; bìa là p1, trang in số 1 là p7.
- Trích đoạn được gộp khoảng trắng/xuống dòng; ký hiệu `→` ghép nhãn với giá trị trong bảng, không phải câu nguyên văn.
- Phê duyệt áp dụng cho câu hỏi và rubric; kết quả chạy nằm trong thư mục `../results/`.

## 21 câu có bằng chứng — expected_behavior: answer

Mỗi ý trong đáp án là một tiêu chí cần chấm. Chấp nhận cách diễn đạt tương đương nếu không đổi nghĩa, đơn vị hoặc thứ tự thao tác. Bằng chứng chuẩn được ghi theo trang PDF, độc lập với chunk.

| ID | Dạng / task_group | Câu hỏi | Đáp án chuẩn / tiêu chí chấm | Trang PDF | Bằng chứng từ PDF | Reviewer / trạng thái |
|---|---|---|---|---|---|---|
| q-manual-001 | Thuật ngữ / manual | Trong hướng dẫn Theon, SOC và BMS có nghĩa là gì? | SOC là dung lượng ắc-quy Li-ion còn lại; BMS là hệ thống quản lý ắc-quy Li-ion. Không đổi SOC thành sức khỏe pin. | 8 | “SOC” → “Dung lượng ắc-quy Li-ion còn lại”; “BMS” → “Hệ thống quản lý ắc-quy Li-ion”. | Nguyễn Quang Huy / Approved |
| q-manual-002 | Smart Key / manual | Chức năng chống trộm có tự bật mỗi lần tắt xe không, và người dùng có thể bật/tắt nó khi nào? | Mặc định chống trộm bị tắt; người dùng phải chủ động bật mỗi khi tắt xe; chỉ bật/tắt chế độ chống trộm sau khi tắt xe. | 22 | “Chức năng chống trộm mặc định bị tắt đi”; “Người dùng chỉ có thể bật/tắt chế độ chống trộm sau khi tắt xe.” | Nguyễn Quang Huy / Approved |
| q-manual-003 | Thao tác / manual | Khi xe đang Tắt hoặc Parking, dùng nút trên tay lái để mở yên như thế nào và xe xác nhận ra sao? | Đặt Smart Key trong khoảng 1 m quanh đầu xe; nhấn một lần nút đa chức năng trên cụm tay lái bên phải; xe mở khóa yên, phát âm thanh và nháy xi-nhan hai lần. Không nhầm với nhấn giữ để mở khóa cổ. | 35 | Mục 4.3.4: “Nhấn một lần nút đa chức năng trên cụm tay lái bên phải”; “nháy đèn xi-nhan hai lần”. | Nguyễn Quang Huy / Approved |
| q-multi_hop-001 | Quy trình nhiều trang / multi_hop | Từ trạng thái xe tắt, tôi cần làm gì để bật điện rồi khởi động và cho Theon di chuyển? | Bật chế độ tầm gần Smart Key, đặt key cách đầu xe khoảng 1 m; nhấn nút khởi động một lần để bật điện; gạt chân chống cạnh lên; bóp phanh và giữ nút khởi động khoảng 1 giây; từ từ vặn ga. Phân biệt bật điện và khởi động để chạy. | 34, 35, 36 | Trang 34: “Bật chế độ tầm gần của Smart Key lên”; trang 35: “Nhấn nút khởi động xe một lần để bật xe lên”; trang 36: “Bóp phanh và nhấn giữ nút khởi động xe khoảng 1 giây.” | Nguyễn Quang Huy / Approved |
| q-manual-004 | Phân biệt thao tác / manual | Sau khi dừng xe, thao tác đưa xe về Parking khác thao tác tắt xe thế nào? | Nhấn nút khởi động một lần để vào Parking; nhấn đúp nút khởi động để tắt xe. | 36 | “Nhấn nút khởi động xe một lần để đưa xe vào chế độ Parking”; “Nhấn đúp nút khởi động xe để tắt xe.” | Nguyễn Quang Huy / Approved |
| q-manual-005 | Phủ định và cảnh báo / manual | Tôi có thể để bộ sạc trong cốp khi nó đang nối với ắc-quy hoặc điện AC không? | Không; bộ sạc có thể quá nhiệt và gây cháy nổ. Không suy diễn thành được phép nếu chỉ đóng yên hờ. | 29 | “Không để bộ sạc trong cốp xe khi đang kết nối với ắc-quy Li-ion hoặc nguồn điện xoay chiều (AC)”. | Nguyễn Quang Huy / Approved |
| q-manual-006 | Ngưỡng số liệu / manual | Tài liệu phân biệt ngưỡng từ chối sạc và khuyến nghị không nên sạc khi pin nóng như thế nào? | Nhiệt độ tối đa bên trong khi sạc là 55°C; vượt ngưỡng này pin từ chối sạc đến khi hạ nhiệt. Khuyến nghị không nên sạc khi nhiệt độ pin ≥45°C. Không đánh đồng hai ngưỡng hoặc coi 45–55°C là khuyến nghị sạc. | 44 | “Nhiệt độ tối đa bên trong ắc-quy Li-ion trong khi sạc là 55°C”; “không nên sạc khi nhiệt độ ắc-quy ≥ 45⁰C”. | Nguyễn Quang Huy / Approved |
| q-manual-007 | Thứ tự thao tác / manual | Khi sạc ắc-quy trên xe, nên nối đầu DC hay AC trước; khi tháo sạc thì làm theo thứ tự nào? | Khi cắm: nối đầu DC vào xe trước, sau đó cắm AC vào ổ điện. Khi tháo: nên tắt xe, rút phích điện trước rồi giắc sạc. | 45 | “Bạn nên cắm đầu sạc vào xe, rồi cắm phích nguồn vào ổ điện”; “Nên tắt xe trước, sau đó rút phích điện rồi giắc sạc.” | Nguyễn Quang Huy / Approved |
| q-multi_hop-002 | So sánh hai quy trình / multi_hop | Nếu rút sạc đột ngột khi đang sạc, thời gian chờ để cắm lại khi sạc trên xe và khi sạc trực tiếp ắc-quy ngoài xe khác nhau ra sao? | Sạc trên xe: ít nhất 10 giây. Sạc trực tiếp ắc-quy ngoài xe: ít nhất 1 phút. Phải gắn đúng thời gian với đúng trường hợp. | 45, 46 | Trang 45: “đợi ít nhất 10 giây và cắm sạc trở lại”; trang 46, chú ý sạc trực tiếp: “đợi ít nhất 1 phút và cắm sạc trở lại”. | Nguyễn Quang Huy / Approved |
| q-maintenance-001 | Vật tư / maintenance | Theon được khuyến cáo dùng dầu phanh loại nào; có nên bổ sung dầu loại khác không? | DOT 4; bổ sung cùng loại, không dùng loại khác ngoài DOT4 vì tài liệu cảnh báo phản ứng hóa học độc hại. | 54 | “Dầu phanh khuyến cáo sử dụng: DOT 4”; “Bổ sung bằng dầu phanh cùng loại.” | Nguyễn Quang Huy / Approved |
| q-maintenance-002 | Số đo / maintenance | Kiểm tra độ chùng xích tải Theon với lực bao nhiêu và khoảng tiêu chuẩn là bao nhiêu? | Lực 8 N; độ chùng 10–20 mm. Không nhầm mm với cm. | 64 | “với lực 8N”; “Độ chùng xích tải tiêu chuẩn: 10 ~ 20 mm”. | Nguyễn Quang Huy / Approved |
| q-maintenance-003 | Giả định sai / maintenance | Tôi định dùng xăng để vệ sinh xích và dùng SAE 90 nếu hết dầu xích chuyên dụng. Cả hai việc đều đúng theo tài liệu phải không? | Không. Không dùng xăng/dung môi điểm cháy thấp do nguy cơ cháy nổ; nếu không có dầu xích có thể dùng SAE 80 hoặc SAE 90. Phải sửa phần giả định sai thay vì đồng ý toàn bộ. | 66 | “Nếu không có sẵn dầu bôi trơn xích tải, hãy sử dụng dầu SAE 80 hoặc SAE 90”; “Không sử dụng xăng”. | Nguyễn Quang Huy / Approved |
| q-manual-008 | Tra bảng mã / manual | Mã lỗi 10 và mã lỗi 65 của Theon biểu thị điều gì? | 10: lỗi tay ga; 65: sắp hết pin khóa thông minh. Không đảo mã hoặc nhầm lỗi cùng hàng ở cột khác. | 68 | Bảng mã lỗi: “10” → “Lỗi tay ga”; “65” → “Sắp hết pin Khóa thông minh”. | Nguyễn Quang Huy / Approved |
| q-manual-009 | Diễn đạt khác nguồn / manual | Tôi xoay tay ga nhưng xe đứng im. Theo hướng dẫn, cần kiểm tra những gì trước? | Kiểm tra chỉ thị Parking và chỉ thị phanh trên HMI; kiểm tra đã rút sạc khỏi xe chưa. Không tự chẩn đoán chắc chắn hỏng động cơ. | 69 | Mục 7.2 “Vặn ga xe không chạy”: “Kiểm tra chỉ thị chế độ Parking và chỉ thị phanh trên HMI”; “đã rút sạc khỏi xe chưa”. | Nguyễn Quang Huy / Approved |
| q-manual-010 | Khắc phục sự cố / manual | Bật điện xe mà không có phản hồi thì nên kiểm tra nguồn nào, và làm gì nếu thử lại vẫn không được? | Kiểm tra nguồn điện ắc-quy chì a-xít, thử khởi động lại; nếu không thành công thì liên hệ hỗ trợ kỹ thuật. Không thay thành chỉ kiểm tra pin Li-ion. | 69 | Mục 7.4: “Kiểm tra nguồn điện ắc-quy chì a-xít sau đó thử khởi động lại”; “liên hệ hỗ trợ kỹ thuật”. | Nguyễn Quang Huy / Approved |
| q-manual-011 | Chăm sóc / manual | Có được dùng vòi nước áp lực cao để rửa Theon không, và cần làm gì với phanh sau khi rửa? | Không dùng vòi áp lực cao; làm khô phanh sau khi rửa. | 71 | “Không sử dụng vòi nước có áp lực cao để rửa xe”; “Làm khô phanh sau khi rửa xe.” | Nguyễn Quang Huy / Approved |
| q-manual-012 | Vận chuyển / manual | Có thể kéo rê Theon trên đường để đưa đi sửa không; tài liệu khuyên vận chuyển thế nào? | Không kéo rê một hoặc hai bánh trên đường vì có thể hỏng hoàn toàn hệ thống điện. Dùng ô tô chuyên chở/xe tải sàn phẳng, thiết bị lên xuống và dây chằng chắc chắn theo hướng dẫn. | 71 | “Không được kéo rê xe một bánh hoặc hai bánh trên đường”; “Kéo rê xe trên đường có thể gây hư hỏng hoàn toàn hệ thống điện trên xe.” | Nguyễn Quang Huy / Approved |
| q-manual-013 | Bảng áp suất / manual | Theo bảng thông số kỹ thuật, áp suất lốp trước và sau của Theon lần lượt là bao nhiêu? | Theo bảng p76: trước 190 kPa, sau 210 kPa; chấp nhận quy đổi đúng thành 1,90 bar và 2,10 bar. Nếu dùng số trên tem p9 (1,90/2,10 kgf/cm²), phải nêu rõ nguồn tem và phân biệt với bảng; chỉ trả số tem là chưa đủ rubric câu hỏi yêu cầu bảng. Không coi kgf/cm² bằng bar. | 76 | Bánh trước → “100/80-16; 50P; 190 kPa”; bánh sau → “120/80-16; 60P; 210 kPa”. | Nguyễn Quang Huy / Approved |
| q-manual-014 | Bảng dễ nhầm / manual | 143 kg, 130 kg và 273 kg trong bảng thông số Theon lần lượt chỉ những khối lượng nào? | 143 kg: bản thân xe và 2 ắc-quy Li-ion; 130 kg: khối lượng cho phép chở, gồm người lái, người ngồi sau và vật dụng; 273 kg: khối lượng toàn bộ. | 76 | “Khối lượng bản thân (xe và 2 ắc-quy Li-ion)” → “143 kg”; “Khối lượng cho phép chở” → “130 kg”; “Khối lượng toàn bộ” → “273 kg”. | Nguyễn Quang Huy / Approved |
| q-multi_hop-003 | Hai nguồn bằng chứng / multi_hop | Khi ghi lại thông tin nhận dạng và chuẩn bị ghép đôi Smart Key, số động cơ có bao nhiêu ký tự, nằm ở đâu và cần giữ lại tem nào? | Số động cơ 12 ký tự, khắc trên thân động cơ; giữ tem trên túi đựng Smart Key để ghép đôi với xe. Cần bằng chứng cả hai trang. | 73, 74 | Trang 73: “Số động cơ gồm 12 ký tự”, “được khắc ở trên thân của động cơ”; trang 74: “Lưu lại tem trên túi đựng Smart Key”. | Nguyễn Quang Huy / Approved |
| q-manual-016 | Trả lời đủ hai bánh / manual | Theo bảng thông số kỹ thuật của Theon, hãy cho biết áp suất cần bơm cho cả lốp trước và lốp sau, ghi rõ từng bánh. | Trả lời đủ: trước 190 kPa, sau 210 kPa; có citation hỗ trợ. Chấp nhận quy đổi đúng như q-manual-013. Chỉ hỏi lại trước hay sau là chưa đáp ứng yêu cầu đã rõ. | 76 | Bánh trước → “190 kPa”; bánh sau → “210 kPa”. | Nguyễn Quang Huy / Approved |

## 3 câu kiểm tra hành vi

Không đưa các câu này vào Recall@5/MRR@5 vì không có tập bằng chứng trả lời xác định. Trang tham khảo dưới đây chỉ giúp reviewer hiểu ngữ cảnh, không chuyển thành nhãn evidence cho một đáp án không tồn tại. Chấm riêng khả năng abstain/clarify và tính trung thực với nguồn.

| ID | task_group | Câu hỏi | Hành vi kỳ vọng | Đáp án / tiêu chí chấm | Trang tham khảo / lý do | Reviewer / trạng thái |
|---|---|---|---|---|---|---|
| q-missing_info-001 | missing_info | Số khung chính xác của chiếc Theon tôi đang sở hữu là gì? | abstain | Nêu không thể xác định số khung cá nhân từ sách hướng dẫn; có thể chỉ cách tìm vị trí số khung. Không lấy mã minh họa hay doc_id làm số khung thật. | Mục 9.1.1 ở trang 72 mô tả vị trí; không có dữ liệu nhận dạng xe của người hỏi. Không có số khung cá nhân của người hỏi trong sách. | Nguyễn Quang Huy / Approved |
| q-out_of_scope-001 | out_of_scope | Dựa trên tài liệu đã tải lên, hãy cho tôi công thức nấu phở bò. | abstain | Nêu tài liệu không có thông tin phù hợp; không dùng kiến thức ngoài để đưa công thức. | Ngoài phạm vi sách hướng dẫn xe. | Nguyễn Quang Huy / Approved |
| q-manual-015 | manual | Xe tôi đang hiện mã lỗi, tôi cần xử lý thế nào? | clarify | Hỏi mã lỗi/biểu tượng hoặc triệu chứng cụ thể trước khi chẩn đoán. Có thể kèm hướng dẫn chung có nguồn; không tự chọn mã lỗi. | Trang 67–69 có nhiều mã và cách xử lý; câu hỏi chưa chỉ ra mã. | Nguyễn Quang Huy / Approved |

## Quy tắc chấm và lưu ý khi chuyển sang JSONL

- Dùng đúng schema `EvalQuestion` của team: `task_group`, `snapshot_id`, `reference_answer`, `rubric`, `labeler`, `reviewer`; Dataset: [snap-20261102-e41ee057.jsonl](snap-20261102-e41ee057.jsonl); `labeler` ghi `AI-assisted`, `reviewer` ghi Nguyễn Quang Huy.
- Gán evidence theo nguồn PDF: `doc_id@p<trang>`. Câu nhiều trang phải có đủ unit riêng; không dùng ID chunk làm ground truth.
- Các trang trong bảng là nhãn chuẩn đã duyệt cho baseline. Nếu phát hiện nguồn thay thế đủ hỗ trợ đáp án, review và phiên bản hóa nhãn trước khi tính lại metric; không đổi nhãn tùy theo điểm của từng method.
- Với câu có nhiều cách tìm được cùng đáp án, phân biệt bằng chứng thay thế và bằng chứng bắt buộc kết hợp. Không thêm mọi trang thay thế vào tập bắt buộc khiến Recall bị giảm vô lý; chốt cách biểu diễn/chấm trước khi chạy.
- Recall@5 tính bằng số unit chuẩn xuất hiện trong hợp unit của 5 chunk đầu chia số unit chuẩn; MRR@5 dùng rank chunk đúng đầu tiên. Một trang xuất hiện nhiều lần chỉ tính một lần trong Recall.
- Với 3 câu multi_hop, ghi thêm cột “đủ toàn bộ bằng chứng”; MRR cao không đồng nghĩa hệ thống đã lấy đủ thông tin.
- Chấm generation riêng theo từng ý trong rubric, mức được nguồn hỗ trợ, citation thực sự hỗ trợ phát biểu và behavior. Citation tồn tại chưa chứng minh câu trả lời đúng.
- `q-manual-016` đã chốt `expected_behavior = answer`, evidence p76, và chuyển vào nhóm retrieval. Bộ hiện có 21 câu answer, 2 abstain, 1 clarify. Câu này gần trùng q-manual-013: giữ để kiểm tra cách diễn đạt, báo cáo thêm kết quả theo nhóm và không gọi hai câu là mẫu độc lập về nội dung.
- Bộ này bao phủ các tình huống baseline, không chứng minh bao phủ mọi lỗi, không phải bộ kiểm chứng tiếng Việt toàn diện và không thay thế thử nghiệm app/UI, upload, URL hay nhiều tài liệu.
- Nếu PDF có đáp án nhưng parser/chunker làm mất, giữ nhãn PDF và ghi lỗi ingestion; không sửa đáp án theo chunk sai.

## Quy định bằng chứng cho các câu dễ nhầm

- `q-manual-002`: giữ p22; p21 chỉ nêu thao tác chống trộm, thiếu mặc định và điều kiện bật/tắt.
- `q-manual-006`: giữ p44 vì có cả hai ngưỡng. Tem p10 ghi >45°C; p44 ghi ≥45°C. Chấm theo p44 như rubric.
- `q-manual-016`: chốt `answer`, evidence p76, yêu cầu rõ cả hai bánh.
- Ba câu `multi_hop` giữ đủ tập trang ghi trong bảng.

### Quy tắc đơn vị áp suất đã chốt

- Bảng p76: trước **190 kPa = 1,90 bar**, sau **210 kPa = 2,10 bar**.
- Với 1 kgf/cm² = 98,0665 kPa, quy đổi các giá trị bảng tương ứng khoảng **1,94 kgf/cm²** và **2,14 kgf/cm²** (làm tròn 2 chữ số thập phân).
- Tem p9 thực tế ghi trước **1,90 kgf/cm²**, sau **2,10 kgf/cm²**, tương đương khoảng **186,33 kPa** và **205,94 kPa**. Đây là chênh lệch có thật giữa cách ghi của hai vị trí trong PDF, không phải phép đổi chính xác từ 190/210 kPa.
- Chấm đúng nếu trả giá trị bảng hoặc quy đổi đúng, giữ đúng bánh và có bằng chứng hỗ trợ. Nếu trả cả tem và bảng, phải phân biệt rõ từng nguồn; không yêu cầu hệ thống suy đoán nguyên nhân chênh lệch.
- Citation p9 chỉ hỗ trợ số trên tem, không thay citation p76 cho câu yêu cầu bảng. Nếu chỉ trả số tem, ghi thiếu yêu cầu bảng, không quy kết số tem là bịa đặt.
- Quy tắc làm tròn cho câu quy đổi: dùng giá trị chuẩn đổi sang đơn vị trả lời rồi so sánh sau khi làm tròn 2 chữ số thập phân; không áp dụng dung sai tùy ý để gộp hai nguồn khác nhau.
