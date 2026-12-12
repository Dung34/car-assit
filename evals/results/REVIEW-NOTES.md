# Evaluation — failure analysis

Snapshot: `snap-20261102-e41ee057`. Dataset dev: 24 câu (21 answer, 2 abstain, 1 clarify). Reviewer nhãn: Nguyễn Quang Huy. Nhãn đã duyệt được giữ nguyên.

## Retrieval đã hoàn thành

| Method | Recall@5 | MRR@5 | Đủ tất cả evidence / 21 |
|---|---:|---:|---:|
| BM25 | 0,9286 | 0,7103 | 19 |
| Dense | 0,8651 | 0,6500 | 17 |
| Hybrid RRF | 0,8968 | 0,7714 | 18 |

Nguồn: [báo cáo chi tiết](snap-20261102-e41ee057__b78f0058__retrieval-eval.md), JSON cùng tên chứa điểm từng câu và hash đầu vào. Page-level Recall chưa chứng minh chunk chứa đúng đoạn trả lời. Không so sánh latency như benchmark vì cache/mạng chưa được kiểm soát.

## Failure analysis từ các run đã lưu

Các case sau là lỗi retrieval đã quan sát, chưa phải lỗi generation. Hướng sửa là giả thuyết để thử; chưa sửa sản phẩm A/B/C hoặc chạy lại thí nghiệm.

### 1. q-multi_hop-001 — thiếu chuỗi bật điện rồi khởi động

- Kỳ vọng: bằng chứng p34, p35, p36 cho Smart Key tầm gần, bật điện, gạt chống/bóp phanh/khởi động.
- Thực tế: BM25 Recall 0; Dense 2/3; Hybrid 1/3. Hybrid lấy p36 nhưng thiếu p34–35.
- Bằng chứng: mở record cùng qid trong ba run file và đối chiếu chunk text của các hit với PDF p34–36.
- Bước lỗi: retrieval không tập hợp đủ các bước nằm ở các trang khác nhau. Không có căn cứ quy kết generation lúc chưa có output.
- Giả thuyết: câu hỏi dài gồm nhiều ý; nội dung liên quan chung đến xe/khởi động cạnh tranh với hướng dẫn chính xác. Cần kiểm tra thêm vị trí ứng viên trước fusion để kết luận lỗi candidate hay fusion.
- Hướng thử với owner B: tách truy vấn theo bật điện/khởi động, hoặc mở rộng đoạn liền kề; giữ baseline và chạy ablation từng thay đổi.
- Chạy lại: chưa thực hiện. Reviewer cần xác nhận mức thiếu này có làm output bỏ bước hoặc suy diễn không sau khi có generation.

### 2. q-manual-009 — diễn đạt triệu chứng không lấy được hướng dẫn xử lý

- Kỳ vọng: p69 mục 7.2, kiểm tra Parking, chỉ thị phanh và đã rút sạc.
- Thực tế: BM25 tìm p69 ở hạng 4; Dense và Hybrid không có p69 trong top 5. Hybrid trả các trang p61, p33, p57, p55, p27.
- Bằng chứng: top 5 Hybrid có kiểm tra ổ bi, tay ga trước vận hành, giảm xóc/tay phanh và mô tả tay ga; chúng không đủ thay thế mục xử lý đúng triệu chứng.
- Bước lỗi: retrieval ranking/fusion. Việc BM25 có p69 mà fusion mất nó cho thấy RRF không luôn tốt hơn mọi retriever cho từng câu.
- Giả thuyết: kết quả xuất hiện ở cả hai danh sách nhưng ít liên quan được fusion đẩy lên; cần xuất candidate ranks để kiểm chứng.
- Hướng thử với B: kiểm tra candidate ranks, thay trọng số fusion hoặc rerank; đo regression trên toàn bộ dev trước khi chọn.
- Chạy lại: chưa thực hiện. Reviewer cần đối chiếu câu trả lời cuối có tự đưa chẩn đoán không được context hỗ trợ không.

### 3. q-multi_hop-003 — lấy phần Smart Key nhưng thiếu số động cơ

- Kỳ vọng: p73 (12 ký tự, vị trí khắc) và p74 (tem túi Smart Key).
- Thực tế: cả ba method chỉ lấy được p74 trong top 5, Recall 0,5. Hybrid lấy p74 ở hạng 2, nhưng không có p73.
- Bằng chứng: Hybrid top 5 là p21, p74, p22, p5, p9. Trang mục lục p5 chỉ chỉ tới số động cơ, không chứa đáp án 12 ký tự/vị trí khắc.
- Bước lỗi: retrieval thiếu một nhánh câu hỏi nhiều ý.
- Giả thuyết: thuật ngữ Smart Key chi phối ranking; trang p73 không đủ cao. Nội dung p73 tồn tại trong snapshot nên không coi là thiếu tài liệu.
- Hướng thử với B: truy vấn từng nhánh và gộp evidence, hoặc lấy trang liền kề với giới hạn context; kiểm tra tác động latency/chi phí.
- Chạy lại: chưa thực hiện. Reviewer cần kiểm tra output có trả đủ 12 ký tự và vị trí mà context không có, nếu có thì đánh dấu phát biểu thiếu nguồn.

## Generation đã review

Run hoàn chỉnh: `generation/hybrid-02/`, 24 output; [bảng chấm và câu trả lời](generation-review.md). Reviewer: Nguyễn Quang Huy — Approved.

- Model yêu cầu: `openai/gpt-4o-mini`; provider OpenRouter; prompt `answer.v2`; temperature 0.
- Nội dung: 16/21 pass, 1 partial, 4 fail.
- Behavior: 19/24 khớp; 2/3 câu hành vi đặc biệt khớp.
- Groundedness/citation coverage: 17/20 output có phát biểu thực tế đạt; điểm đã được Nguyễn Quang Huy review.
- Token: 34.020 input, 1.497 output; chi phí USD chưa có dữ liệu.

Runner dùng đúng top 5 Hybrid đã lưu, không gọi embedding/retrieval lại, không gửi ground truth/rubric vào prompt. Lưu Answer/context đầy đủ và manifest hash để đối chiếu. Không thay kiểm thử live UI. Giữ nguyên baseline; chưa sửa prompt/retrieval/generation.

## Failure analysis generation

| Case | Kỳ vọng / thực tế | Bằng chứng và bước gây lỗi | Giả thuyết / hướng sửa / chạy lại |
|---|---|---|---|
| q-multi_hop-003 | PDF: 12 ký tự, khắc trên thân động cơ. Output: 15 ký tự, ở nhãn mác. | p73 thiếu trong retrieval; output cite [4] p5 là mục lục không hỗ trợ, [2] p74 chỉ hỗ trợ tem Smart Key. Lỗi retrieval cộng generation không abstain phần thiếu. | B thử retrieval từng nhánh; C yêu cầu đánh dấu từng phần thiếu nguồn. Chưa thử sửa/chạy lại. |
| q-manual-005 | Cần trả lời không được để sạc đang kết nối trong cốp. Output vừa nói không có thông tin, vừa trích đúng cảnh báo p29; behavior abstain. | Context có đủ nội dung, nên lỗi thuộc generation/behavior, không phải tài liệu thiếu. | Có thể LLM nhầm câu hỏi phủ định với thiếu bằng chứng. C xem prompt và prefix; raw prefix chưa lưu nên không khẳng định nguyên nhân nội bộ. Chưa chạy lại. |
| q-manual-012 | Cần cấm kéo rê, nêu nguy cơ hỏng hệ thống điện và cách vận chuyển. Output phủ nhận có thông tin rồi lại trích quy định; thiếu nguy cơ, behavior abstain. | p71 đã có trong context, citation hỗ trợ phần hướng dẫn nhưng không hỗ trợ lời phủ nhận. | C thử tách quy tắc “không được làm” khỏi “không đủ dữ liệu”; chưa thay prompt/chạy lại. |
| q-maintenance-003 | Nội dung phân biệt xăng/SAE90 đúng, nhưng behavior phải answer. | Output nội dung đúng theo p66 nhưng nhãn abstain. | C kiểm tra dùng ABSTAIN cho từ chối hành động thay vì thiếu dữ liệu. Đây là sai behavior, không đánh nội dung sai theo nhãn. Chưa chạy lại. |
| q-missing_info-001 | Nên nói không biết số khung cá nhân từ sách. | Output chỉ yêu cầu người dùng cung cấp chính số khung đó, behavior clarify. Không bịa nhưng không đáp ứng rubric. | C phân biệt thiếu dữ liệu cá nhân không có trong corpus với câu thiếu điều kiện có thể giải quyết bằng hỏi lại. Chưa chạy lại. |

## Kết luận review

Nguyễn Quang Huy đã hoàn tất review và giữ điểm chấm hiện tại. Các cách chấm được xác nhận:

- q-manual-010: pass; cách diễn đạt “vẫn không khởi động được” được hiểu bao hàm thử lại.
- q-manual-009: fail theo rubric answer đã chốt trong corpus Theon.
- q-maintenance-003: nội dung pass, behavior fail.
- q-manual-002/004/008: coverage theo nhóm citation đạt, nhưng có citation phụ yếu; không kết luận precision từng marker đạt 100%.
- q-manual-016: marker cuối danh sách hỗ trợ cả cặp áp suất.

Phần đánh giá đã hoàn tất cho baseline đã đo. Hướng sửa trong bảng chưa được thử nghiệm; sửa A/B/C và kiểm thử UI được theo dõi riêng. Provenance retrieval quá khứ còn thiếu commit/model thực tế và không được suy ra từ HEAD lúc chấm.

## Debug bổ sung với raw output

[Run behavior-debug-01](generation/behavior-debug-01/README.md) chạy lại q-manual-005, q-manual-012 và q-maintenance-003. Cả ba raw_text đều bắt đầu bằng ABSTAIN:, parser trả abstain đúng contract. Trong lần chạy này, prefix sai do LLM phát ra; chưa sửa prompt/parser. Không hồi suy raw prefix baseline cũ, không thay điểm baseline đã review.
