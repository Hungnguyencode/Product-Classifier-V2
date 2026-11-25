# Hướng dẫn Cài đặt & Khởi chạy Local UI — Product Classifier V2

Tài liệu ngắn gọn dành cho quản trị viên (cài đặt một lần) và nhân viên vận hành hàng ngày trên Windows.

---

## 1. Cài đặt (Quản trị viên — thực hiện một lần)

1. Cài đặt **Python 3.10+** (bật tùy chọn *Add Python to PATH*).
2. Từ thư mục gốc của repo, cài đặt gói tối thiểu cần cho Local UI & IO:
   ```powershell
   pip install openpyxl
   ```
   *(Nếu chạy chế độ remote Kaggle C05, cài thêm `kaggle` CLI chính thức và đặt tệp xác thực `%USERPROFILE%\.kaggle\kaggle.json` bên ngoài repo; không bao giờ đưa token vào Git hoặc file cấu hình ứng dụng.)*
3. Tạo tệp cấu hình quản trị tại `runtime/local_ui/admin_config.json` (thư mục `runtime/` đã bị loại trừ bởi `.gitignore`):
   ```json
   {
     "kaggle_owner": "your-kaggle-owner",
     "written_approval": "PO-RUN-APPROVAL-REF",
     "provider_permitted": true,
     "data_approval": "PO-DATA-APPROVAL-REF",
     "media_hosts": ["approved-cdn.example.com"],
     "qwen_devices": [0],
     "max_seconds": 1800,
     "poll_interval_seconds": 30,
     "auto_resume": true
   }
   ```
   - **Mặc định tạm thời (Provisional default)**: **Single GPU** (`"qwen_devices": [0]`).
   - **Tùy chọn Dual GPU (dành riêng cho quản trị viên)**: đổi thành `"qwen_devices": [0, 1]` khi môi trường remote có 2× T4 và đã được PO chấp thuận.
   - Nếu chưa bật `"provider_permitted": true` hoặc thiếu phê duyệt, ứng dụng tự động khóa chế độ chạy thật và chỉ cho phép **Demo Mode** (dữ liệu tổng hợp).

---

## 2. Khởi chạy (Nhân viên hàng ngày)

- **Cách 1 (Khuyến nghị)**: Nhấp đúp tệp [scripts/launch_local_ui.bat](../scripts/launch_local_ui.bat). Trình duyệt sẽ tự mở tại `http://127.0.0.1:8501`.
- **Cách 2 (PowerShell)**:
  ```powershell
  $env:PYTHONPATH = "src"
  python -X utf8 -m product_classifier.local_ui --host 127.0.0.1 --port 8501
  ```

---

## 3. Quy trình làm việc & Khôi phục sau khi đóng ứng dụng

1. **Choose File**: Kéo-thả hoặc chọn file `.csv` (`;` hoặc `,`, UTF-8) hoặc `.xlsx` có đủ 6 cột gốc (`provider, title, product_type, size, thumbnail, designs`).
2. **Start Classification**: Nhấn **Start Classification** (chạy thật qua C05 khi admin đã cấu hình; tách biệt hoàn toàn với nút **Start Classification (Demo)**).
3. **Monitor & Khôi phục sau khi tắt/mở lại ứng dụng**:
   - Mọi job C05 được lưu tự động trên ổ đĩa trong `runtime/local_ui/c05_jobs/`.
   - Khi mở lại ứng dụng, danh sách **Saved / Recovered Jobs** tự động hiển thị các job trước đó:
     - Job đang chạy / `UNKNOWN`: nhấn **Monitor** để tiếp tục kiểm tra trạng thái (ứng dụng chặn gửi trùng attempt mới).
     - Job `INTERRUPTED` (`PARTIAL`): nhấn **Resume** để tiếp tục từ checkpoint đã xác minh, hoặc tải bản xuất partial.
     - Job `COMPLETED`: tải lại ngay các tệp `Personalized.csv`, `Fixed.csv`, `Failed.csv`, `Combined.csv`, `Combined.xlsx`.
4. **Export Results**: Tải tệp kết quả đã chống công thức độc hại (formula-injection safe) và tách biệt lỗi kỹ thuật (`Failed.csv`, nhãn trống) khỏi nhãn kinh doanh (`PER`/`FIX`).
