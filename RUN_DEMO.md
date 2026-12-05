# RUN DEMO · Product Classifier V2

Hướng dẫn trải nghiệm ứng dụng từ mã nguồn trên Windows, sử dụng Local Web và chế độ Demo. Không cần GPU rời hoặc tài khoản Modal để xem giao diện mô phỏng.

> Demo không chạy inference thật, không dùng để đo độ chính xác, coverage hoặc chi phí AI. Các bước dưới đây dựa trên README và báo cáo chạy source của dự án (RC.25, cập nhật cho RC.26). Chưa được chạy lại từ một clone sạch trong quá trình soạn tài liệu này.

## 1. Chuẩn bị

- Windows x64.
- Git và Python 3.12 (khuyến nghị x64).
- PowerShell hoặc Windows Terminal.
- Kết nối mạng để tải mã nguồn và dependencies.

Kiểm tra:

```powershell
git --version
py -3.12 --version
```

Nếu máy không có Python Launcher `py`, dùng `python` sau khi xác nhận `python --version` là 3.12. Không cài thêm Python nếu đã có đúng phiên bản.

## 2. Lấy mã nguồn

```powershell
git clone https://github.com/Hungnguyencode/Product-Classifier-V2.git
cd Product-Classifier-V2
```

Nhánh mặc định `main` chứa mã nguồn đã dọn dẹp và tài liệu mới. Nếu đã có repository, mở đúng thư mục thay vì clone thêm bản sao.

## 3. Tạo môi trường Python riêng

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[parity,modal]"
```

Các extras `parity,modal` được ghi trong hướng dẫn chạy source của dự án. Nếu muốn thử các đường xử lý ảnh/PDF local cần dependency bổ sung:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[media]"
```

Không cần cài extra `models` hoặc tải model weights để chạy Demo. Các lệnh trên tạo môi trường local riêng cho dự án, không triển khai worker Modal.

## 4. Khởi động ứng dụng

Kích hoạt môi trường rồi chạy launcher được cung cấp trong repository:

```powershell
.\.venv\Scripts\Activate.ps1
.\scripts\launch_local_ui.bat
```

Nếu PowerShell không cho phép chạy script kích hoạt, có thể dùng Command Prompt với môi trường đã tạo, thay vì thay đổi chính sách bảo mật:

```bat
.venv\Scripts\activate.bat
scripts\launch_local_ui.bat
```

Muốn xem giao diện trong cửa sổ Desktop (WebView2) thay vì trình duyệt, cài thêm dependency build rồi chạy trực tiếp, không cần `PYTHONPATH`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r packaging/windows/requirements-build.txt
.\.venv\Scripts\python.exe packaging\windows\desktop.py
```

Mở địa chỉ được launcher in ra. Theo hướng dẫn gốc, địa chỉ mặc định là:

[http://127.0.0.1:8501](http://127.0.0.1:8501)

Nếu cổng đã được sử dụng hoặc launcher báo lỗi, kiểm tra log thực tế; không tắt các tiến trình không xác định. Giữ terminal mở khi dùng Local Web.

![Màn hình nhập dữ liệu](docs/assets/02-nhap-du-lieu.png)

## 5. Thử luồng nghiệp vụ

1. Mở **Phân loại mới**. Kiểm tra ứng dụng đang ở chế độ thử nghiệm (Demo), không kết nối AI thật.
2. Dùng CSV hoặc Excel `.xlsx` tự tạo, không chứa thông tin khách hàng hay URL riêng tư. Tệp nhập được giới hạn 15 MiB (RC.25 và RC.26).
3. Chọn bảng tính nếu có, kiểm tra khớp cột, xem trước dữ liệu và chọn một phạm vi nhỏ (ví dụ 3–5 dòng).
4. Chọn **Chạy thử nghiệm (Giả lập)** nếu nút đó xuất hiện. Không chọn phân loại AI thật khi chỉ muốn xem demo.
5. Xem tiến độ, lịch sử, kết quả chi tiết và trung tâm xuất tệp.

Cấu trúc bảng đầu vào tham chiếu từ bộ dữ liệu nghiên cứu:

| Cột | Ý nghĩa |
| --- | --- |
| `provider` | Nguồn / nhà cung cấp |
| `title` | Tiêu đề sản phẩm |
| `product_type` | Loại sản phẩm |
| `size` | Kích thước |
| `thumbnail` | Tham chiếu ảnh xem trước |
| `designs` | Tham chiếu media thiết kế |

Tạo dữ liệu mẫu và dùng media tự sở hữu hoặc được phép sử dụng nếu cần. Kiểm tra bước khớp cột trong UI; không giả định mọi cột đều bắt buộc. Các kết quả Demo chỉ là mô phỏng. Tài liệu này không cung cấp dataset khách hàng hay khẳng định một fixture cụ thể có thể nhập trực tiếp.

## 6. Kiểm thử mã nguồn (tùy chọn)

Từ thư mục repository:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
```

Một số test Desktop, packaging hoặc lifecycle cần thêm dependency build. Cài trong môi trường riêng nếu cần:

```powershell
.\.venv\Scripts\python.exe -m pip install -r packaging/windows/requirements-build.txt
```

Sau đó chạy lại test. Phạm vi kiểm thử có thể khác giữa `main` và tag phát hành. Xem [HANDOFF.md](HANDOFF.md) để biết trạng thái đã báo cáo; không mặc định mọi test sẽ PASS trên máy mới.

## 7. Muốn chạy Desktop thực tế?

Người dùng cuối không cần chạy Python hay build. Tải [RC.26 Performance Edition](https://github.com/Hungnguyencode/Product-Classifier-V2/releases/tag/v0.4.0-rc.26); RC.25 vẫn có trên trang Releases để quay lui.

- Ưu tiên kiểm tra Portable trước khi thử trên thiết bị mới.
- Đối chiếu SHA-256 của tệp tải về với `SHA256.json`. Ví dụ, tại thư mục tải xuống:

```powershell
Get-FileHash .\ProductClassifierV2-0.4.0-rc.26-x64-Portable.zip -Algorithm SHA256
```

- Bản phát hành chưa ký số và chưa nghiệm thu đầy đủ trên máy sạch. Không bỏ qua chính sách bảo mật hoặc cảnh báo khi chưa xác minh nguồn và quyền cài đặt.

Nếu cần build từ mã nguồn, dùng `packaging/windows/build.ps1`, CPython 3.12.6 AMD64, `packaging/windows/requirements-build.txt` và NSIS 3.12 theo tài liệu đóng gói trong [docs/README.md](docs/README.md). Tài liệu demo này không đưa lệnh build suy đoán hoặc yêu cầu triển khai GPU.

## 8. Muốn chạy AI thật trên Modal?

Chỉ thực hiện khi có workspace và tài khoản được cấp quyền hợp lệ. Vào **Cài đặt & Kết nối** trong ứng dụng và tham khảo tài liệu onboarding/runbook trong [docs/README.md](docs/README.md).

AI thật có thể gửi dữ liệu và tham chiếu media lên cloud, đồng thời phát sinh chi phí compute. Kiểm tra quyền xử lý dữ liệu, giới hạn chi phí và worker trước khi chạy lô mới. Không đưa token, `.env`, `admin.json`, dữ liệu khách hàng hoặc kết quả thực tế lên GitHub.

## 9. Kết thúc demo

Dừng phiên Local Web bằng `Ctrl+C` tại terminal chạy launcher. Nếu đang ở chế độ AI thật, cần kiểm tra trạng thái job trước khi tắt; việc đóng UI không đồng nghĩa với dừng job cloud.

Môi trường `.venv` chỉ dùng local, không commit lên Git. Nếu chưa dùng tiếp, có thể đóng terminal và xóa môi trường riêng này sau khi chắc chắn không có tiến trình nào sử dụng.

---

[← README chính](README.md) · [Tài liệu vận hành](docs/README.md) · [Trạng thái bàn giao](HANDOFF.md)
