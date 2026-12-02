# Product Classifier V2 · Hướng dẫn người dùng

## Cài và chạy thử

1. Nhận bộ cài và `SHA256.json` từ kênh IT đã duyệt. Nhờ IT đối chiếu mã SHA-256 và phê duyệt thực thi theo chính sách máy trạm. Bản nghiệm thu chưa ký số. Nếu Windows hoặc công cụ bảo vệ chặn, chuyển cho IT xác minh.
2. Chạy `Setup.exe` bằng tài khoản Windows của bạn, rồi mở **Product Classifier V2** từ Desktop hoặc Start Menu. Với Portable, giải nén toàn bộ và chạy `ProductClassifierV2.exe`. Ứng dụng mở giao diện trên localhost. Nếu trình duyệt chưa mở, dùng nút mở giao diện trong cửa sổ Windows của app. Lần đầu bắt đầu ở chế độ Demo.
3. **Phân loại mới** → chọn `demo-4-rows.csv` → chọn toàn bộ hoặc **Chọn khoảng dòng**. Số dòng bắt đầu từ 1 sau tiêu đề. Với XLSX, chọn worksheet cần dùng. Kiểm tra bốn trường thông tin (`provider`, `title`, `product_type`, `size`) và ít nhất một trong hai cột hình (`designs`, `thumbnail`). Nhấn **Cập nhật xem trước** sau khi đổi phạm vi hoặc cột.
4. Chọn **Chạy thử nghiệm (Giả lập)**. Kỳ vọng fixture đủ bốn dòng là 2 PER, 1 FIX, 1 FAILED. Điểm Demo do chương trình mô phỏng.
5. Mở **Kết quả chi tiết** và **Trung tâm xuất tệp**. Tải `Personalized.csv`, `Fixed.csv`, `Failed.csv`, `Combined.csv`, `Combined.xlsx`. Kiểm đủ số dòng trong Combined và đúng dòng nguồn đã chọn. FAILED là lỗi kỹ thuật, ô phân loại để trống.

## Khi Leader đã mở chạy AI đúng phạm vi

Chỉ gửi các dòng và media được duyệt. Kiểm tra hồ sơ công ty đã kết nối trước khi chọn **Phân loại bằng AI thật**. Khi tạm dừng, mở đúng phiên từ **Lịch sử phiên**, kết nối lại hồ sơ gốc và bấm **Tiếp tục phiên** một lần. Với UNKNOWN, liên hệ Leader để đối soát lượt đang chạy. Giữ nguyên job ID và selection.

Rà soát thủ công tất cả dòng PER, FIX và FAILED trong pilot. Điểm AI là mức tự ước lượng của mô hình cho artwork được chọn. Kiểm tra nội dung, nguồn ảnh, lý do và lỗi trước khi dùng kết quả.
