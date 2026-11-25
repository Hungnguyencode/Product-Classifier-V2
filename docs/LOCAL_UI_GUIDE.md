# Hướng dẫn Sử dụng & Quản trị — Phân loại Sản phẩm V2 (Local UI)

Tài liệu gồm hai phần tách biệt: **Phần A cho Nhân viên** (3 bước đơn giản hàng ngày) và **Phần B cho Quản trị viên** (cấu hình một lần).

---

## Phần A — Hướng dẫn cho Nhân viên (Quy trình 3 bước)

Nhân viên **không cần** nhập mã phê duyệt, tài khoản Kaggle, API token hay cấu hình GPU.

### Khởi chạy ứng dụng
- Nhấp đúp tệp [scripts/launch_local_ui.bat](../scripts/launch_local_ui.bat). Trình duyệt sẽ tự động mở tại `http://127.0.0.1:8501`.

### 3 bước sử dụng hàng ngày
1. **Bước 1 — Tải tệp sản phẩm (CSV hoặc XLSX)**:
   - Kéo-thả hoặc nhấn **Chọn tệp** để mở file `.csv` (`;` hoặc `,`, UTF-8) hoặc `.xlsx` (tối đa 15 MiB).
   - Tệp cần có đủ 6 cột gốc: `provider, title, product_type, size, thumbnail, designs`.
   - Ứng dụng sẽ kiểm tra ngay và hiển thị tổng số sản phẩm sẵn sàng.
2. **Bước 2 — Bắt đầu phân loại**:
   - Nhấn **Phân loại bằng AI thật** để gửi xử lý tự động (hệ thống tự động nộp phiên, theo dõi trạng thái, tiếp tục từ checkpoint nếu tạm dừng và tổng hợp kết quả).
   - *(Nút **Chạy thử nghiệm (Giả lập)** được tách riêng chỉ dùng để kiểm thử quy trình bằng dữ liệu giả lập, không phải suy luận AI thật.)*
   - Trong lúc GPU từ xa đang xử lý, trạng thái từ xa được hiển thị rõ ràng; số dòng xử lý chỉ cập nhật sau khi có kết quả xác minh (ứng dụng không hiển thị tiến độ giả lập).
   - Nếu đóng và mở lại ứng dụng giữa chừng, phiên đang chạy hoặc đã hoàn tất sẽ tự động hiển thị tại mục **Các phiên phân loại đã lưu / khôi phục trên máy** để bạn nhấn **Theo dõi**, **Tiếp tục** hoặc **Mở lại**.
3. **Bước 3 — Tải kết quả**:
   - Khi trạng thái báo **Hoàn tất (COMPLETED)**, tải các tệp đã bảo vệ chống công thức bảng tính độc hại:
     - `Personalized.csv` — **Cá nhân hóa (PER)**
     - `Fixed.csv` — **Cố định (FIX)**
     - `Failed.csv` — **Lỗi xử lý (FAILED)** (nhãn kinh doanh để trống, tách biệt hoàn toàn lỗi kỹ thuật)
     - `Combined.csv` / `Combined.xlsx` — **Tổng hợp toàn bộ sản phẩm**

---

## Phần B — Hướng dẫn cho Quản trị viên (Cấu hình một lần)

### 1. Cài đặt môi trường tối thiểu (Windows)
1. Cài đặt **Python 3.10+** (bật *Add Python to PATH*).
2. Cài đặt thư viện cần thiết:
   ```powershell
   pip install openpyxl
   ```
   *(Để chạy remote Kaggle C05, cài thêm `kaggle` CLI chính thức và cấu hình `%USERPROFILE%\.kaggle\kaggle.json` bên ngoài repo; tuyệt đối không commit token vào Git hay đặt vào cấu hình ứng dụng.)*

### 2. Tạo tệp cấu hình quản trị (`runtime/local_ui/admin_config.json`)
Thư mục `runtime/` đã được `.gitignore` loại trừ. Quản trị viên điền một lần:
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
- **Single GPU mặc định**: `"qwen_devices": [0]`.
- **Dual GPU (tùy chọn quản trị viên)**: đổi thành `"qwen_devices": [0, 1]` khi môi trường remote có 2× T4 và đã được duyệt.
- Các thao tác cục bộ (xác thực CSV/XLSX, Chế độ thử nghiệm, mở lại kết quả đã lưu) hoạt động bình thường không cần quyền remote.

### 3. Xử lý sự cố thường gặp
- **Hết hạn xác thực Kaggle**: Kiểm tra lại `%USERPROFILE%\.kaggle\kaggle.json` và xác minh tài khoản Kaggle CLI.
- **Hết hạn mức GPU (Quota)**: Kiểm tra quota tuần của tài khoản Kaggle; không tạo nhiều tài khoản để né quota.
- **Chẩn đoán kỹ thuật**: Mở mục thu gọn **Khu vực Quản trị viên & Kiểm thử kỹ thuật (C03 / C05)** ở cuối giao diện để xem `job_id`, `remote_ref`, `attempt`, `devices` và thông báo lỗi kỹ thuật gốc.
