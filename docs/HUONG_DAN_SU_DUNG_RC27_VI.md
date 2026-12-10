# Hướng dẫn sử dụng RC.27

Thao tác nhập CSV/Excel, chạy, Tạm dừng/Tiếp tục, Recovery và xuất file **không đổi** so với RC.26. Tài liệu này chỉ ghi các điểm cần làm hoặc cần hiểu khác đi.

## 1. Cài đặt hoặc cập nhật từ RC.26
1. Trong RC.26, hoàn tất hoặc bỏ các phiên đang chạy hay tạm dừng; chúng không tiếp tục được trên worker RC.27.
2. Đối chiếu SHA256 của tệp tải về với `SHA256.json`: `Get-FileHash .\<tên tệp> -Algorithm SHA256`.
3. Đóng ứng dụng, chạy `ProductClassifierV2-0.4.0-rc.27-x64-Setup.exe`. Bộ cài dành cho người dùng hiện tại, không cần quyền admin. Dữ liệu, tài khoản Modal, phiên và tệp xuất ở `%LOCALAPPDATA%\ProductClassifierV2` được giữ nguyên. Dùng Portable thì giải nén và chạy `ProductClassifierV2.exe`.
4. Bộ cài chưa ký số, nên Windows SmartScreen có thể cảnh báo.

## 2. Cập nhật AI (bắt buộc một lần)
Vào **Cài đặt & Kết nối** → **Cập nhật AI**. Chưa cập nhật thì ứng dụng báo phiên bản worker không khớp và không tạo được phiên mới. Chỉ bấm khi không có job đang chạy hoặc tạm dừng.

### Khi hồ sơ ghi "Hết hạn phê duyệt"
Mỗi lần Owner/Manager xác nhận trong Thiết lập AI có hiệu lực **7 ngày**. Hết hạn thì Kết nối báo "Phê duyệt dùng AI của hồ sơ này đã hết hạn". Token Modal, lịch sử phiên và kết quả không bị ảnh hưởng.
1. Chọn hồ sơ, bấm **Thiết lập AI** (không cần nhập tệp).
2. Owner/Manager tick xác nhận. Ứng dụng gia hạn thêm 7 ngày; nếu worker còn là bản cũ thì cập nhật luôn (không tải lại model).

### Khi phê duyệt hết hạn trong lúc job Cloud đang chạy
Worker trên Modal tự dừng ở checkpoint khi hết hạn. Kết quả đã xong được giữ lại; không mất dòng nào.
1. Mở ứng dụng (hoặc bấm **Kết nối**). Ứng dụng tự kết nối ở chế độ **"Modal · Chỉ theo dõi"**: chỉ theo dõi và tải kết quả của phiên đã gửi. Không gửi được phiên mới, không Tiếp tục được, không đổi nguồn ảnh.
2. Chờ phiên đồng bộ xong. Phiên chuyển sang **Tạm dừng** (một phần), kết quả đã xong xem được ngay.
3. Owner/Manager bấm **Thiết lập AI**. Hộp xác nhận liệt kê phiên tạm dừng và nguồn ảnh được giữ nguyên. Không cần nhập tệp, không thêm được nguồn ảnh mới ở bước này. Tick xác nhận để gia hạn 7 ngày.
4. Bấm **Tiếp tục** trên phiên đó. Phiên chạy tiếp từ checkpoint, không tạo phiên mới, không chạy lại dòng đã xong.

Nếu Thiết lập AI báo "Đang có phiên hoạt động", phiên chưa đồng bộ xong: đợi rồi thử lại. Nếu báo có phiên tạm dừng và muốn dùng nguồn ảnh khác, hãy Tiếp tục hoặc Bỏ phiên đó trước. Cách tránh: trước job dài, xem "Hạn phê duyệt" và gia hạn sớm.

### Khi tệp có nguồn ảnh mới
Hồ sơ được duyệt qua Thiết lập AI chỉ tải ảnh từ các host HTTPS đã được xác nhận.
1. Nhập tệp, bấm chạy. Nếu tệp có host chưa xác nhận, ứng dụng mở hộp **Xác nhận nguồn ảnh** và liệt kê các host. Khi đang kết nối và đã nhập tệp, panel Cài đặt & Kết nối cũng có sẵn nút này.
2. Owner/Manager tick xác nhận. Ứng dụng tạm ngắt kết nối, xác nhận, tự kết nối lại và quay về màn hình chạy. Phê duyệt được tính lại 7 ngày.
3. Bấm chạy lại. Ứng dụng không tự chạy job.

### Các thông báo khác khi Kết nối
- **Modal từ chối token:** đăng nhập lại Modal hoặc nhờ IT cấp lại token.
- **Không kết nối được tới máy chủ Modal:** kiểm tra Internet/proxy rồi bấm Kết nối lại.
- **Worker AI trên Modal là phiên bản khác:** bấm **Cập nhật AI** khi không có phiên đang chạy hoặc tạm dừng.

## 3. Chạy job
- Nhập tệp → kiểm tra → **Chạy**. Có thể đóng máy; job chạy nền trên cloud.
- **Tạm dừng / Tiếp tục** và **Recovery** như RC.26.
- Xuất 5 tệp: `Personalized.csv`, `Fixed.csv`, `Failed.csv`, `Combined.csv`, `Combined.xlsx`.

## 4. Cách hiểu nhãn
- **FIX:** thiết kế bán lại nguyên trạng, kể cả đồ lưu niệm vận động viên (hình, tên, số áo nằm trong bố cục merchandise), người nổi tiếng và fan art.
- **PER:** có nội dung làm riêng cho một khách: ảnh riêng, tên người nhận, monogram, lời nhắn, số áo đặt riêng. Cùng một loại sản phẩm (ví dụ Key Fob) có thể là FIX hoặc PER tùy nội dung thiết kế.
- **FAILED:** lỗi tải/giải mã hoặc mô hình trả kết quả không hợp lệ. Không phải PER hay FIX.

## 5. Rà soát
Vẫn rà soát toàn bộ kết quả. Nên xem theo thứ tự:
1. Bộ lọc **Cần rà soát** (`needs_review`). Cờ này **bắt được rất ít lỗi** (3/18 trên mẫu nghiệm thu), nên không dùng thay cho rà soát.
2. Teamwear/đồ thể thao có tên và số được gán FIX: lỗi này **thường không bị gắn cờ**.
3. FAILED.

Confidence tối đa 60% ở dòng cần rà soát chỉ là mức trần để nhắc kiểm tra, không phải xác suất đúng.

## 6. Quay lui về RC.26
1. Hoàn tất hoặc bỏ job RC.27 đang chạy hay tạm dừng.
2. Cài lại `ProductClassifierV2-0.4.0-rc.26-x64-Setup.exe` (GitHub Releases `v0.4.0-rc.26`).
3. **Cập nhật AI** để đưa worker về RC.26. Dữ liệu và tài khoản được giữ.
