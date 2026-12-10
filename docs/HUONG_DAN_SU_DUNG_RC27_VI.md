# Hướng dẫn sử dụng RC.27: những điểm khác RC.26

Thao tác nhập CSV/Excel, chạy, Tạm dừng/Tiếp tục, Recovery và xuất file **không đổi**.

## Lần đầu sau khi cài
1. Hoàn tất hoặc bỏ các phiên RC.26 đang tạm dừng.
2. Cài đè bằng Setup (dữ liệu, tài khoản và lịch sử được giữ).
3. Vào kết nối Modal, bấm **Cập nhật AI**. Chưa cập nhật thì không tạo được phiên mới.

## Cách hiểu nhãn
- **FIX:** thiết kế bán lại nguyên trạng, kể cả đồ lưu niệm vận động viên, người nổi tiếng và fan art.
- **PER:** có nội dung làm riêng cho một khách: ảnh, tên, monogram, lời nhắn, số áo.
- **FAILED:** lỗi tải/giải mã hoặc mô hình trả kết quả không hợp lệ. Không phải PER hay FIX.

## Rà soát
Vẫn rà soát toàn bộ kết quả. Nên xem theo thứ tự:
1. Bộ lọc **Cần rà soát** (`needs_review`), nhất là PER chỉ dựa vào tên: hãy xem đó là merchandise bán đại trà hay hàng đặt riêng.
2. Teamwear/đồ thể thao có tên và số được gán FIX: lỗi này **thường không bị gắn cờ**.
3. FAILED.

Confidence tối đa 60% ở dòng cần rà soát chỉ là mức trần để nhắc kiểm tra, không phải xác suất đúng.
