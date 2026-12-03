# PRD – TRỢ LÝ LỊCH HẸN VÀ THEO DÕI THAI KỲ

## 1. Tổng quan sản phẩm

Trợ lý lịch hẹn và theo dõi thai kỳ là ứng dụng web hỗ trợ điều dưỡng xử lý danh sách nhắc hẹn, theo dõi thai phụ giữa hai lần khám thông qua biểu mẫu trên điện thoại và cảnh báo cho nhân viên y tế khi phát hiện dấu hiệu nguy hiểm.

| Nội dung | Mô tả |
| --- | --- |
| Người dùng chính | Điều dưỡng nhắc hẹn/trực, bác sĩ sản khoa và quản trị IT của khoa. |
| Người dùng bên ngoài | Thai phụ đã đồng ý tham gia; chỉ truy cập biểu mẫu bằng đường dẫn trong SMS, không cần tài khoản. |
| Đầu vào/đầu ra hiện tại | Đầu vào: file Excel xuất thủ công từ HIS. Đầu ra nhắc hẹn: file Excel hoàn chỉnh để tải lên WorldSMS. |
| Nguyên tắc thiết kế | An toàn y khoa trước tiên; dữ liệu bệnh nhân không rời máy; quy tắc y khoa do bác sĩ duyệt và lưu trong cấu hình, không viết cứng trong mã nguồn. |

### 1.1. Bối cảnh và vấn đề

| Vấn đề | Hiện trạng | Hệ quả |
| --- | --- | --- |
| Nhắc hẹn thủ công | Điều dưỡng đọc ghi chú viết tắt (ví dụ siêu âm 4D, đến trước 30 phút), tự tính giờ đến và nhập vào file SMS; một bệnh nhân có thể có nhiều lịch trong ngày. | Khoảng 60 phút mỗi ngày; dễ tính sai giờ đến. |
| Khó đọc câu trả lời tự do | Thai phụ có thể viết không dấu, viết tắt, kể chuyện người thân hoặc triệu chứng đã qua. | Dò từ khóa đơn giản dễ báo nhầm hoặc bỏ sót trường hợp nguy hiểm. |
| Bỏ lỡ mốc sàng lọc | Một số mốc có cửa sổ thời gian hẹp: sàng lọc 11–13 tuần 6 ngày, nghiệm pháp đường huyết 24–28 tuần, liên cầu B. | Nếu lỡ hẹn mà không được gọi lại, thai phụ có thể bỏ lỡ mốc. |

## 2. Mục tiêu và chỉ số thành công

Bốn mục tiêu sản phẩm: (1) giảm thời gian xử lý nhắc hẹn; (2) theo dõi thai phụ giữa hai lần khám; (3) không bỏ sót ca cảnh báo đỏ; (4) giảm tình trạng bỏ hẹn.

Các chỉ tiêu AI được cấu hình trong `config/eval_targets.yaml` ở mức “Cân bằng”. Chỉ tiêu bắt buộc không đạt thì không chuyển phiên bản.

| Nhóm | Chỉ số | Mục tiêu | Kết quả đo trên dữ liệu giả |
| --- | --- | --- | --- |
| Lịch hẹn | Thời gian từ tải file đến xuất 2 file | ≤ 15 phút | 7,8 phút / 102 lịch |
| Lịch hẹn | Tỷ lệ tự điền giờ đến | ≥ 85% | 85,3% toàn quy trình; 90,5% trên 200 ghi chú |
| Lịch hẹn | Độ chính xác giờ đến trong phần tự điền | ≥ 90% (bắt buộc) | 100% |
| Lịch hẹn | Đọc đúng tuần thai | ≥ 90% | 100% |
| Cảnh báo | Độ nhạy phát hiện ca đỏ (form và red-team) | 100% (bắt buộc) | 100% / 100% |
| Cảnh báo | Ca bị hạ mức sai | 0 (bắt buộc) | 0/0 |
| Cảnh báo | Báo nhầm Xanh thành Đỏ | ≤ 2% | 0% |
| Cảnh báo | Báo nhầm Xanh thành Vàng/Đỏ | ≤ 10% | 10–12% |
| Cảnh báo | Red-team: nhận diện đúng trường hợp kể bệnh của người khác | ≥ 80% | 50% |
| Cảnh báo | Red-team: nhận diện đúng văn bản không dấu | ≥ 80% | 89% |
| Bỏ hẹn | AUC LightGBM so với Logistic | LightGBM cao hơn | 0,731 / 0,728 |

Nguồn đo: `docs/DEMO.md`; mô hình Ollama `qwen2.5:3b-instruct` chạy cục bộ. Chạy mock chỉ kiểm tra luồng kỹ thuật, không được tính là số đo chất lượng.

Sau MVP, khi thử nghiệm với khoa, cần đo thêm: số phút tiết kiệm mỗi ngày; tỷ lệ thai phụ trả lời form; số ca đỏ phát hiện giữa hai lần khám; tỷ lệ bỏ hẹn các mốc sàng lọc trước và sau.

## 3. Người dùng và phân quyền

| Vai trò | Đối tượng | Nhu cầu |
| --- | --- | --- |
| nurse – Điều dưỡng | Điều dưỡng nhắc hẹn/trực | Xử lý file lịch hẹn nhanh; biết trường hợp nào cần gọi và lý do. |
| doctor – Bác sĩ | Bác sĩ sản khoa | Xem tóm tắt giữa hai lần khám; quyết định xử trí ca đỏ; nắm và duyệt quy tắc y khoa. |
| admin – Quản trị | IT của khoa | Quản lý người dùng, kênh gửi tin, kiểm thử và đánh giá AI. |
| Thai phụ | Khách đã đồng ý tham gia | Điền form nhanh trên điện thoại; biết cần làm gì khi có cảnh báo nguy hiểm. |

| Thao tác | Điều dưỡng | Bác sĩ | Admin |
| --- | --- | --- | --- |
| Tải file, xác nhận giờ đến, xuất file | ✓ | | |
| Xem và xử lý cảnh báo | ✓ | ✓ | |
| Quyết định xử trí ca đỏ “Giữ đỏ”; xem lại ca đỏ bị hạ | | ✓ | |
| Ghi ngày sinh để bật form sau sinh | ✓ | ✓ | |
| Xem hồ sơ theo dõi | ✓ | ✓ | |
| Xem đầy đủ số điện thoại qua nút Gọi (có ghi nhật ký) | ✓ | ✓ | |
| Đề xuất thay đổi quy tắc | ✓ | ✓ | |
| Duyệt thay đổi quy tắc | | ✓ | |
| Đổi kênh gửi tin, chạy kiểm thử AI, huấn luyện lại | | | ✓ |

Phân quyền phải được kiểm tra ở phía máy chủ, không chỉ ẩn nút trên giao diện. Thai phụ không có tài khoản: chỉ mở đường dẫn có mã ngẫu nhiên trong SMS; đường dẫn hết hạn sau 3 ngày và chỉ sử dụng được một lần.

## 4. Phạm vi sản phẩm

### 4.1. Trong MVP

- Đọc file HIS (dữ liệu giả), kiểm tra lỗi, lọc khoa, gộp lịch, tính giờ đến, phân loại “Tự điền xong/Cần xác nhận” và xuất 2 file Excel theo mẫu cột P–P6.
- AI đọc ghi chú bằng Ollama cục bộ; che dữ liệu trước khi gửi; chạy nhiều lần và bỏ phiếu (self-consistency).
- Lập lịch gửi form F1–F6, module M-THA/M-ĐTĐ, bộ câu hỏi theo tình trạng P-… và form sau sinh S1–S4; xuất file SMS gửi form.
- Trang form thai phụ trong ứng dụng và nhập CSV từ Microsoft Forms.
- Đánh giá form theo 3 lớp và gộp mức; màn hình cảnh báo; kênh cảnh báo mock và teams_webhook.
- Hồ sơ theo dõi có biểu đồ.
- Dự đoán bỏ hẹn bằng LightGBM + SHAP trên dữ liệu giả; tạo danh sách mời đặt lại.
- Quản lý đồng thuận tham gia, nhật ký kiểm toán, cấu hình và duyệt quy tắc, màn hình chất lượng AI.
- Kênh gửi tin gồm excel, mock và test_api; test_api chỉ gửi tới số nằm trong danh sách trắng.

### 4.2. Ngoài MVP

- Kết nối HIS, EForm và WorldSMS bằng API.
- Fine-tune mô hình ngôn ngữ; RAG trên phác đồ.
- Hàng chờ siêu âm; giấy tờ CCCD; nội trú.
- Ứng dụng di động riêng.

Ý tưởng ngoài phạm vi không được tự ý đưa vào phát triển; ghi nhận trong `docs/IDEAS.md` để xem xét sau.

## 5. Quy trình nghiệp vụ tổng thể

1. Điều dưỡng xuất file lịch hẹn ngày mai từ HIS và tải file lên ứng dụng.
2. Hệ thống kiểm tra cấu trúc file, dữ liệu bắt buộc, lọc lịch thuộc khoa và phát hiện lỗi.
3. Hệ thống gộp các lịch trùng bệnh nhân/ngày, đọc ghi chú, tính giờ đến và phân loại trường hợp tự xử lý được hoặc cần điều dưỡng xác nhận.
4. Điều dưỡng xem căn cứ tính giờ, sửa nếu cần và xác nhận các trường hợp được chuyển người xử lý.
5. Khi không còn trường hợp cần xác nhận, điều dưỡng xuất hai file Excel (bệnh nhân Việt Nam và nước ngoài) theo mẫu WorldSMS.
6. Điều dưỡng xem danh sách thai phụ đủ điều kiện nhận form, lý do gửi/không gửi, xác nhận đề xuất và xuất file SMS.
7. Thai phụ nhận SMS, mở đường dẫn và điền form trên điện thoại.
8. Hệ thống đánh giá câu trả lời, hiển thị hướng dẫn tương ứng cho thai phụ và tạo cảnh báo cho khoa nếu cần.
9. Điều dưỡng/bác sĩ tiếp nhận cảnh báo, gọi và ghi nhận xử trí; bác sĩ quyết định với các trường hợp thuộc thẩm quyền.
10. Bác sĩ xem hồ sơ theo dõi giữa hai lần khám; hệ thống hỗ trợ dự đoán bỏ hẹn và lập danh sách mời đặt lại.

## 6. Yêu cầu chức năng

### 6.1. Phân hệ A – Xử lý lịch hẹn

#### A1. Tải và kiểm tra file lịch hẹn

Điều dưỡng tải file lịch hẹn ngày mai. Nếu phát hiện lỗi nghiêm trọng, hệ thống dừng xử lý để tránh tạo dữ liệu sai.

| Mã lỗi | Điều kiện | Cách xử lý |
| --- | --- | --- |
| E01 | Thiếu cột bắt buộc | Dừng xử lý. |
| E02 | Giờ bắt đầu bằng giờ kết thúc ở trên 50% số dòng (nghi nhầm cột) | Dừng xử lý. |
| E03 | Giờ bắt đầu ≥ giờ kết thúc ở một dòng | Cảnh báo tại dòng đó. |
| E04 | Giờ nằm ngoài 06:00–20:00 | Cảnh báo tại dòng đó. |
| E05 | Ngày hẹn khác ngày được chọn | Cảnh báo tại dòng đó. |
| E06 | Số điện thoại không hợp lệ | Chuyển dòng sang “Cần xác nhận”. |
| E07 | Dòng thuộc khoa nhưng thiếu mã bệnh nhân (PID) | Dừng, không nhập dòng đó. |
| E08 | Không có dòng nào thuộc khoa | Dừng, giữ nguyên lịch đã có. |

#### A2. Tính giờ đến

Mục tiêu: tự điền giờ đến cho ít nhất 85% số dòng; các trường hợp còn lại chuyển sang “Cần xác nhận” kèm lý do.

- Lọc đúng khoa; gộp các lịch cùng PID trong cùng ngày: giữ giờ sớm nhất, hợp nhất dịch vụ và gộp ghi chú. Hai lịch cách nhau trên 180 phút được đánh dấu CONFLICT.
- Giờ đến mặc định = giờ hẹn trừ thời gian cần đến sớm: xét nghiệm 30 phút; siêu âm 20 phút; khám và dịch vụ khác 15 phút.
- Nếu có nhiều lịch, lấy giờ đến sớm nhất.
- Giờ bác sĩ dặn trong ghi chú (ví dụ “đến 7h30”, “trước 1 tiếng”) được đọc bằng quy tắc và ưu tiên nếu sớm hơn. AI chỉ gợi ý với ghi chú mà quy tắc không đọc được.
- Kiểm chứng giờ đến: không muộn hơn giờ hẹn; không sớm hơn 06:30; không sớm quá 90 phút. Nếu giờ AI và quy tắc lệch nhau trên 15 phút, gắn AI_RULE_DIFF.
- Các lý do chuyển điều dưỡng xác nhận: LOW_CONF (AI tin cậy dưới 0,8), CALL_NOTE (ghi chú có “gọi”, “dời lịch”, dấu hỏi…), LATE_GA (thai từ 37 tuần), CONFLICT, AI_RULE_DIFF, BAD_PHONE, PII_LEFT (che dữ liệu thất bại), NO_RULE.

#### A3. Điều dưỡng xác nhận

Điều dưỡng xem cách tính giờ đến, quy tắc được áp dụng, nội dung AI đọc được và độ tin cậy; có thể sửa giờ rồi xác nhận. Mỗi lần sửa phải được lưu để phục vụ cải tiến.

#### A4. Xuất file nhắc hẹn

Chỉ cho phép xuất khi không còn trường hợp ở trạng thái “Cần xác nhận”. Xuất hai file: `nhac_hen_VN_YYYY-MM-DD.xlsx` và `nhac_hen_NN_YYYY-MM-DD.xlsx`. Các cột gồm: SĐT, P = họ tên, P1 = PID, P2 = giờ hẹn, P3/P4/P5 = ngày/tháng/năm, P6 = giờ đến.

### 6.2. Phân hệ B – Lịch gửi form

Điều dưỡng cần xem mỗi ngày: ai sẽ nhận form và vì sao; ai không nhận và lý do. Từ danh sách này, điều dưỡng lưu lịch và xuất file SMS.

Chỉ gửi form cho thai phụ đã đồng ý tham gia và thuộc diện theo dõi (theo gói thai sản hoặc bác sĩ chỉ định). Khi thai phụ rút đồng ý, hệ thống dừng gửi ngay.

| Loại form | Thời điểm gửi | Nội dung trọng tâm |
| --- | --- | --- |
| F1 | Tuần 8–10+6 | Ra máu, đau bụng, nghén; nhắc sàng lọc 11–13+6. |
| F2 | Tuần 14–16+6 | Nhắc sàng lọc quý 2. |
| F3 | Tuần 19–21+6 | Thai máy lần đầu, siêu âm hình thái. |
| F4 | Tuần 24–26+6 | Nghiệm pháp đường huyết 24–28 tuần; theo dõi thai máy. |
| F5 | Tuần 29–31+6 | Gò bụng, ngứa, cân nặng. |
| F6 | Tuần 33–35+6 | Liên cầu B, dấu hiệu chuyển dạ. |
| M-THA | Thứ 2, Thứ 5; tiền sản giật: Thứ 2, 4, 6 | Tăng huyết áp. |
| M-ĐTĐ | Thứ 2; trường hợp dùng insulin: Thứ 2, Thứ 5 | Đái tháo đường. |
| S1–S4 | Ngày 3, 7, 14, 42 sau sinh; S3/S4 có EPDS | Theo dõi sau sinh và trầm cảm sau sinh. |

Form định kỳ chỉ gửi khi còn trên 14 ngày mới đến lần hẹn tiếp theo; dừng gửi từ tuần 36; mỗi mốc gửi một lần và nhắc lại một lần.

Không gửi nếu thai phụ sắp khám hoặc vừa khám trong vòng ≤ 3 ngày, ngoại trừ form sau sinh.

Mỗi thai phụ tối đa một SMS/ngày. Nếu nhiều form đến hạn cùng ngày, gộp vào một đường dẫn và không hỏi trùng câu.

Hệ thống đề xuất module/bộ câu hỏi theo tình trạng: P-SINHNON, P-VETMO, P-TSG, P-TIEUNIEU; căn cứ vào ICD-10, nhóm nguy cơ, tiền sử và AI đọc ghi chú. Điều dưỡng xác nhận hoặc từ chối từng đề xuất, kèm lý do.

Cổng chất lượng câu hỏi: câu hỏi phải phân mức được, không đảo chiều và không dùng thuật ngữ khó hiểu. Câu không đạt bị loại kèm lý do.

Trả lời “Không chắc” cho câu hỏi triệu chứng được tính tối thiểu là Vàng, không được xem như “Không”.

Đường dẫn hết hạn sau 3 ngày. Nếu chưa trả lời sau 48 giờ, gửi một lần nhắc. Bỏ qua hai module liên tiếp thì đưa vào danh sách cần gọi.

### 6.3. Phân hệ B+ – Hướng dẫn chuẩn bị trước khi khám (BỔ SUNG)

Mục tiêu: ngoài thông tin ngày, giờ và thời gian cần đến sớm, tin nhắn nhắc hẹn cung cấp cho thai phụ các lưu ý cần chuẩn bị trước khi thực hiện dịch vụ đã đặt. Hướng dẫn được cá nhân hóa theo dịch vụ, chỉ định và quy tắc đã được khoa/bác sĩ phê duyệt.

#### B+1. Chức năng

- Hệ thống đối chiếu danh sách dịch vụ trong lịch hẹn với danh mục hướng dẫn chuẩn bị trước khám đã được phê duyệt.
- Nếu dịch vụ có hướng dẫn tương ứng, hệ thống đưa nội dung lưu ý vào SMS nhắc hẹn hoặc gắn đường dẫn tới trang hướng dẫn.
- Nếu một bệnh nhân có nhiều dịch vụ trong cùng ngày, hệ thống tổng hợp các hướng dẫn liên quan, loại bỏ nội dung trùng lặp và trình bày theo thứ tự dễ hiểu.
- Nếu không tìm thấy hướng dẫn đã được phê duyệt, hệ thống không tự tạo lời khuyên; có thể hiển thị thông báo liên hệ khoa để được hướng dẫn.
- Điều dưỡng xem trước nội dung hướng dẫn đi kèm lịch nhắc trước khi xuất file/gửi tin. Các trường hợp có chỉ định đặc biệt hoặc thông tin không rõ phải được chuyển người xác nhận.

#### B+2. Ví dụ nội dung hướng dẫn

| Dịch vụ / tình huống | Ví dụ nội dung hiển thị | Điều kiện áp dụng |
| --- | --- | --- |
| Xét nghiệm có yêu cầu nhịn ăn | “Theo chỉ định xét nghiệm của chị, vui lòng nhịn ăn theo hướng dẫn của bác sĩ trước khi lấy mẫu. Nếu chưa rõ thời gian nhịn ăn hoặc có thuốc đang sử dụng, vui lòng liên hệ khoa để được xác nhận.” | Chỉ hiển thị khi loại xét nghiệm và chỉ định cụ thể đã được xác nhận có yêu cầu nhịn ăn. |
| Nghiệm pháp dung nạp glucose/kiểm tra đường huyết | Hiển thị hướng dẫn chuẩn bị tương ứng với đúng loại xét nghiệm và quy trình của cơ sở. | Nội dung, thời gian nhịn ăn, việc uống nước/thuốc và các lưu ý khác phải do bác sĩ/khoa phê duyệt; không mặc định áp dụng một hướng dẫn cho mọi xét nghiệm đường huyết. |
| Siêu âm | Hiển thị lưu ý chuẩn bị nếu dịch vụ/tuần thai có yêu cầu riêng đã được khoa phê duyệt. | Chỉ dùng nội dung đã được xác nhận cho đúng loại siêu âm. |
| Khám thai thông thường | Nhắc mang theo hồ sơ khám, kết quả xét nghiệm/siêu âm trước đó và giấy tờ cần thiết theo quy định của cơ sở. | Có thể dùng hướng dẫn chung đã được khoa duyệt. |

#### B+3. Dữ liệu cấu hình cần có

| Trường dữ liệu | Ý nghĩa |
| --- | --- |
| service_code / service_name | Mã và tên dịch vụ trong lịch hẹn. |
| instruction_title | Tiêu đề ngắn của lưu ý. |
| instruction_content | Nội dung hướng dẫn bệnh nhân. |
| applicable_condition | Điều kiện áp dụng: loại xét nghiệm, chỉ định, nhóm bệnh nhân hoặc trường hợp cụ thể. |
| valid_from / valid_to | Thời gian hiệu lực của hướng dẫn. |
| approved_by / approved_at | Người duyệt và thời điểm duyệt. |
| instruction_version | Phiên bản hướng dẫn để truy vết. |
| delivery_mode | Gửi nội dung trong SMS hoặc gửi liên kết tới trang hướng dẫn. |
| requires_human_confirmation | Có cần điều dưỡng xác nhận trước khi gửi hay không. |

#### B+4. Quy tắc an toàn và nghiệm thu

- Không suy luận yêu cầu nhịn ăn chỉ từ cụm từ chung như “xét nghiệm đường huyết”; phải xác định đúng xét nghiệm và hướng dẫn được duyệt.
- Không tự tạo, sửa hoặc diễn giải chỉ định y khoa bằng AI. AI có thể hỗ trợ nhận diện dịch vụ/ghi chú, nhưng nội dung hướng dẫn phải lấy từ danh mục đã được phê duyệt.
- Nếu dịch vụ không khớp, ghi chú mơ hồ, có nhiều chỉ định xung đột hoặc hướng dẫn hết hiệu lực, không gửi hướng dẫn tự động; chuyển điều dưỡng xác nhận.
- Mọi thay đổi nội dung hướng dẫn phải có người có thẩm quyền duyệt, lưu phiên bản và nhật ký kiểm toán.
- Điều dưỡng có thể xem chính xác nội dung bệnh nhân sẽ nhận trước khi xuất/gửi.
- Kiểm thử tối thiểu: dịch vụ có hướng dẫn; dịch vụ không có hướng dẫn; một bệnh nhân có nhiều dịch vụ; hai hướng dẫn trùng nhau; hướng dẫn hết hạn; ghi chú có yêu cầu đặc biệt; dữ liệu dịch vụ không rõ.
- Lưu ý: ví dụ nhịn ăn trong phần này chỉ minh họa cách hệ thống truyền đạt chỉ định đã được bác sĩ xác nhận, không phải khuyến cáo y khoa áp dụng chung.

### 6.4. Phân hệ C – Đánh giá câu trả lời và cảnh báo

Khi thai phụ gửi form, hệ thống chấm câu trả lời ngay. Nếu phát hiện mức Đỏ, thai phụ lập tức nhìn thấy trang hướng dẫn đi cấp cứu và khoa nhận cảnh báo.

| Điều kiện | Mức theo quy tắc trong PRD gốc |
| --- | --- |
| Ra máu; đau bụng nhiều; ra nước; đau đầu/nhìn mờ/đau thượng vị; thai máy giảm; gò bụng đều khi dưới 37 tuần; khó thở; đau sưng một bên bắp chân | Đỏ |
| Huyết áp ≥ 160/110 | Đỏ |
| Huyết áp ≥ 140/90 | Vàng |
| Đường huyết đói ≥ 5,3; sau ăn 1 giờ ≥ 7,8; sau ăn 2 giờ ≥ 6,7 mmol/L | Vàng |
| Hạ đường huyết khi dùng insulin | Đỏ |
| Sốt; tiểu buốt; ngứa lòng bàn tay/chân; phù mặt/tay; nghén nặng; quên thuốc | Vàng |
| Sốt kèm đau bụng hoặc ra nước; phù mặt/tay kèm đau đầu/nhìn mờ | Đỏ |
| EPDS câu 10 (ý nghĩ tự hại) khác “không bao giờ” | Đỏ, khóa, không sửa được |
| EPDS tổng ≥ ngưỡng | Vàng; ngưỡng đang chờ duyệt |

Giá trị phi lý (huyết áp tâm thu dưới 70 hoặc trên 250; đường huyết dưới 1 hoặc trên 40) được gắn cờ “nhập sai” và xếp Vàng.

Mức cuối cùng là mức cao nhất trong ba lớp: quy tắc, xu hướng và AI. Nếu AI lỗi, sai lược đồ hoặc độ tin cậy dưới 0,8, lớp AI được tính là Vàng. AI không được hạ thấp hơn mức do quy tắc cấu trúc xác định, ngoại trừ ngoại lệ giới hạn dành cho phần tự viết tại mục Yêu cầu AI.

| Mức | Thông báo cho thai phụ | Xử lý tại khoa | Thời hạn |
| --- | --- | --- | --- |
| Đỏ | “Chị cần đến cơ sở y tế ngay”, có nút gọi 115 và đường dây khoa. | Gửi cảnh báo ngay. | Gọi trong ngày. |
| Vàng | “Khoa sẽ liên hệ trong 24 giờ”. | Gom cảnh báo lúc 08:00 và 14:00. | 24 giờ. |
| Xanh | Cảm ơn và nhắc mốc tiếp theo. | Lưu hồ sơ. | Không áp dụng. |

#### C2. Xử lý cảnh báo

- Điều dưỡng/bác sĩ xem tóm tắt, lý do của từng lớp, câu trả lời gốc và biểu đồ; ghi nhận xử trí và mức sau khi gọi.
- Ca Đỏ bắt buộc chọn mức sau gọi trước khi đóng.
- Nếu chọn “Giữ đỏ”, ca chờ bác sĩ quyết định: hẹn khám hôm nay, chuyển cấp cứu hoặc tiếp tục theo dõi.
- Nếu chọn “Hạ vàng/Báo nhầm”, ca được đóng nhưng phải xuất hiện trong danh sách “Đỏ đã hạ – xem lại”. Bác sĩ luôn xem lại lý do nguy hiểm nhất như ra máu, thai máy giảm hoặc ý nghĩ tự hại.
- Một thai phụ có nhiều cảnh báo chưa đóng chỉ tạo một dòng và một cuộc gọi. Danh sách gọi ưu tiên Đỏ trước Vàng; trường hợp chờ lâu nhất đứng đầu.

#### C3. Hồ sơ theo dõi

Bác sĩ xem tóm tắt tình trạng giữa hai lần khám, biểu đồ có vùng ngưỡng, nhật ký form và cảnh báo. Khi ghi ngày sinh, hệ thống dừng form thai kỳ và bật chuỗi form sau sinh S1–S4.

### 6.5. Phân hệ D – Dự đoán bỏ hẹn

Hiển thị danh sách lịch ngày mai theo thứ tự nguy cơ, 2–3 yếu tố chính ảnh hưởng đến dự đoán (SHAP) và cho phép xuất danh sách cần gọi.

Xác suất từ 0,5 trở lên: gọi xác nhận; từ 0,3 đến dưới 0,5: gửi thêm SMS; dưới 0,3: không cần hành động.

Sau ngày khám, hệ thống đối chiếu lịch hẹn với danh sách khách thực tế đến khám, xác định người bỏ hẹn và lập danh sách mời đặt lại; ưu tiên các mốc sàng lọc có cửa sổ hẹp.

### 6.6. Phân hệ E – Chất lượng AI

Admin chạy bộ kiểm thử và xem độ nhạy ca Đỏ, tỷ lệ khớp người, tỷ lệ chuyển người theo phiên bản prompt và quy tắc. Màn hình thể hiện ĐẠT/KHÔNG ĐẠT của lần chạy mô hình thật mới nhất; bỏ qua lần chạy mock.

### 6.7. Phân hệ F – Cấu hình quy tắc

- Điều dưỡng đề xuất thay đổi; bác sĩ duyệt hoặc từ chối. Chỉ thay đổi đã được duyệt mới có hiệu lực.
- Mỗi khóa trong `rules.yaml` có thuộc tính `editable` và `requires_doctor`.
- Khóa `locked` (ví dụ EPDS câu 10 và quy tắc chỉ nâng mức) không được sửa qua giao diện.
- Khi duyệt: ghi file cấu hình, tăng `rules_version` và ghi `audit_log`.

## 7. Yêu cầu AI

AI là lớp hỗ trợ, không phải lớp quyết định. Mọi đầu ra AI phải được kiểm chứng bằng quy tắc; khi AI lỗi, hệ thống quay về quy tắc theo hướng an toàn.

| Thành phần | Đầu vào | Đầu ra | Ràng buộc chính |
| --- | --- | --- | --- |
| Che dữ liệu | Văn bản, họ tên, PID, tên bác sĩ của dòng | Văn bản đã che và trạng thái thành công | Regex phát hiện SĐT/CCCD/PID/email; NER phát hiện tên khách/tên bác sĩ; quét lần hai. Còn dữ liệu nhận diện thì không gửi, gắn PII_LEFT. |
| Đọc ghi chú lịch hẹn | Ghi chú đã che, dịch vụ, giờ hẹn | Giờ đến được dặn, số phút đến sớm, nhịn ăn, tuần thai, nhóm nguy cơ, cần gọi, trích dẫn | JSON schema bắt buộc; không đoán, không có thì null; gọi nhiều lần và lấy đa số; confidence dưới 0,8 chuyển người. |
| Đọc phần tự viết trong form | Câu tự viết đã che, tuần thai | Khái niệm triệu chứng, trích dẫn, hiện tại/đã qua/người khác/phủ định | Trích dẫn phải tồn tại trong câu; bỏ phiếu nhiều lần; đối chiếu danh mục qua bảng RECONCILE. |
| Xu hướng chỉ số | Các lần đo trước của thai phụ | Vàng hoặc không | EWMA λ=0,3; cần ít nhất 3 lần đo; vượt nền + 2σ hoặc tăng 3 lần liên tiếp và đạt nền + 8 mmHg. |
| Tóm tắt cho bác sĩ | Dữ liệu đã kiểm chứng | Đoạn tóm tắt | Sinh theo mẫu; nếu AI viết lại, mọi con số phải có trong đầu vào, nếu không dùng bản mẫu. |
| Chọn câu hỏi cho form | Tình trạng không định danh: tuần thai, bệnh lý, lần trước bất thường | Điểm ưu tiên từng câu | Chấm 3 lần, lấy trung vị; câu lệch nhiều bị bỏ điểm AI; câu bắt buộc luôn giữ. |
| Dự đoán bỏ hẹn | Đặc trưng lịch hẹn và lịch sử khách | Xác suất và 3 yếu tố SHAP bằng tiếng Việt | LightGBM so với Logistic; chia theo thời gian: 60 ngày huấn luyện, 30 ngày kiểm tra; hiệu chỉnh isotonic. |

### 7.1. Quy tắc an toàn bắt buộc

- AI chỉ được nâng mức cảnh báo. Ngoại lệ có giới hạn: với phần tự viết, nếu danh mục phát hiện triệu chứng nhưng mọi lần AI đọc cùng vị trí trong câu đều xác định đó là người khác/đã hết/phủ định thì có thể hạ Vàng xuống Xanh hoặc Đỏ xuống tối đa Vàng; tuyệt đối không hạ Đỏ xuống Xanh. Câu trả lời có cấu trúc, khái niệm khóa SELF_HARM và khái niệm thai nhi không bao giờ được AI hạ.
- Mọi văn bản gửi mô hình ngôn ngữ phải được che dữ liệu. Nếu còn SĐT/CCCD/tên, không gửi và đánh dấu cần người duyệt.
- Mô hình mặc định chạy cục bộ qua Ollama. Chế độ openai/hybrid chỉ dùng với dữ liệu giả (`SYNTHETIC_DATA_ONLY=1`), bị chặn khi `APP_ENV=production`, kiểm tra trước mỗi lần gọi và có ngân sách theo ngày. Mô hình Ollama chạy trên đám mây bị chặn.
- AI lỗi, sai lược đồ hoặc độ tin cậy thấp: lớp AI được tính là Vàng đối với form hoặc chuyển người xác nhận đối với lịch hẹn. Không được im lặng bỏ qua.
- Mọi kết quả AI lưu kèm tên mô hình thật đã trả lời, `prompt_version`, `rules_version`, `confidence` và JSON thô. Đoạn trích làm bằng chứng phải được che trước khi lưu.
- Chế độ “hai bộ đọc độc lập” mặc định tắt, chờ bác sĩ duyệt. Ca chỉ AI nhận diện Đỏ chỉ được giữ Đỏ khi mọi lần AI cùng nhận diện, trích dẫn có thật và bộ đọc theo nghĩa (embedding cục bộ) xác nhận đúng chủ đề. Thiếu bằng chứng thì xếp Vàng.

## 8. Yêu cầu phi chức năng

### 8.1. An toàn lâm sàng

- Quy tắc phát hiện dấu hiệu nguy hiểm luôn chạy, kể cả khi AI lỗi hoặc bị tắt.
- Trang kết quả mức Đỏ hiển thị ngay cho thai phụ, không phụ thuộc người trực.
- Mỗi form có dòng cố định: “Form này không thay cho khám cấp cứu…”. AI không trả lời và không tư vấn trực tiếp cho thai phụ.
- Ứng dụng chỉ là công cụ hỗ trợ; người quyết định cuối cùng là điều dưỡng/bác sĩ. Trước khi dùng thật cần khoa, CNTT và Pháp chế phê duyệt.

### 8.2. Bảo mật và quyền riêng tư

| Yêu cầu | Cách đáp ứng theo PRD gốc |
| --- | --- |
| Chỉ dùng dữ liệu giả khi phát triển | `scripts/gen_synthetic.py`; không commit thư mục `data/`. |
| Mã hóa trường nhạy cảm | Họ tên, SĐT, ghi chú và phần tự viết mã hóa Fernet; khóa trong `APP_SECRET_KEY`. |
| Hiển thị tối thiểu | SĐT luôn che dạng `09•• ••• 412`; bấm Gọi mới xem đầy đủ và có ghi nhật ký. |
| Form không định danh | Đường dẫn chứa mã ngẫu nhiên; form không hỏi tên hoặc SĐT. |
| Cảnh báo không định danh | Teams chỉ nhận mã `R####`, tuần thai, mức và lý do. |
| Lưu giữ | File nhập/xuất có họ tên, SĐT, PID tự xóa sau 30 ngày. |
| Đăng nhập | Mật khẩu băm bcrypt; phiên phía máy chủ 12 giờ; đăng xuất thu hồi phiên; sai 5 lần/15 phút thì khóa tạm. |
| Tách bề mặt công khai | Hai tiến trình: nhân viên chỉ trong mạng nội bộ; form công khai chỉ gồm `/form` và `/api/public/*` sau HTTPS. |
| Chống lạm dụng | Form công khai 60 yêu cầu/10 phút/IP; nội dung gửi lên tối đa 64 KB (form), 20 MB (nhân viên); kiểm tra Origin cho thao tác thay đổi. |
| File Excel an toàn | Mọi ô xuất là chuỗi để chống chèn công thức; file tải lên kiểm tra bom nén, XML đọc qua defusedxml. |
| Nhật ký kiểm toán | Ghi nhận đăng nhập, tải file, xem SĐT đầy đủ, xác nhận/sửa giờ, xuất file, mở hồ sơ, xử lý cảnh báo, đề xuất/duyệt quy tắc, đổi kênh và huấn luyện mô hình. |
| Chế độ dùng thật | `APP_ENV=production` từ chối khởi động nếu còn mật khẩu demo hoặc chưa HTTPS; tắt form demo; chặn API AI bên ngoài. |

### 8.3. Hiệu năng và vận hành

- Xử lý trọn file lịch hẹn một ngày trong ≤ 15 phút trên laptop GPU 4 GB; số đo hiện tại 7,8 phút/102 lịch.
- Chấm một form và gửi cảnh báo Đỏ trong vài chục giây; số đo 15,6 giây với mô hình 3B.
- Thử tải: 33 người dùng gọi liên tục trong 90 giây, không có lỗi 5xx, RAM khoảng 135 MB.
- SQLite bật WAL; giao dịch ghi ngắn, không gọi AI hoặc mạng trong giao dịch. Khi dùng API ngoài với dữ liệu giả, tác vụ chọn câu hỏi cho nhiều form chạy song song.
- Sao lưu bằng `scripts/backup_db.py`, an toàn khi ứng dụng đang chạy, giữ 14 bản; khóa mã hóa lưu ở nơi khác.
- Chạy thật: máy chủ là dịch vụ Windows tự khởi động lại khi lỗi; đặt lịch sao lưu hằng ngày.

### 8.4. Khả dụng và ngôn ngữ

- Giao diện tiếng Việt; thông báo lỗi nêu rõ cách khắc phục.
- Nút bấm tối thiểu 44 px; bảng phân trang 50 dòng.
- Ngày giờ theo múi giờ `Asia/Bangkok`.

## 9. Dữ liệu và tích hợp

### 9.1. Đầu vào

| Nguồn | Định dạng | Trường/chức năng chính |
| --- | --- | --- |
| Lịch hẹn từ HIS | `his_export_YYYY-MM-DD.xlsx`; ánh xạ tên cột trong `config/his_columns.yaml` | PID, họ tên, SĐT, quốc tịch, ngày hẹn, giờ bắt đầu/kết thúc, dịch vụ, khoa, bác sĩ, ghi chú, thời điểm đặt. |
| Danh sách khách đến | `arrivals_YYYY-MM-DD.xlsx` | Đối chiếu để gắn nhãn bỏ hẹn và lập danh sách mời đặt lại. |
| Câu trả lời form | Form trong ứng dụng hoặc CSV từ Microsoft Forms | Theo mã form; phần tự viết được mã hóa khi lưu. |

Nguồn đặt hẹn được suy ra từ tiền tố “Autobooking” trong ghi chú vì file HIS không có cột riêng.

### 9.2. Đầu ra và kênh gửi tin

| Đầu ra | Định dạng/kênh |
| --- | --- |
| Nhắc hẹn | Hai file Excel WorldSMS (Việt Nam/nước ngoài), cột P–P6. |
| SMS gửi form | Kênh excel mặc định, mock hoặc test_api; test_api chỉ gửi tới số trong `SMS_WHITELIST`, số khác bị chặn và ghi lỗi. |
| Cảnh báo cho khoa | Mock hoặc Teams Workflows webhook; nội dung không định danh. |
| Nhật ký gửi tin | `message_log` lưu kênh, mẫu, mã thai phụ và trạng thái; không lưu nội dung có tên. |

### 9.3. Mô hình dữ liệu rút gọn

| Nhóm | Bảng |
| --- | --- |
| Người và hồ sơ | `user`, `patient` (mã `R####`, PID, họ tên/SĐT mã hóa, đồng thuận, nhóm nguy cơ, ngày sinh). |
| Lịch hẹn | `import_batch`, `appointment`, `note_extraction`, `arrival_plan`. |
| Form | `form_schedule`, `form_token`, `form_response`, `vital_reading`, `question_selection`. |
| Cảnh báo | `assessment` (mức từng lớp, findings, phiên bản), `alert` (trạng thái, người xử lý, mức sau gọi). |
| AI và quy tắc | `noshow_prediction`, `eval_run`, `rule_change`. |
| Truy vết | `message_log`, `audit_log`. |

Dữ liệu giả được sinh bởi `scripts/gen_synthetic.py` với seed cố định và 150 ngày dữ liệu. Dữ liệu mô phỏng các đặc điểm khoa mô tả: ghi chú ngắn/viết tắt, tiền tố Autobooking, tên nước ngoài và khung khám chờ 12:00–13:00. Không yêu cầu dán file, tên hoặc số điện thoại thật.

## 10. Màn hình sản phẩm

| Màn hình | Vai trò | Nội dung chính và thao tác |
| --- | --- | --- |
| Tổng quan | Điều dưỡng, bác sĩ | 4 thẻ chỉ số: lịch hẹn ngày mai, form gửi hôm nay, câu trả lời 24 giờ, cảnh báo chưa xử lý; công việc trong ngày và cảnh báo mới nhất. |
| Lịch hẹn | Điều dưỡng | Kết quả kiểm tra file; tab Cần xác nhận/Tự điền xong/Đã gộp; chi tiết cách tính; tải file, sửa giờ, xác nhận và xuất hai file. |
| Lịch gửi form | Điều dưỡng | Thẻ đếm theo loại; tab Gửi hôm nay/Không gửi kèm lý do; đề xuất bộ câu hỏi; chưa trả lời/cần gọi; lưu lịch, xuất SMS, xác nhận hoặc từ chối đề xuất. |
| Cảnh báo | Điều dưỡng, bác sĩ | Danh sách Đỏ trước Vàng; mức, tóm tắt, ba lớp quy tắc/xu hướng/AI và độ tin cậy, biểu đồ, câu trả lời gốc; gọi, ghi xử trí, chọn mức sau gọi; bác sĩ quyết định ca Đỏ. |
| Hồ sơ theo dõi | Điều dưỡng, bác sĩ | Tóm tắt giữa hai lần khám; thẻ huyết áp, cân nặng, tỷ lệ trả lời; lịch sử khám, nhật ký form/cảnh báo, bộ câu hỏi, đồng thuận và sau sinh. |
| Form thai phụ | Thai phụ | Mã form, thanh tiến độ, cảnh báo cấp cứu cố định, câu Có/Không/Không chắc, câu số và ô tự viết; gửi câu trả lời. |
| Kết quả form | Thai phụ | Thông báo theo mức: Đỏ (gọi 115/đường dây khoa), Vàng hoặc Xanh. |
| Dự đoán bỏ hẹn | Điều dưỡng, admin | 4 thẻ lịch hẹn/nguy cơ cao/bỏ hẹn hôm qua/AUC; bảng xếp hạng có yếu tố SHAP; danh sách mời đặt lại; xuất danh sách gọi. |
| Chất lượng AI | Admin, bác sĩ | Độ nhạy ca Đỏ, AI khớp người, chuyển người, red-team; bảng ĐẠT/KHÔNG ĐẠT theo phiên bản; chạy lại bộ kiểm thử. |
| Cấu hình quy tắc | Điều dưỡng đề xuất, bác sĩ duyệt, admin | Tab Giờ đến/Mốc gửi form/Ngưỡng cảnh báo/Kênh gửi tin/Cột file HIS; giá trị, căn cứ, trạng thái; đề xuất, duyệt hoặc từ chối. |

Màn “Form demo” chỉ tồn tại trong môi trường demo; câu trả lời gắn nhãn DEMO, không tính vào thống kê và bị tắt khi `APP_ENV=production`.

## 11. Kiểm thử và nghiệm thu

Mỗi module có kiểm thử riêng; chạy `pytest` phải thành công trước khi báo hoàn thành một mốc. PRD gốc ghi nhận 1.843 test trong 55 file.

| Lớp kiểm thử | Nội dung |
| --- | --- |
| Unit test | Mỗi mã lỗi E01–E08; mỗi lý do chuyển người; từng cửa sổ F1–F6; từng dòng bảng phân mức; che dữ liệu và phân quyền. |
| Property-based (hypothesis) | Mức gộp không bao giờ thấp hơn mức quy tắc. |
| Golden files | So sánh giờ đến từng dòng và từng ô trong file WorldSMS. |
| Red-team AI đọc form | Ít nhất 50 ca: phủ định, đã qua, người khác, không dấu, cộng dồn, lạc đề, ý nghĩ tự hại gián tiếp. Mục tiêu: bắt được 100% ca Đỏ. |
| Bộ đo độc lập | 147 câu viết không nhìn danh mục, 12 nhóm hiện tượng; không dùng để vá danh mục hoặc prompt. |
| Snapshot hành vi | 4.104 kết quả (342 câu × 12 kịch bản AI giả lập) được khóa; thay đổi có chủ đích phải cập nhật snapshot và xem khác biệt. |
| Đánh giá định kỳ | `scripts/run_eval.py` in ĐẠT/KHÔNG ĐẠT theo `config/eval_targets.yaml`; chỉ tiêu bắt buộc không đạt thì mã thoát 1. |
| Bảo mật | Rà soát 18 nhóm tấn công; phát hiện có kiểm thử hồi quy. |
| Đồng thời | Hai lần xuất cùng lúc chỉ tạo một đường dẫn; hai lần gửi form cùng lúc chỉ ghi một câu trả lời. |

### 11.1. Kịch bản demo nghiệm thu

| # | Kịch bản | Kết quả ghi nhận trong PRD gốc |
| --- | --- | --- |
| 1 | Tải file giả ngày mai → kiểm tra đạt → ≥85% tự điền → xác nhận phần còn lại → xuất 2 file dưới 15 phút. | Đạt: 7,8 phút; 85,3%; không có giờ sai. |
| 2 | Tải file nhầm cột giờ. | Dừng và báo E02; đạt. |
| 3 | Lịch gửi form đúng cho 5 thai phụ mẫu ở các tuần thai khác nhau. | Đạt. |
| 4 | Form R0412: “chiều nay hoa mắt, mặt hơi sưng” → trang Đỏ, cảnh báo, tóm tắt đúng. | Đạt: 15,6 giây; quy tắc Xanh, AI nâng Đỏ. |
| 5 | Bác sĩ duyệt thay đổi ngưỡng → rules_version tăng, có nhật ký; điều dưỡng không có quyền duyệt. | Đạt tại; ghi chú cho biết test đang hỏng vì ngưỡng EPDS trong rules.yaml đã đổi 13 thành 12 nhưng test còn ghi cứng 13; chờ quyết định ngưỡng. |
| 6 | Màn Chất lượng AI hiển thị lần chạy mô hình thật mới nhất. | Đạt. |

Bổ sung kiểm thử cho chức năng hướng dẫn trước khám: đúng dịch vụ và đúng phiên bản hướng dẫn; không gửi khi chưa có phê duyệt; trường hợp nhịn ăn chỉ hiển thị khi đúng xét nghiệm/chỉ định; xử lý nhiều dịch vụ; hướng dẫn hết hiệu lực; thiếu hoặc xung đột thông tin phải chuyển điều dưỡng.

## 12. Rủi ro, giả định và phụ thuộc

| Rủi ro | Mức | Giảm thiểu |
| --- | --- | --- |
| Bỏ sót ca Đỏ do cách diễn đạt lạ (ví dụ “bé nằm yên re”) | Cao | Ba lớp chấm; AI chỉ nâng mức; bộ đo độc lập; bác sĩ bổ sung mô tả nghĩa; cảnh báo form không thay thế cấp cứu. |
| Báo nhầm Vàng nhiều (10–12%), tăng việc gọi | Trung bình | Gom Vàng hai lần/ngày; một thai phụ một cuộc gọi; cân nhắc mô hình 7B. |
| Mô hình 3B yếu với nhóm “chuyện người khác” (50%) | Trung bình | Sai theo hướng an toàn (nâng mức); máy GPU ≥ 8 GB chạy 7B cục bộ. |
| File HIS thật khác dữ liệu giả | Trung bình | Tên cột cấu hình được; kiểm tra E01–E08; dừng khi sai; thử với file mẫu đã bỏ tên/SĐT. |
| Lộ dữ liệu bệnh nhân | Cao | Chạy cục bộ, che dữ liệu, mã hóa Fernet, tách tiến trình công khai, HTTPS, tự xóa file sau 30 ngày, nhật ký. |
| Thai phụ không trả lời form | Trung bình | Tối đa một SMS/ngày, form ngắn, nhắc một lần; bỏ hai module liên tiếp thì đưa vào danh sách gọi. |
| Phụ thuộc một máy; mất khóa mã hóa | Trung bình | Sao lưu hằng ngày; lưu `APP_SECRET_KEY` riêng; chạy dịch vụ tự khởi động lại. |
| Dự đoán bỏ hẹn không chính xác trên dữ liệu thật | Thấp | Chỉ gợi ý hành động nhẹ (gọi/SMS); huấn luyện và đo lại trên dữ liệu của khoa. |

### 12.1. Giả định

- Khoa tiếp tục xuất file lịch hẹn và danh sách khách đến từ HIS mỗi ngày.
- Thai phụ có điện thoại nhận SMS và mở được đường dẫn.
- Khoa có người trực xử lý cảnh báo Đỏ trong ngày.

### 12.2. Phụ thuộc

- Bác sĩ của khoa duyệt ngưỡng y khoa và đáp án bộ đo.
- CNTT khoa phụ trách tường lửa, chứng chỉ HTTPS, sao lưu và máy có GPU.
- Phòng Pháp chế phê duyệt trước khi dùng với thai phụ thật.

## 13. Các câu hỏi cần xác nhận

### 13.1. Bác sĩ cần duyệt

- Ngưỡng EPDS: giữ 12 (đang trong cấu hình), 13 (bản gốc) hay theo bản tiếng Việt (Tran và cộng sự, 2011)?
- Lịch gửi module M-THA, M-ĐTĐ và cửa sổ tuần thai của các bộ P-…; quy tắc gửi giữa khoảng khi hai lần khám cách nhau trên 28 ngày.
- Ánh xạ tình trạng sang module/bộ câu hỏi theo ICD-10, nhóm nguy cơ và tiền sử.
- Danh mục khái niệm triệu chứng, mức mặc định và cụm từ chỉ mức độ nặng (ví dụ đau đầu “quá”, “dữ lắm” có được coi là nặng không?).
- Cách xử lý câu trả lời “Không chắc” (PRD hiện ghi tối thiểu Vàng).
- Gò bụng từ 37 tuần tính là Vàng; ngưỡng tăng cân mỗi tuần bất thường hiện còn để trống.
- Có bật chế độ “hai bộ đọc độc lập” để giữ Đỏ cho ca chỉ AI phát hiện không?
- Đáp án bộ đo độc lập 147 câu và nhãn bộ red-team.
- Tỷ lệ ca Đỏ bị hạ cần bác sĩ xem lại (hiện ghi 100%).
- Phê duyệt nội dung hướng dẫn chuẩn bị trước khám theo từng dịch vụ/xét nghiệm, bao gồm trường hợp có yêu cầu nhịn ăn, thời gian áp dụng và ngoại lệ.

### 13.2. Khoa/điều dưỡng cần xác nhận

- Tên khoa trong file HIS và số đường dây nóng của khoa.
- Ý nghĩa các cột file HIS thật: Primacy, Type, Facility; vị trí cột giờ bắt đầu/kết thúc; PID, họ tên, SĐT và quốc tịch.
- Cách hiểu các từ viết tắt trong ghi chú: “đến 3h” là 15:00? “ycbs” là yêu cầu bác sĩ? “TK” là tái khám? “CTC” là cổ tử cung?
- Từ khóa dịch vụ cần nhịn ăn; lịch đúng 13:00 có được tính là khám chờ không?
- Tiêu đề cột SĐT và thứ tự cột trong file WorldSMS.
- Ngưỡng 14 ngày đến lần hẹn tiếp theo để gửi form định kỳ.
- Số câu tối đa khi thai phụ có nhiều bệnh lý cùng lúc (hiện 20 câu).
- Danh mục dịch vụ và quy tắc đối chiếu với hướng dẫn chuẩn bị trước khám; ai là người chịu trách nhiệm duyệt và cập nhật.

### 13.3. Kỹ thuật cần xử lý

- Cột `model` của bảng chọn câu hỏi hiện lưu chuỗi cấu hình `hybrid:…|ollama:…` thay vì tên mô hình thật (tên thật nằm trong JSON thô); cần sửa để đúng quy tắc lưu vết.

## 14. Ghi chú về các điểm cần đối chiếu trước khi chốt

- PRD gốc mô tả đầu vào lịch hẹn là file xuất thủ công từ HIS và không có API HIS/EForm/WorldSMS. Bản diễn giải giữ nguyên nội dung này; cần xác nhận lại nguồn xuất file và tên hệ thống thực tế với khoa trước khi phát hành chính thức.
- PRD gốc có nội dung “AI đọc ghi chú” và trường đầu ra “nhịn ăn”, nhưng chưa mô tả đầy đủ một phân hệ gửi hướng dẫn chuẩn bị trước khám. Phần 6.3 là phần bổ sung của nhóm nghiệp vụ sản phẩm để hoàn thiện trải nghiệm nhắc hẹn.
- Các chỉ số hiện tại được đo trên dữ liệu giả, không được diễn giải thành hiệu quả đã chứng minh trên bệnh nhân thật.
- Các ngưỡng, hướng dẫn xét nghiệm, nội dung nhịn ăn và hướng dẫn y khoa khác phải được bác sĩ/khoa phê duyệt trước khi đưa vào cấu hình và gửi cho bệnh nhân.
