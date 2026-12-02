# Hướng dẫn sử dụng nhanh · Leader & Vận hành (RC.9)

Quy trình đầy đủ chỉ gồm **7 bước đơn giản** (không cần PowerShell, không cần Python, không cần tích chọn tên miền hay nhập mã phê duyệt):

1. **Mở ứng dụng** **Product Classifier V2** từ Start Menu hoặc Desktop.
2. Vào **Cài đặt & Kết nối**, chọn tài khoản Modal đã lưu hoặc nhấn **+ Thêm tài khoản → Đăng nhập qua trình duyệt** và chọn đúng workspace công ty trên Modal.
3. Nhấn **Kết nối**. Hệ thống tự nhận diện workspace, môi trường và ứng dụng AI sẵn có (nếu có) và xác minh quyền tài khoản thực tế.
4. Nếu tài khoản chưa có hạ tầng AI, nhấn một nút duy nhất **Thiết lập AI**, đọc ngắn gọn tên workspace & chi phí dự kiến, tích xác nhận và chờ hệ thống tự triển khai + tải 4 mô hình + tự kết nối.
5. Vào **Phân loại mới**, kéo thả hoặc chọn tệp **CSV** / **Excel (.xlsx)** (mặc định xử lý toàn bộ tệp, ví dụ đủ 4.409 dòng Root CSV).
6. Nhấn **Phân loại bằng AI thật** một lần duy nhất. Hệ thống tự nhận diện nguồn ảnh HTTPS an toàn và tự chia nhiều lượt GPU, tự nối tiếp cho đến khi hoàn tất toàn bộ tệp.
7. Xem kết quả chi tiết (`PER`, `FIX`, `FAILED`) và tải đủ **5 tệp xuất** (`Combined.xlsx`, `Combined.csv`, `Personalized.csv`, `Fixed.csv`, `Failed.csv`) tại **Trung tâm xuất tệp**.

## Quản lý tài khoản & Bảo mật nền (IT)

- **Chuyển / Ngắt / Xóa tài khoản**: Khi không có phiên đang chạy, chọn **Ngắt kết nối**, đổi sang tài khoản khác hoặc nhấn **Xóa tài khoản** (nhập tên hồ sơ để xác nhận; chỉ xóa tệp cục bộ trên máy, giữ nguyên lịch sử phân loại và dữ liệu trên Modal).
- **Chính sách nguồn ảnh tự động & SSRF**: Backend tự trích các tên miền HTTPS công cộng hợp lệ trong tệp CSV/XLSX để đồng bộ phạm vi cho từng phiên chạy; mọi đường dẫn không phải HTTPS (`http://`, đường dẫn nội bộ) hoặc IP nội bộ/redirect không hợp lệ đều bị chặn ở tầng worker và xử lý theo hợp đồng thumbnail fallback / `FAILED` (`classification` để trống) mà không làm dừng cả lô dữ liệu.
- **Xác minh quyền & Audit**: Chỉ tài khoản có vai trò Owner/Manager xác minh trực tiếp qua Modal SDK mới tự tạo/cập nhật phạm vi `<app>-scope` (hạn 7 ngày, ghi nhật ký kiểm toán không chứa bí mật trong `config/modal-scope-audit/`). Không đóng gói credential cá nhân vào bộ cài và không dùng billing của workspace khác làm dự phòng.
- **Tùy chọn nâng cao**: Tên ứng dụng, môi trường, giới hạn giây mỗi lượt GPU (`300s`) và kiểm tra kết nối/workspace được gom gọn trong mục **Nâng cao**.
- **Lưu ý chất lượng Pilot**: Nhân sự vẫn rà soát 100% kết quả pilot `PER`/`FIX`/`FAILED`. Khi kết thúc pilot, IT thu hồi token và dừng/dọn tài nguyên trên Modal Dashboard theo quy trình nội bộ.
