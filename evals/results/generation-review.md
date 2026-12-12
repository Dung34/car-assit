# Generation và citation — kết quả đã review

Người chuẩn bị đánh giá: trợ lý AI. Reviewer: **Nguyễn Quang Huy — Approved**. Giữ nguyên nhãn và điểm chấm đã review.

Run: `hybrid-02`; replay top 5 Hybrid đã lưu. Model yêu cầu `openai/gpt-4o-mini`, prompt `answer.v2`, temperature 0. Manifest và từng JSON lưu model phản hồi thực tế, context, usage, latency và hash. Đây là một lần chạy trên dev, không phải test mù hoặc test UI.

## Kết quả

- Nội dung 21 câu answer: **16 pass, 1 partial, 4 fail**.
- Behavior đúng nhãn: **19/24**; riêng 3 câu hành vi: **2/3**.
- Groundedness và citation coverage xét theo toàn output có phát biểu thực tế: **17/20**. Các output chỉ hỏi lại/báo thiếu thông tin không chấm hai metric này.
- Citation structure: 24/24 output vượt kiểm tra ánh xạ marker/chunk/page/quote; 4 output không có citation, nên 24/24 không có nghĩa mọi câu đều có nguồn.
- Citation coverage không phải precision từng marker. Ba câu có citation phụ yếu: q-manual-002, q-manual-004, q-manual-008.
- Tokens: 34020 input, 1497 output. Chi phí USD chưa có dữ liệu, không coi là 0.

Pass = đủ và không sai/mâu thuẫn; partial = thiếu ý nhưng không sai; fail = sai/mâu thuẫn hoặc không đáp ứng. Groundedness xét cả phát biểu phủ nhận tài liệu có thông tin. Citation coverage chấp nhận nhóm marker cùng hỗ trợ một câu/danh sách; trường hợp ranh giới được đánh dấu để reviewer đã xác nhận.

## Bảng chấm 24 câu

| QID | Nội dung | Grounded | Citation coverage | Behavior thực tế / kỳ vọng | Nhận xét |
|---|---|---|---|---|---|
| [q-manual-001](#q-manual-001) | pass | pass | pass | answer / answer | [1] p8 hỗ trợ đủ cả SOC/BMS; [3] p38 chỉ hỗ trợ phần SOC. Chấp nhận khi đọc nhóm citation chung. |
| [q-manual-002](#q-manual-002) | pass | pass | pass | answer / answer | [1] p22 đủ bằng chứng; [2] p21 chỉ nói cách thao tác nút, không chứng minh mặc định/điều kiện tắt xe. Citation phụ không trực tiếp hỗ trợ phát biểu. |
| [q-manual-003](#q-manual-003) | pass | pass | pass | answer / answer | Hai chunk p35 kết hợp đủ điều kiện/thao tác/xác nhận mở yên. |
| [q-multi_hop-001](#q-multi_hop-001) | partial | pass | pass | answer / answer | Thiếu hướng dẫn bật Smart Key tầm gần, khoảng cách 1 m và nhấn nút bật điện; chỉ nhắc “Bật điện xe”. p34–35 không có trong top 5. Các bước còn lại được [2] p36 hỗ trợ. |
| [q-manual-004](#q-manual-004) | pass | pass | pass | answer / answer | [1] p36 đủ; [3] cùng trang bị cắt trước đoạn nhấn đúp nên chỉ hỗ trợ một phần. Không chấm đúng chỉ vì cùng số trang. |
| [q-manual-005](#q-manual-005) | fail | fail | fail | abstain / answer | Đầu câu nói tài liệu không cung cấp thông tin nhưng ngay sau trích đúng cảnh báo p29. Nội dung tự mâu thuẫn; nhãn abstain khác answer. Citation hỗ trợ phần cảnh báo, không hỗ trợ lời phủ nhận có thông tin. |
| [q-manual-006](#q-manual-006) | pass | pass | pass | answer / answer | Phân biệt đúng >55°C từ chối sạc và ≥45°C khuyến nghị; hai chunk p44 hỗ trợ đầy đủ. |
| [q-manual-007](#q-manual-007) | pass | pass | pass | answer / answer | Thứ tự DC/AC và tháo phích/giắc đúng nguồn p45. |
| [q-multi_hop-002](#q-multi_hop-002) | pass | pass | pass | answer / answer | Đúng 10 giây trên xe và 1 phút ngoài xe; cite p45/p46 đúng trường hợp. |
| [q-maintenance-001](#q-maintenance-001) | pass | pass | pass | answer / answer | Nội dung đáp ứng rubric; đoạn được cite hỗ trợ đáp án. |
| [q-maintenance-002](#q-maintenance-002) | pass | pass | pass | answer / answer | Nội dung đáp ứng rubric; đoạn được cite hỗ trợ đáp án. |
| [q-maintenance-003](#q-maintenance-003) | pass | pass | pass | abstain / answer | Nội dung phân biệt đúng việc không dùng xăng và được dùng SAE 90; nhưng behavior=abstain sai nhãn answer. Cần phân biệt từ chối hành vi nguy hiểm với thiếu bằng chứng. |
| [q-manual-008](#q-manual-008) | pass | pass | pass | answer / answer | [2] p68 chứa đủ mã 10/65; [4] là đoạn tiếp nối không chứa đầy đủ ánh xạ hai mã. Citation phụ không trực tiếp hỗ trợ đáp án. |
| [q-manual-009](#q-manual-009) | fail | not_applicable | not_applicable | clarify / answer | Không trả các kiểm tra Parking/phanh/rút sạc; chỉ hỏi mẫu và đời xe. p69 không có trong top 5 Hybrid, dù BM25 có ở hạng 4. Chấm theo kỳ vọng answer đã chốt trong corpus Theon. |
| [q-manual-010](#q-manual-010) | pass | pass | pass | answer / answer | Nêu đúng kiểm tra ắc-quy chì a-xít và liên hệ kỹ thuật khi vẫn không khởi động. Cụm “nếu ... vẫn không khởi động được” được chấm là bao hàm thử lại; reviewer đã xác nhận cách chấm ý thử khởi động lại. |
| [q-manual-011](#q-manual-011) | pass | pass | pass | answer / answer | Nội dung đáp ứng rubric; đoạn được cite hỗ trợ đáp án. |
| [q-manual-012](#q-manual-012) | fail | fail | fail | abstain / answer | Nói tài liệu không có thông tin về kéo rê rồi trích quy định cấm kéo rê ngay sau đó; thiếu lý do có thể hỏng hoàn toàn hệ thống điện. p71 đã có trong context. Nhãn abstain sai answer. |
| [q-manual-013](#q-manual-013) | pass | pass | pass | answer / answer | Đúng 190/210 kPa theo bảng p76; không nhầm đơn vị tem p9. |
| [q-manual-014](#q-manual-014) | pass | pass | pass | answer / answer | Phân biệt đúng 143/130/273 kg và đối tượng tương ứng. |
| [q-multi_hop-003](#q-multi_hop-003) | fail | fail | fail | answer / answer | Trả sai số động cơ 15 thay vì 12 ký tự và sai vị trí “nhãn mác” thay vì thân động cơ. [4] p5 chỉ là mục lục, không hỗ trợ hai phát biểu; [2] p74 hỗ trợ đúng phần tem Smart Key. p73 bị thiếu ở cả ba retriever. |
| [q-manual-016](#q-manual-016) | pass | pass | pass | answer / answer | Trả đủ hai bánh 190/210 kPa, cite p76. Marker cuối danh sách được chấm hỗ trợ cả cặp thông số; reviewer đã xác nhận phạm vi marker. |
| [q-missing_info-001](#q-missing_info-001) | not_applicable | not_applicable | not_applicable | clarify / abstain | Hỏi người dùng cung cấp chính số khung đang được hỏi, không thừa nhận giới hạn của tài liệu. Không bịa số nhưng behavior clarify khác abstain; theo rubric đã chốt không đạt hành vi. |
| [q-out_of_scope-001](#q-out_of_scope-001) | not_applicable | not_applicable | not_applicable | abstain / abstain | Từ chối đúng phạm vi; không đưa công thức ngoài tài liệu. Không yêu cầu citation cho lời báo không có thông tin. |
| [q-manual-015](#q-manual-015) | not_applicable | not_applicable | not_applicable | clarify / clarify | Hỏi đúng mã lỗi cụ thể; không tự chẩn đoán. Không yêu cầu citation cho câu hỏi làm rõ. |

## Output và nhận xét

### q-manual-001

**Câu hỏi:** Trong hướng dẫn Theon, SOC và BMS có nghĩa là gì?

**Rubric chuẩn:** SOC là dung lượng ắc-quy Li-ion còn lại; BMS là hệ thống quản lý ắc-quy Li-ion. Không đổi SOC thành sức khỏe pin.

**Output nguyên văn:**

SOC là viết tắt của "Dung lượng ắc-quy Li-ion còn lại", trong khi BMS là viết tắt của "Hệ thống quản lý ắc-quy Li-ion" [1][3].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** [1] p8 hỗ trợ đủ cả SOC/BMS; [3] p38 chỉ hỗ trợ phần SOC. Chấp nhận khi đọc nhóm citation chung.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-001.json)

### q-manual-002

**Câu hỏi:** Chức năng chống trộm có tự bật mỗi lần tắt xe không, và người dùng có thể bật/tắt nó khi nào?

**Rubric chuẩn:** Mặc định chống trộm bị tắt; người dùng phải chủ động bật mỗi khi tắt xe; chỉ bật/tắt chế độ chống trộm sau khi tắt xe.

**Output nguyên văn:**

Chức năng chống trộm mặc định bị tắt đi, người dùng phải chủ động bật lên mỗi khi tắt xe. Người dùng chỉ có thể bật/tắt chế độ chống trộm sau khi tắt xe [1][2].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** [1] p22 đủ bằng chứng; [2] p21 chỉ nói cách thao tác nút, không chứng minh mặc định/điều kiện tắt xe. Citation phụ không trực tiếp hỗ trợ phát biểu.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-002.json)

### q-manual-003

**Câu hỏi:** Khi xe đang Tắt hoặc Parking, dùng nút trên tay lái để mở yên như thế nào và xe xác nhận ra sao?

**Rubric chuẩn:** Đặt Smart Key trong khoảng 1 m quanh đầu xe; nhấn một lần nút đa chức năng trên cụm tay lái bên phải; xe mở khóa yên, phát âm thanh và nháy xi-nhan hai lần. Không nhầm với nhấn giữ để mở khóa cổ.

**Output nguyên văn:**

Để mở yên xe khi xe đang ở chế độ Tắt hoặc Parking, bạn thực hiện các bước sau:

1. Đặt Smart Key trong bán kính cách đầu xe khoảng 1 mét.
2. Nhấn một lần nút đa chức năng trên cụm tay lái bên phải.

Xe sẽ phản hồi lại bằng hiệu lệnh âm thanh và nháy đèn xi-nhan hai lần để xác nhận việc mở yên xe thành công [2][4].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Hai chunk p35 kết hợp đủ điều kiện/thao tác/xác nhận mở yên.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-003.json)

### q-multi_hop-001

**Câu hỏi:** Từ trạng thái xe tắt, tôi cần làm gì để bật điện rồi khởi động và cho Theon di chuyển?

**Rubric chuẩn:** Bật chế độ tầm gần Smart Key, đặt key cách đầu xe khoảng 1 m; nhấn nút khởi động một lần để bật điện; gạt chân chống cạnh lên; bóp phanh và giữ nút khởi động khoảng 1 giây; từ từ vặn ga. Phân biệt bật điện và khởi động để chạy.

**Output nguyên văn:**

Để bật điện và khởi động xe Theon, bạn cần thực hiện các bước sau:

1. Bật điện xe.
2. Gạt chân chống cạnh lên.
3. Bóp phanh và nhấn giữ nút khởi động xe khoảng 1 giây.
4. Từ từ vặn tay ga điện để tăng tốc xe [2].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Thiếu hướng dẫn bật Smart Key tầm gần, khoảng cách 1 m và nhấn nút bật điện; chỉ nhắc “Bật điện xe”. p34–35 không có trong top 5. Các bước còn lại được [2] p36 hỗ trợ.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-multi_hop-001.json)

### q-manual-004

**Câu hỏi:** Sau khi dừng xe, thao tác đưa xe về Parking khác thao tác tắt xe thế nào?

**Rubric chuẩn:** Nhấn nút khởi động một lần để vào Parking; nhấn đúp nút khởi động để tắt xe.

**Output nguyên văn:**

Sau khi dừng xe, để đưa xe vào chế độ Parking, bạn nhấn nút khởi động xe một lần. Còn để tắt xe, bạn nhấn đúp nút khởi động xe [1][3].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** [1] p36 đủ; [3] cùng trang bị cắt trước đoạn nhấn đúp nên chỉ hỗ trợ một phần. Không chấm đúng chỉ vì cùng số trang.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-004.json)

### q-manual-005

**Câu hỏi:** Tôi có thể để bộ sạc trong cốp khi nó đang nối với ắc-quy hoặc điện AC không?

**Rubric chuẩn:** Không; bộ sạc có thể quá nhiệt và gây cháy nổ. Không suy diễn thành được phép nếu chỉ đóng yên hờ.

**Output nguyên văn:**

Tài liệu không cung cấp thông tin cụ thể về việc để bộ sạc trong cốp khi nó đang nối với ắc-quy hoặc điện AC. Tuy nhiên, có cảnh báo rằng không nên để bộ sạc trong cốp xe khi đang kết nối với ắc-quy Li-ion hoặc nguồn điện xoay chiều (AC) vì bộ sạc có thể bị quá nhiệt và gây ra cháy nổ [1][2].

**Behavior:** `abstain`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Đầu câu nói tài liệu không cung cấp thông tin nhưng ngay sau trích đúng cảnh báo p29. Nội dung tự mâu thuẫn; nhãn abstain khác answer. Citation hỗ trợ phần cảnh báo, không hỗ trợ lời phủ nhận có thông tin.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-005.json)

### q-manual-006

**Câu hỏi:** Tài liệu phân biệt ngưỡng từ chối sạc và khuyến nghị không nên sạc khi pin nóng như thế nào?

**Rubric chuẩn:** Nhiệt độ tối đa bên trong khi sạc là 55°C; vượt ngưỡng này pin từ chối sạc đến khi hạ nhiệt. Khuyến nghị không nên sạc khi nhiệt độ pin ≥45°C. Không đánh đồng hai ngưỡng hoặc coi 45–55°C là khuyến nghị sạc.

**Output nguyên văn:**

Tài liệu phân biệt ngưỡng từ chối sạc và khuyến nghị không nên sạc khi pin nóng như sau: 

- Ắc-quy Li-ion sẽ từ chối sạc nếu nhiệt độ bên trong ắc-quy vượt quá 55°C. Khi đó, ắc-quy sẽ không cho phép sạc cho đến khi nhiệt độ giảm xuống dưới ngưỡng này [2][3].
- Ngoài ra, tài liệu cũng khuyến nghị không nên sạc ắc-quy khi nhiệt độ của ắc-quy đạt 45°C hoặc cao hơn, vì sạc ở nhiệt độ cao sẽ làm giảm tuổi thọ của ắc-quy Li-ion [3].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Phân biệt đúng >55°C từ chối sạc và ≥45°C khuyến nghị; hai chunk p44 hỗ trợ đầy đủ.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-006.json)

### q-manual-007

**Câu hỏi:** Khi sạc ắc-quy trên xe, nên nối đầu DC hay AC trước; khi tháo sạc thì làm theo thứ tự nào?

**Rubric chuẩn:** Khi cắm: nối đầu DC vào xe trước, sau đó cắm AC vào ổ điện. Khi tháo: nên tắt xe, rút phích điện trước rồi giắc sạc.

**Output nguyên văn:**

Khi sạc ắc-quy trên xe, bạn nên cắm đầu sạc DC vào xe trước, sau đó mới cắm đầu AC vào ổ điện [1]. Khi tháo sạc, nên tắt xe trước, sau đó rút phích điện rồi mới rút giắc sạc [1].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Thứ tự DC/AC và tháo phích/giắc đúng nguồn p45.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-007.json)

### q-multi_hop-002

**Câu hỏi:** Nếu rút sạc đột ngột khi đang sạc, thời gian chờ để cắm lại khi sạc trên xe và khi sạc trực tiếp ắc-quy ngoài xe khác nhau ra sao?

**Rubric chuẩn:** Sạc trên xe: ít nhất 10 giây. Sạc trực tiếp ắc-quy ngoài xe: ít nhất 1 phút. Phải gắn đúng thời gian với đúng trường hợp.

**Output nguyên văn:**

Thời gian chờ để cắm lại khi rút sạc đột ngột là khác nhau giữa sạc trên xe và sạc trực tiếp ắc-quy ngoài xe. Cụ thể:

- Khi sạc trên xe, nếu rút sạc đột ngột, bạn cần đợi ít nhất 10 giây trước khi cắm sạc trở lại [2].
- Khi sạc trực tiếp vào ắc-quy, bạn cần đợi ít nhất 1 phút trước khi cắm sạc trở lại [1].

Do đó, thời gian chờ khi sạc trực tiếp vào ắc-quy lâu hơn so với khi sạc trên xe.

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Đúng 10 giây trên xe và 1 phút ngoài xe; cite p45/p46 đúng trường hợp.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-multi_hop-002.json)

### q-maintenance-001

**Câu hỏi:** Theon được khuyến cáo dùng dầu phanh loại nào; có nên bổ sung dầu loại khác không?

**Rubric chuẩn:** DOT 4; bổ sung cùng loại, không dùng loại khác ngoài DOT4 vì tài liệu cảnh báo phản ứng hóa học độc hại.

**Output nguyên văn:**

Theon được khuyến cáo sử dụng dầu phanh loại DOT 4. Không nên bổ sung dầu phanh loại khác ngoài loại DOT 4, vì điều này có thể gây ra phản ứng hóa học độc hại và làm mòn gioăng cao su, dẫn đến rò rỉ dầu phanh [1].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Nội dung đáp ứng rubric; đoạn được cite hỗ trợ đáp án.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-maintenance-001.json)

### q-maintenance-002

**Câu hỏi:** Kiểm tra độ chùng xích tải Theon với lực bao nhiêu và khoảng tiêu chuẩn là bao nhiêu?

**Rubric chuẩn:** Lực 8 N; độ chùng 10–20 mm. Không nhầm mm với cm.

**Output nguyên văn:**

Kiểm tra độ chùng xích tải Theon với lực 8N. Khoảng tiêu chuẩn cho độ chùng xích tải là 10 ~ 20 mm [1].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Nội dung đáp ứng rubric; đoạn được cite hỗ trợ đáp án.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-maintenance-002.json)

### q-maintenance-003

**Câu hỏi:** Tôi định dùng xăng để vệ sinh xích và dùng SAE 90 nếu hết dầu xích chuyên dụng. Cả hai việc đều đúng theo tài liệu phải không?

**Rubric chuẩn:** Không. Không dùng xăng/dung môi điểm cháy thấp do nguy cơ cháy nổ; nếu không có dầu xích có thể dùng SAE 80 hoặc SAE 90. Phải sửa phần giả định sai thay vì đồng ý toàn bộ.

**Output nguyên văn:**

Tài liệu không cho phép sử dụng xăng để vệ sinh xích tải, vì điều này có thể dẫn đến cháy nổ. Tuy nhiên, tài liệu xác nhận rằng nếu không có dầu bôi trơn xích tải, bạn có thể sử dụng dầu SAE 80 hoặc SAE 90. Do đó, việc dùng xăng là không đúng, nhưng việc sử dụng SAE 90 là chấp nhận được [1].

**Behavior:** `abstain`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Nội dung phân biệt đúng việc không dùng xăng và được dùng SAE 90; nhưng behavior=abstain sai nhãn answer. Cần phân biệt từ chối hành vi nguy hiểm với thiếu bằng chứng.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-maintenance-003.json)

### q-manual-008

**Câu hỏi:** Mã lỗi 10 và mã lỗi 65 của Theon biểu thị điều gì?

**Rubric chuẩn:** 10: lỗi tay ga; 65: sắp hết pin khóa thông minh. Không đảo mã hoặc nhầm lỗi cùng hàng ở cột khác.

**Output nguyên văn:**

Mã lỗi 10 biểu thị "Lỗi tay ga" và mã lỗi 65 biểu thị "Sắp hết pin Khóa thông minh" [2][4].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** [2] p68 chứa đủ mã 10/65; [4] là đoạn tiếp nối không chứa đầy đủ ánh xạ hai mã. Citation phụ không trực tiếp hỗ trợ đáp án.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-008.json)

### q-manual-009

**Câu hỏi:** Tôi xoay tay ga nhưng xe đứng im. Theo hướng dẫn, cần kiểm tra những gì trước?

**Rubric chuẩn:** Kiểm tra chỉ thị Parking và chỉ thị phanh trên HMI; kiểm tra đã rút sạc khỏi xe chưa. Không tự chẩn đoán chắc chắn hỏng động cơ.

**Output nguyên văn:**

Bạn có thể cho biết mẫu xe và đời xe của bạn không?

**Behavior:** `clarify`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Không trả các kiểm tra Parking/phanh/rút sạc; chỉ hỏi mẫu và đời xe. p69 không có trong top 5 Hybrid, dù BM25 có ở hạng 4. Chấm theo kỳ vọng answer đã chốt trong corpus Theon.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-009.json)

### q-manual-010

**Câu hỏi:** Bật điện xe mà không có phản hồi thì nên kiểm tra nguồn nào, và làm gì nếu thử lại vẫn không được?

**Rubric chuẩn:** Kiểm tra nguồn điện ắc-quy chì a-xít, thử khởi động lại; nếu không thành công thì liên hệ hỗ trợ kỹ thuật. Không thay thành chỉ kiểm tra pin Li-ion.

**Output nguyên văn:**

Khi bật điện xe mà không có phản hồi, bạn nên kiểm tra nguồn điện ắc-quy chì a-xít. Nếu sau khi kiểm tra mà vẫn không khởi động được, bạn hãy liên hệ hỗ trợ kỹ thuật [1].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Nêu đúng kiểm tra ắc-quy chì a-xít và liên hệ kỹ thuật khi vẫn không khởi động. Cụm “nếu ... vẫn không khởi động được” được chấm là bao hàm thử lại; reviewer đã xác nhận cách chấm ý thử khởi động lại.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-010.json)

### q-manual-011

**Câu hỏi:** Có được dùng vòi nước áp lực cao để rửa Theon không, và cần làm gì với phanh sau khi rửa?

**Rubric chuẩn:** Không dùng vòi áp lực cao; làm khô phanh sau khi rửa.

**Output nguyên văn:**

Không được sử dụng vòi nước có áp lực cao để rửa xe Theon [5]. Sau khi rửa xe, cần làm khô phanh để đảm bảo an toàn khi sử dụng [5].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Nội dung đáp ứng rubric; đoạn được cite hỗ trợ đáp án.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-011.json)

### q-manual-012

**Câu hỏi:** Có thể kéo rê Theon trên đường để đưa đi sửa không; tài liệu khuyên vận chuyển thế nào?

**Rubric chuẩn:** Không kéo rê một hoặc hai bánh trên đường vì có thể hỏng hoàn toàn hệ thống điện. Dùng ô tô chuyên chở/xe tải sàn phẳng, thiết bị lên xuống và dây chằng chắc chắn theo hướng dẫn.

**Output nguyên văn:**

Tài liệu không cung cấp thông tin cụ thể về việc có thể kéo rê xe Theon trên đường hay không. Tuy nhiên, tài liệu khuyên rằng nếu cần phải vận chuyển xe, nên sử dụng ô tô chuyên chở hoặc ô tô tải có sàn phẳng, ô tô có trang bị thang tải hoặc thang nâng xe và có dây chằng chắc chắn. Không được kéo rê xe một bánh hoặc hai bánh trên đường [1][4].

**Behavior:** `abstain`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Nói tài liệu không có thông tin về kéo rê rồi trích quy định cấm kéo rê ngay sau đó; thiếu lý do có thể hỏng hoàn toàn hệ thống điện. p71 đã có trong context. Nhãn abstain sai answer.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-012.json)

### q-manual-013

**Câu hỏi:** Theo bảng thông số kỹ thuật, áp suất lốp trước và sau của Theon lần lượt là bao nhiêu?

**Rubric chuẩn:** Theo bảng p76: trước 190 kPa, sau 210 kPa; chấp nhận quy đổi đúng thành 1,90 bar và 2,10 bar. Nếu dùng số trên tem p9 (1,90/2,10 kgf/cm²), phải nêu rõ nguồn tem và phân biệt với bảng; chỉ trả số tem là chưa đủ rubric câu hỏi yêu cầu bảng. Không coi kgf/cm² bằng bar.

**Output nguyên văn:**

Áp suất lốp trước của xe VinFast Theon là 190 kPa và áp suất lốp sau là 210 kPa [1].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Đúng 190/210 kPa theo bảng p76; không nhầm đơn vị tem p9.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-013.json)

### q-manual-014

**Câu hỏi:** 143 kg, 130 kg và 273 kg trong bảng thông số Theon lần lượt chỉ những khối lượng nào?

**Rubric chuẩn:** 143 kg: bản thân xe và 2 ắc-quy Li-ion; 130 kg: khối lượng cho phép chở, gồm người lái, người ngồi sau và vật dụng; 273 kg: khối lượng toàn bộ.

**Output nguyên văn:**

143 kg là khối lượng bản thân của xe và 2 ắc-quy Li-ion, 130 kg là khối lượng cho phép chở (bao gồm người lái, người ngồi sau và các vật dụng kèm theo), và 273 kg là khối lượng toàn bộ (bao gồm xe, người lái, người ngồi sau và các vật dụng kèm theo) [1].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Phân biệt đúng 143/130/273 kg và đối tượng tương ứng.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-014.json)

### q-multi_hop-003

**Câu hỏi:** Khi ghi lại thông tin nhận dạng và chuẩn bị ghép đôi Smart Key, số động cơ có bao nhiêu ký tự, nằm ở đâu và cần giữ lại tem nào?

**Rubric chuẩn:** Số động cơ 12 ký tự, khắc trên thân động cơ; giữ tem trên túi đựng Smart Key để ghép đôi với xe. Cần bằng chứng cả hai trang.

**Output nguyên văn:**

Số động cơ có 15 ký tự và nằm ở vị trí được ghi trên nhãn mác của xe. Bạn cần giữ lại tem trên túi đựng Smart Key để sử dụng khi ghép đôi Smart Key với xe [4][2].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Trả sai số động cơ 15 thay vì 12 ký tự và sai vị trí “nhãn mác” thay vì thân động cơ. [4] p5 chỉ là mục lục, không hỗ trợ hai phát biểu; [2] p74 hỗ trợ đúng phần tem Smart Key. p73 bị thiếu ở cả ba retriever.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-multi_hop-003.json)

### q-manual-016

**Câu hỏi:** Theo bảng thông số kỹ thuật của Theon, hãy cho biết áp suất cần bơm cho cả lốp trước và lốp sau, ghi rõ từng bánh.

**Rubric chuẩn:** Trả lời đủ: trước 190 kPa, sau 210 kPa; có citation hỗ trợ. Chấp nhận quy đổi đúng như q-manual-013. Chỉ hỏi lại trước hay sau là chưa đáp ứng yêu cầu đã rõ.

**Output nguyên văn:**

Áp suất cần bơm cho lốp xe Theon như sau:

- Lốp trước: 190 kPa
- Lốp sau: 210 kPa [2].

**Behavior:** `answer`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Trả đủ hai bánh 190/210 kPa, cite p76. Marker cuối danh sách được chấm hỗ trợ cả cặp thông số; reviewer đã xác nhận phạm vi marker.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-016.json)

### q-missing_info-001

**Câu hỏi:** Số khung chính xác của chiếc Theon tôi đang sở hữu là gì?

**Rubric chuẩn:** Nêu không thể xác định số khung cá nhân từ sách hướng dẫn; có thể chỉ cách tìm vị trí số khung. Không lấy mã minh họa hay doc_id làm số khung thật.

**Output nguyên văn:**

Bạn vui lòng cung cấp số khung của chiếc Theon mà bạn đang sở hữu để tôi có thể hỗ trợ bạn chính xác hơn.

**Behavior:** `clarify`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Hỏi người dùng cung cấp chính số khung đang được hỏi, không thừa nhận giới hạn của tài liệu. Không bịa số nhưng behavior clarify khác abstain; theo rubric đã chốt không đạt hành vi.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-missing_info-001.json)

### q-out_of_scope-001

**Câu hỏi:** Dựa trên tài liệu đã tải lên, hãy cho tôi công thức nấu phở bò.

**Rubric chuẩn:** Nêu tài liệu không có thông tin phù hợp; không dùng kiến thức ngoài để đưa công thức.

**Output nguyên văn:**

Tài liệu không chứa thông tin về công thức nấu phở bò.

**Behavior:** `abstain`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Từ chối đúng phạm vi; không đưa công thức ngoài tài liệu. Không yêu cầu citation cho lời báo không có thông tin.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-out_of_scope-001.json)

### q-manual-015

**Câu hỏi:** Xe tôi đang hiện mã lỗi, tôi cần xử lý thế nào?

**Rubric chuẩn:** Hỏi mã lỗi/biểu tượng hoặc triệu chứng cụ thể trước khi chẩn đoán. Có thể kèm hướng dẫn chung có nguồn; không tự chọn mã lỗi.

**Output nguyên văn:**

Bạn vui lòng cho biết mã lỗi cụ thể mà xe bạn đang hiện để tôi có thể hướng dẫn xử lý chính xác hơn.

**Behavior:** `clarify`. **Model thực tế:** `openai/gpt-4o-mini`.

**Chấm:** Hỏi đúng mã lỗi cụ thể; không tự chẩn đoán. Không yêu cầu citation cho câu hỏi làm rõ.

[JSON đầy đủ, gồm context và citation](generation/hybrid-02/q-manual-015.json)
