# R05 · Kiểm thử Vòng đời Windows & Kế hoạch Nghiệm thu Máy Sạch (G7)

- **Nhánh:** `feature/r05-r06-handover`
- **Nền R04 được kiểm chứng:** `d35c288e453fbdd98f874f2cc35c5e53dc650e3f` (`0.4.0-rc.1`, **giữ nguyên 100% artifact R04 đã xác minh, không build đè**)
- **Trạng thái G7 (Máy sạch độc lập):** **`NOT TESTED`** (chưa có môi trường Windows sạch độc lập được cấp quyền trên máy này)

---

## 1. Phân tích Khoảng trống Vòng đời (Lifecycle Gap Analysis) & Bằng chứng R05

Toàn bộ 12 hạng mục máy phát triển của R04 (`PASS 12/12` từ `d35c288`) được kế thừa không chạy lặp thừa. R05 kiểm tra bổ sung trực tiếp các khoảng trống rủi ro còn lại trên đúng bộ cài đóng băng `0.4.0-rc.1` (`verification/r05/verify_r05_lifecycle_gaps.py`) và kiểm thử đơn vị (`tests/ui/test_r05_lifecycle_qa.py`):

| # | Nhóm rủi ro vòng đời | Bằng chứng R04 đã có | Kiểm chứng bổ sung R05 (trên `0.4.0-rc.1` thật / unit) | Trạng thái (Máy phát triển) |
|---|---|---|---|---|
| 1 | Cài đặt/nâng cấp bị gián đoạn & phục hồi | Khôi phục `app-backup` khi mất `app/` (`Setup.exe /S` → `exit 0`). | Tạo thư mục `app-next` dở dang chứa tệp tạm trước khi chạy `Setup.exe /S` → dọn sạch `app-next`, cài mới hoàn chỉnh (`exit 0`). | **PASS** |
| 2 | Rollback về phiên bản hợp lệ trước đó | Nâng cấp tại chỗ `Setup.exe /S` bảo toàn `jobs/`. | Cài lại bộ cài đích trên thư mục hiện có + gỡ cài đặt → xác nhận `config/admin.json` và lịch sử được giữ nguyên, Registry cập nhật sạch. *(Rollback giữa hai số phiên bản khác nhau như `0.4.0-rc.2 → 0.4.0-rc.1` chờ diễn tập khi có phiên bản tiếp theo ở R05 máy sạch.)* | **PASS (Cơ chế) / NOT TESTED (Đa phiên bản trên máy sạch)** |
| 3 | Quyền sở hữu & an toàn thư mục cài đặt | `Setup.exe /S /D=<unowned>` từ chối (`exit 1`) và giữ nguyên tệp lạ. | Chạy `Uninstall.exe /S` trên thư mục không có tệp đánh dấu `.pcv2-install` → từ chối với mã lỗi khác `0` và giữ nguyên tệp `important.txt`. | **PASS** |
| 4 | Snapshot Demo hỏng hoặc bị sửa | Unit test JSON hỏng & nhãn sai (`test_r04_windows_packaging.py`). | Kiểm tra trực tiếp trên **`ProductClassifierV2.exe` đóng băng** + unit test `test_r05_lifecycle_qa.py`: JSON lỗi cú pháp, tệp export 0-byte, tên tệp `../escape.csv`, `elapsed_seconds=true` đều bị bỏ qua an toàn, ứng dụng vẫn khởi động sạch. | **PASS** |
| 5 | Bảo toàn lịch sử & cấu hình qua nâng cấp/gỡ cài | Bảo toàn `jobs/` và `desktop.log`. | Xác nhận `config/admin.json` và lịch sử Demo còn nguyên sau cả nâng cấp lại lẫn gỡ cài đặt `Uninstall.exe /S`. | **PASS** |
| 6 | Thiếu hoặc sai cấu hình nhà cung cấp (`admin.json`) | Thiếu `admin.json` mặc định chạy Demo. | Đặt `admin.json` hỏng cú pháp có chứa chuỗi bí mật giả `SECRET-DO-NOT-LOG` → **`ProductClassifierV2.exe` đóng băng** vẫn khởi động sạch về Demo (`engine_available=false`, `production_authorized=false`) và **không ghi chuỗi bí mật ra `desktop.log`**. | **PASS** |
| 7 | Bảo mật localhost & chống mở trùng | Mutex thoát mã `2`; chặn cài đè mã `2`; xung đột cổng `8595 → 8596`. | Kiểm tra trực tiếp HTTP trên **`ProductClassifierV2.exe` đóng băng**: Cross-Origin POST (`Origin: https://evil.example.invalid`) → `403`, `Host` lạ → `403`, path traversal `/api/c03-status` (`../outside`) → `403`. | **PASS** |
| 8 | Đóng ứng dụng khi đang xử lý | Đóng an toàn `WM_CLOSE` ở trạng thái rảnh (`exit 0`). | Unit test `test_r05_desktop_blocks_close_while_demo_running_and_falls_back_on_malformed_admin_json`: nhấn đóng khi Demo đang `RUNNING` bị chặn an toàn, hiển thị thông báo tiếng Việt *"Chờ phiên Demo hoàn tất rồi thoát ứng dụng."* | **PASS** |
| 9 | Phụ thuộc đóng băng & tài nguyên giao diện | `ProductClassifierV2.exe --self-check` (`exit 0`) kiểm tra `INDEX_HTML` 7 màn hình, `WORKER_MODULES`, `openpyxl`, `modal==1.6.4`, `certifi`, `app.ico`. | Kế thừa bằng chứng R04 (không build lại). | **PASS** |
| 10 | Đường dẫn Unicode & tài khoản thường (non-Admin) | Cài đặt `HKCU` không cần Admin vào `Cài Đặt Sản Phẩm\ProductClassifierV2` + `Dữ Liệu Người Dùng\ProductClassifierV2`. | Kế thừa bằng chứng R04 (không build lại). | **PASS** |
| 11 | Gỡ cài đặt an toàn & bảo toàn dữ liệu | Xóa `app/`, lối tắt Desktop/Start Menu, Registry `HKCU`; giữ 100% dữ liệu người dùng. | Kế thừa R04 + bổ sung kiểm tra từ chối gỡ thư mục không sở hữu ở mục 3. | **PASS** |

---

## 2. Trạng thái Môi trường Máy Sạch Độc lập (`G7: NOT TESTED`)

- **Kiểm tra thực tế trên máy phát triển hiện tại:** Không có Windows Sandbox (`WindowsSandbox`), không có dịch vụ Hyper-V (`vmms`) và không có máy ảo/máy vật lý Windows sạch độc lập nào được cấp quyền truy cập từ phiên này.
- **Tuyên bố trung thực:** Không cài hạ tầng ảo hóa ngoài thẩm quyền, và **không coi việc cài đặt lại hoặc dùng thư mục cô lập trên máy phát triển là nghiệm thu máy sạch**. Cổng **G7** giữ nguyên trạng thái **`NOT TESTED`** cho đến khi operator hoàn tất checklist mục 3 dưới đây trên một máy Windows sạch độc lập.

---

## 3. Checklist Nghiệm thu Máy Sạch Độc lập cho Operator (R05 → G7)

### 3.1. Điều kiện tiên quyết (Prerequisites)
1. Một máy **Windows 10/11 x64 sạch**: chưa cài Python, Git, VS Code, không có biến môi trường dev, đăng nhập bằng **tài khoản Windows chuẩn (không quyền Administrator)**.
2. Đã cài **Microsoft Excel native** để kiểm tra mở trực tiếp `Combined.xlsx`.
3. Chép nguyên vẹn thư mục phân phối (chỉ gồm 3 tệp sau, **không** mang theo `admin.json`, credential hay dữ liệu khách hàng):
   - `ProductClassifierV2-0.4.0-rc.1-x64-Setup.exe`
   - `ProductClassifierV2-0.4.0-rc.1-x64-Portable.zip`
   - `SHA256.json`
   - Kèm script không cần Python: `verification/r05/clean_machine_check.ps1` và 1 bộ tệp mẫu tổng hợp (CSV + XLSX đa sheet không có dữ liệu khách hàng thật).
4. **Không tắt Windows Defender / SmartScreen hay thay đổi chính sách bảo mật Windows.** Vì bộ cài là bản ứng viên nội bộ chưa ký số (`signed: false`), nếu SmartScreen hỏi xác nhận, ghi chụp màn hình cảnh báo và chọn *More info → Run anyway* theo quy trình nội bộ được PO duyệt.

### 3.2. Các bước thực thi & Bằng chứng bắt buộc

| Bước | Thao tác của Operator trên máy sạch | Lệnh / Cách kiểm tra | Bằng chứng cần lưu |
|---|---|---|---|
| **S1. Xác minh SHA-256** | Kiểm tra toàn vẹn gói trước khi cài | `powershell -ExecutionPolicy Bypass -File .\clean_machine_check.ps1 -DistDir . -Step VerifyHashes` | Ảnh/log `[PASS]` cho `Setup.exe` & `Portable.zip`, `source_dirty: False`, `source_commit: d35c288...`. |
| **S2. Cài đặt chuẩn (non-Admin)** | Nhấp đúp `Setup.exe`, hoàn tất wizard không nâng quyền UAC. Sau đó chạy script xác nhận. | `powershell -ExecutionPolicy Bypass -File .\clean_machine_check.ps1 -DistDir . -Step VerifyInstalled` | Xác nhận không có UAC prompt; log `[PASS]` Registry `HKCU`, Desktop/Start Menu shortcut, `--self-check` mã `0`. |
| **S3. Khởi chạy & Chống mở trùng** | Nhấp đúp lối tắt **Product Classifier V2** trên Desktop. Khi ứng dụng đã mở, nhấp đúp lối tắt lần 2. | Xác nhận trình duyệt mở `http://127.0.0.1:8595`, chế độ **Demo cục bộ**; lần 2 hiện hộp thoại *"Ứng dụng đang chạy..."* và không tạo server thứ 2. | Ảnh chụp cửa sổ Desktop Host, giao diện Dark/Light Mode, và hộp thoại chống mở trùng. |
| **S4. Luồng Demo CSV & XLSX đa sheet** | Nhập 1 CSV + 1 XLSX đa sheet; chọn sheet, ánh xạ cột, chọn khoảng dòng tùy chọn; chạy **Chạy thử nghiệm (Giả lập)**; tải đủ 5 tệp xuất. | Xác nhận 5 tệp (`Personalized.csv`, `Fixed.csv`, `Failed.csv`, `Combined.csv`, `Combined.xlsx`) tải được và đủ dòng. | Ảnh chụp màn hình Kết quả chi tiết, Trung tâm xuất tệp và thư mục tải về. |
| **S5. Kiểm tra Microsoft Excel native** | Mở trực tiếp `Combined.xlsx` bằng **Microsoft Excel** (không sửa, không lưu đè). | Xác nhận: (a) Không có hộp thoại cảnh báo hỏng/repair workbook; (b) Tiếng Việt có dấu đúng; (c) Hàng tiêu đề cố định (Freeze Panes) màu Teal `#0F766E` + AutoFilter; (d) Màu `PER` xanh lá, `FIX` xanh dương, `status=failed` đỏ nhạt và ô `classification` trống; (e) Cột `confidence` hiển thị dạng `%` (`0.0%`); (f) Chuỗi bắt đầu bằng `=`, `+`, `-`, `@` hiển thị như văn bản thường (không thực thi công thức). | Ảnh chụp màn hình Microsoft Excel mở `Combined.xlsx` + ghi chú đạt/không đạt. |
| **S6. Khởi động lại & Phục hồi lịch sử** | Nhấn **Thoát ứng dụng**, mở lại từ lối tắt Desktop, vào **Lịch sử phiên** và **Kết quả chi tiết**. | Xác nhận phiên Demo vừa chạy xuất hiện đầy đủ và tải lại được cả 5 tệp xuất. | Ảnh chụp màn hình Lịch sử phiên sau khởi động lại. |
| **S7. Nâng cấp & Rollback** | Đóng ứng dụng → chạy lại `Setup.exe` (hoặc bản cũ hơn khi diễn tập rollback) → mở lại ứng dụng. | Xác nhận cài đè thành công và toàn bộ lịch sử trong `%LOCALAPPDATA%\ProductClassifierV2` còn nguyên. | Ảnh chụp sau nâng cấp/rollback + xác nhận dữ liệu giữ nguyên. |
| **S8. Gỡ cài đặt & Bảo toàn dữ liệu** | Gỡ cài đặt từ *Windows Settings → Apps → Product Classifier V2 → Uninstall*. | `powershell -ExecutionPolicy Bypass -File .\clean_machine_check.ps1 -DistDir . -Step VerifyUninstalled` | Log `[PASS]` xóa binary/shortcut/Registry `HKCU`, giữ nguyên `%LOCALAPPDATA%\ProductClassifierV2`. |
| **S9. Kiểm tra Portable ZIP** | Giải nén `Portable.zip` vào một thư mục có dấu tiếng Việt, chạy `ProductClassifierV2.exe`. | Xác nhận chạy sạch không cần cài đặt hay Python hệ thống. | Ảnh chụp chạy từ thư mục Portable Unicode. |

### 3.3. Kịch bản tái lập đã đóng gói trong repo
- [verification/r05/verify_r04_installed.py](../../verification/r05/verify_r04_installed.py) — Tái chạy toàn bộ 12 điểm kiểm chứng cài đặt R04 (cần Python + `openpyxl` trên máy QA).
- [verification/r05/verify_r05_lifecycle_gaps.py](../../verification/r05/verify_r05_lifecycle_gaps.py) — Tái chạy 6 nhóm kiểm chứng khoảng trống vòng đời R05.
- [verification/r05/clean_machine_check.ps1](../../verification/r05/clean_machine_check.ps1) — Script PowerShell thuần (0 Python) cho operator chạy trực tiếp trên máy Windows sạch.
