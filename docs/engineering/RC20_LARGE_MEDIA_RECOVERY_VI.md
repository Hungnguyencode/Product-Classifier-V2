# RC.20 · Recovery ảnh vượt 30 MiB

Baseline RC.19 `7d96c0dad9c2aa52cc3c062e6be632c4eacebc53`, nhánh `codex/rc19-large-media-recovery`.

## Nguyên nhân

Đọc tĩnh notebook Final Recovery, cell 8 phân loại lỗi, cell 14 tải/giải mã, cell 16 ghép và cell 18 thực thi. Đối chiếu bảng nhóm lỗi trước Recovery với 152 sự kiện `RECOVERED` trong output cho đúng **144 dòng OVER_30MB**. CSV nhúng khớp byte với Root CSV. Cả 144 dòng đều FAILED trong artifact RC.14 và lần chạy Modal v7. Job v7 đã xử lý 816 dòng trong 2.337,76 giây theo đồng hồ engine, có 201 dòng đi qua lượt Recovery tự động và cứu được 0. Artifact v7 không ghi nguyên nhân media chi tiết theo URL.

V1 ghi khối 256 KiB vào file tạm với trần 140 MiB, dùng JPEG draft trước decode, giới hạn pixel và raster PDF theo trang. RC.19 giữ trần 30 MiB ở cả lượt đầu và Recovery, đồng thời mã `too_large` không đủ điều kiện Recovery. V1 sử dụng prompt và tiêu chí chấp nhận riêng trong notebook. RC.20 chỉ kế thừa kỹ thuật tải/giải mã.

## Hành vi RC.20

- Lượt phân loại thường giữ trần 30 MiB. Khi cả dòng không có media giải mã được, lưu hash tham chiếu chạm trần vào checkpoint và ưu tiên các dòng này trong Recovery.
- Recovery chỉ stream tham chiếu đã ghi nhận vượt trần. Giữ nguyên HTTPS, kiểm địa chỉ công cộng, xác minh TLS, allowlist và kiểm lại redirect. Giới hạn 140 MiB theo cả header và số byte đọc, không tiếp tục tải với lỗi dung lượng hay quyền truy cập. File tạm tự dọn. Một file lớn được stream/giải mã tại một thời điểm mỗi worker. Mục tiêu deadline stream 90 giây giữa các lần đọc, cùng timeout socket đã có.
- JPEG dùng draft rồi mới decode, giới hạn nguồn 240 triệu pixel hoặc giới hạn chặt hơn của Pillow. Tối đa 24 triệu pixel sau draft và với ảnh non-JPEG. Giữ kích thước ảnh đầu vào V2 là cạnh 1.400. PDF mở trực tiếp từ file, kiểm tra mật khẩu và pixel, raster tối đa bốn trang. Các giới hạn giảm đỉnh bộ nhớ, chưa có số đo RSS trên T4.
- Log `RECOVERY_MEDIA` ghi chỉ số dòng, phase và mã dung lượng, HTTP, quyền, redirect, DNS, timeout hoặc decode. Log `RECOVERY_INFERENCE` ghi thất bại suy luận. Log không ghi URL, query, nội dung phản hồi hay credential. Chỉ kết quả V2 thành công mới được ghép theo định danh dòng gốc; toàn bộ kết quả thành công trước đó được giữ.

## PO chạy mẫu tám dòng

1. Sau khi đối soát không còn phiên active/UNKNOWN, mở RC.20, chọn đúng hồ sơ và dùng **Cập nhật AI**. v7 có cả compatibility hash và bundle cũ, nên chỉ đọc/đối soát được. Không gửi mẫu mới trước khi update và kết nối thành công. Giữ Secret, scope, cache, Volume, Dict và các job cũ.
2. Nhập `runtime/final-completion-private/rc20-large-pilot/candidates.csv`, kiểm đúng **8 dòng** và scope thực tế rồi chạy đúng mẫu. File CSV và mapping riêng tư ở ngoài Git và gói phân phối. SHA-256 CSV `1d18d7a0320d0067c12a7b7373b4ebe07b962faf7f6f017ce700d6863a3df1ab`.
3. Tải đủ năm tệp. Đối chiếu log theo dòng với mapping cục bộ. Kiểm tổng PER+FIX+FAILED bằng 8, các dòng FAILED có classification trống, và xem trực tiếp các dòng V2 cứu được. Giữ kết quả mẫu riêng. Chưa chạy lại 816 dòng.

Hai fingerprint RC.20 đã đối chiếu ở client và worker payload. Compatibility `b7ed3f86a0035fab524c168b95d20d11856af1539c2afc334d9e8f1cdc532603`. C05 bundle `f0393884a4070175c335d97229ef5748865faefd6a507f75529db4bcebaf32d8`. RC.19/v7 vẫn có pin riêng, tương ứng bundle cũ. Mẫu khách hàng, cloud/GPU và chất lượng Recovery thực tế còn NOT TESTED.
