# Product Classifier V2 · Hướng dẫn nghiệm thu bản Desktop (RC.25)

Phiên bản `0.4.0-rc.25` (Windows x64, **chưa ký số**). Đây là **ứng viên nghiệm thu**, chưa phải phát hành. Khác biệt duy nhất so với RC.23: giao diện mở trực tiếp trong **cửa sổ ứng dụng Windows** thay vì launcher nhỏ + trình duyệt. AI, model, GPU T4, quy tắc PER/FIX/FAILED, Recovery và dữ liệu **giữ nguyên RC.23**; cách dùng nghiệp vụ vẫn theo [hướng dẫn RC.23](HUONG_DAN_SU_DUNG_CONG_TY_RC23_VI.md). Chi tiết kỹ thuật: [RC25_DESKTOP_EDITION_VI.md](engineering/RC25_DESKTOP_EDITION_VI.md).

> Nhân viên vẫn **rà soát thủ công 100% dòng PER, FIX và FAILED** trước khi dùng kết quả.

## 1. Chuẩn bị
1. Lấy `ProductClassifierV2-0.4.0-rc.25-x64-Setup.exe` (hoặc `…-Portable.zip`) và `SHA256.json`.
2. Đối chiếu: `Get-FileHash <tệp> -Algorithm SHA256`.

| Tệp | SHA-256 |
|---|---|
| Setup | `7c6d2d77c14ef08a46c21828d62e646a888cd382bd1909d7b16f7e09a2231a22` |
| Portable | `e99667a4ee312b43224a13c2d3cd795e1e6f21d788afb6d5b95b0e8915426b75` |

3. Giữ sẵn bộ cài RC.23 (`ProductClassifierV2-0.4.0-rc.23-x64-Setup.exe`, sha256 `1e127e14…0a0e`) để quay lui.
4. Sao chép `%LOCALAPPDATA%\ProductClassifierV2\jobs` và `config` làm bản lưu trước khi đổi phiên bản.
5. Kiểm tra WebView2 Runtime (Windows 11 có sẵn): **Settings → Apps → Installed apps** có "Microsoft Edge WebView2 Runtime". Không có thì ứng dụng vẫn chạy ở chế độ trình duyệt (mục 3, bước D1).

## 2. Cài đặt
Đóng ứng dụng nếu đang mở (kể cả bản RC.23), chạy Setup. Vị trí cài, lối tắt, thư mục dữ liệu **giống RC.23**. Bản Portable: giải nén, chạy `ProductClassifierV2\ProductClassifierV2.exe`.

## 3. Checklist nghiệm thu
Ghi Đạt/Không đạt và ghi chú cho từng dòng. Dùng tệp mẫu **không chứa dữ liệu khách hàng** cho các bước A–C.

| # | Thao tác | Kết quả mong đợi |
|---|---|---|
| A1 | Mở lối tắt **Product Classifier V2** | Một cửa sổ "Product Classifier V2" hiện giao diện chính (Tổng quan). **Không** có launcher nhỏ, **không** mở trình duyệt. Icon ứng dụng ở thanh tiêu đề và taskbar. |
| A2 | Kéo giãn, phóng to, thu nhỏ, khôi phục cửa sổ | Giao diện co giãn đúng, không vỡ bố cục. |
| A3 | Đổi Chế độ Sáng/Tối, đóng và mở lại ứng dụng | Lựa chọn được giữ. |
| A4 | Khi ứng dụng đang mở, bấm lối tắt lần nữa (kể cả khi cửa sổ đang thu nhỏ) | Không mở cửa sổ thứ hai; cửa sổ đang có được khôi phục và đưa lên trước. |
| A5 | Menu **Ứng dụng → Mở thư mục dữ liệu** | Explorer mở `%LOCALAPPDATA%\ProductClassifierV2`. |
| A6 | Menu **Ứng dụng → Tải lại giao diện**; **Mở giao diện trong trình duyệt** | Giao diện tải lại; trình duyệt mặc định mở cùng giao diện (tùy chọn, dùng khi cần). |
| B1 | **Phân loại mới** → **Chọn tệp từ máy tính** → chọn `.csv` | Hộp thoại Open của Windows (lọc CSV/XLSX); sau khi chọn, hiện tên tệp, số dòng, ánh xạ cột. |
| B2 | Như B1 với `.xlsx` | Như B1, chọn được worksheet. |
| B3 | Kéo thả tệp `.csv` từ Explorer vào ô nhập | Tệp được nhận như B1. *(chưa kiểm thử bởi đội phát triển)* |
| B4 | Chạy **Thử nghiệm (Giả lập)** với tệp mẫu → **Trung tâm xuất tệp** → **Tải xuống** từng tệp (5 tệp) | Mỗi lần hiện hộp thoại **Save as**, tên gợi ý đúng (`Personalized.csv`, …, `Combined.xlsx`); tệp lưu mở được. |
| C1 | **Cài đặt & Kết nối** → thêm tài khoản → đăng nhập Modal qua trình duyệt | Trang Modal mở trong **trình duyệt mặc định**; cửa sổ ứng dụng giữ nguyên; sau khi duyệt, ứng dụng báo kết nối. |
| C2 | Menu **Ứng dụng → Chứng thực Modal (cục bộ)…** (hoặc nút tương ứng trong giao diện) | Hộp thoại nhập Token ID/Secret hoặc tệp JSON do IT cấp hiện **trên** cửa sổ ứng dụng; xác minh và lưu như RC.23. |
| C3 | Kết nối workspace đã có AI | Không có thông báo "Worker Modal cũ" nếu workspace đang chạy worker RC.23 (RC.25 dùng cùng worker). |
| C4 | Chạy một phiên AI thật nhỏ (vài dòng được phép) | Tiến độ, kết quả, xuất tệp như RC.23. |
| C5 | Trong lúc C4 đang chạy, đóng cửa sổ (nút X hoặc **Ứng dụng → Thoát**) | Hộp thoại cảnh báo phiên Cloud vẫn chạy trên Modal và tính phí; chọn **No** thì cửa sổ ở lại. |
| C6 | Đóng lại, chọn **Yes**; mở lại ứng dụng | Ứng dụng thoát. Mở lại: tự kết nối lại, phiên vẫn theo dõi được và tải kết quả được. |
| C7 | Đóng ứng dụng rồi mở lại ngay lập tức | Cửa sổ mở bình thường (có thể chậm vài giây). |
| D1 | *(Máy không có WebView2, nếu có)* Mở ứng dụng | Thông báo không mở được cửa sổ Desktop, rồi launcher cũ + trình duyệt như RC.23. Dùng được đầy đủ. |
| D2 | Đang chạy Demo, thử đóng cửa sổ | Thông báo chờ Demo hoàn tất; cửa sổ không đóng. |
| E1 | Gỡ cài đặt (Settings → Apps) | Gỡ sạch thư mục cài và lối tắt; **không** xóa `%LOCALAPPDATA%\ProductClassifierV2` (dữ liệu, cấu hình, hồ sơ `webview2`). |
| E2 | Quay lui: cài Setup RC.23 đè lên RC.25 | RC.23 chạy (launcher + trình duyệt), thấy đủ lịch sử phiên cũ; không cần Cập nhật AI. |

Nếu cửa sổ trắng hoặc lỗi: xem `%LOCALAPPDATA%\ProductClassifierV2\desktop.log` (không chứa token). Có thể chạy tạm chế độ trình duyệt bằng lệnh `ProductClassifierV2.exe --browser`.

## 4. Khác biệt cần biết khi dùng
- Trong cửa sổ không dùng F5, Ctrl+R, Ctrl+F, Ctrl+P hay menu chuột phải. Tải lại bằng menu **Ứng dụng → Tải lại giao diện**; cần tìm kiếm/in thì **Mở giao diện trong trình duyệt**.
- Đóng cửa sổ = thoát ứng dụng. Phiên Cloud đã gửi vẫn chạy trên Modal; mở lại ứng dụng để theo dõi và tải kết quả (như RC.23 khi đóng launcher).
- Đăng nhập Modal vẫn mở bằng trình duyệt mặc định (yêu cầu của Modal).

## 5. Ký ghi nhận
| Vai trò | Họ tên | Ngày | Kết quả (Đạt / Không đạt + ghi chú) |
|---|---|---|---|
| IT/quản trị | | | |
| Người nghiệm thu | | | |
| PO | | | |
