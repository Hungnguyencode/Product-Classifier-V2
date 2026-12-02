# Product Classifier V2 · Hướng dẫn nhanh cho Leader

1. Mở ứng dụng từ bộ cài Windows x64 được IT duyệt. Trong **Cài đặt & Kết nối**, chọn **Thêm tài khoản Modal**, đăng nhập trên trang Modal và chọn workspace công ty. Nếu đã có hồ sơ hợp lệ, chọn lại hồ sơ đó.
2. Chọn **Kết nối**. Đối chiếu tên workspace và trạng thái. Nếu ứng dụng yêu cầu **Thiết lập AI**, Owner/Manager xác nhận chi phí và quyền công ty trong hộp thoại. Ứng dụng triển khai khi cần và dùng lại cache nếu hiện diện. Đăng nhập hoặc Kết nối không tự mở phạm vi mới.
3. Trong **Phân loại mới**, nhập CSV/XLSX, kiểm sheet, cột và khoảng dòng rồi xem trước. Khi có nguồn HTTPS mới, giữ tệp đã chọn, ngắt kết nối và trở lại **Thiết lập AI** để Owner/Manager xác nhận danh sách tự nhận diện. Chọn lại **Kết nối** sau khi hoàn tất. Các nguồn phải thuộc phạm vi đã được công ty phê duyệt.
4. Chọn **Phân loại bằng AI thật**. Theo dõi tiến độ. Nếu cần Resume sau restart, chọn đúng tài khoản và deployment gốc rồi mở cùng job. Nếu thấy UNKNOWN, chuyển Leader/IT đối soát lượt cũ trước khi thao tác tiếp.
5. Vào **Kết quả chi tiết** và **Trung tâm xuất tệp**. Tải `Personalized.csv`, `Fixed.csv`, `Failed.csv`, `Combined.csv` và `Combined.xlsx`. Rà soát tất cả dòng pilot. FAILED là lỗi kỹ thuật và để trống ô phân loại.

Đổi tài khoản hoặc ngắt kết nối sau khi đối soát các lượt đang chạy. Lịch sử và checkpoint cục bộ vẫn được giữ. Hoàn thành các job tạm dừng trước khi cập nhật deployment hoặc scope để giữ khả năng Resume. Dùng `demo-4-rows.csv` với chế độ Demo. Với AI thật, chỉ gửi dữ liệu và media đã được phê duyệt trong workspace công ty.
