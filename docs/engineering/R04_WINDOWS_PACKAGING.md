# R04 · Đóng gói Ứng dụng Windows (`0.4.0-rc.1` — Release Candidate nội bộ)

- **Nhánh:** `feature/r04-anti-takeover`
- **Commit WIP bàn giao từ Codex:** `807448574c76033a3a95fcf6da25c00d8b4bd05d`
- **Mốc R03 gốc đã xác minh:** `2c139bad55504e7add4f1d27a6e8b613a2a893ef`
- **Phiên bản phát hành ứng viên:** `0.4.0-rc.1` (Windows `FileVersion` / `ProductVersion`: `0.4.0.1`, kiến trúc `x64`, **chưa ký số / `signed: false`**)
- **Phạm vi:** Ứng viên phát hành nội bộ (Internal Release Candidate), **chưa phải bản phát hành production**. Cổng **G5-B**, **G6** và kiểm thử máy sạch độc lập **R05 (G7)** vẫn đang mở.

---

## 1. Kiến trúc Đóng gói Windows

Kiến trúc kế thừa trực tiếp thiết kế từ bản WIP của Codex và hoàn thiện các khiếm khuyết vận hành:

1. **Đóng gói thực thi (`PyInstaller 6.16.0` — chế độ `--onedir --windowed --noupx`):**
   - Tệp khởi chạy chính: `ProductClassifierV2.exe` (biểu tượng gốc sinh tại thời điểm build bởi `packaging/windows/icon.py`, không phụ thuộc Python/Git/VS Code trên máy người dùng).
   - Đóng gói đầy đủ: tài nguyên giao diện Dark/Light cục bộ (`product_classifier/ui_assets/{index.html,styles.css,app.js}`), toàn bộ mã nguồn worker C05 (`WORKER_MODULES` + `production_worker.py`), `openpyxl 3.1.5`, `pillow 12.0.0`, `modal 1.6.4` (kèm metadata & `modal_proto`), và chứng chỉ CA công khai `certifi`.
   - Không đóng gói bất kỳ tệp phê duyệt, credential, dữ liệu khách hàng, cache model hay bằng chứng nghiệm thu nào (được kiểm soát tự động trong `build.ps1`).
2. **Máy chủ Desktop Host (`packaging/windows/desktop.py`):**
   - Giao diện cửa sổ nhỏ gọn bằng `tkinter` (tiếng Việt) quản lý vòng đời máy chủ localhost `127.0.0.1` (cổng ưu tiên `8595`, tự động dịch chuyển trong dải `8595–8615` nếu xung đột cổng, dùng `SO_EXCLUSIVEADDRUSE`).
   - Bảo vệ chống mở trùng phiên bản bằng Windows Named Mutex (`Local\ProductClassifierV2-Desktop-cfa521`, mã thoát `2` khi đã có phiên đang chạy).
   - Tách biệt hoàn toàn thư mục nhị phân cài đặt (`%LOCALAPPDATA%\Programs\ProductClassifierV2`) và thư mục dữ liệu ghi được của người dùng (`%LOCALAPPDATA%\ProductClassifierV2\{jobs,config,desktop.log,port.txt}` — có hỗ trợ đường dẫn Unicode).
   - Mặc định chạy **Chế độ thử nghiệm (Demo cục bộ)**; chỉ bật backend thật khi có tệp cấu hình quản trị hợp lệ tách riêng tại `%LOCALAPPDATA%\ProductClassifierV2\config\admin.json`. Nếu `admin.json` lỗi định dạng, ứng dụng ghi log đã ẩn thông tin nhạy cảm và tự lùi an toàn về chế độ Demo.
   - Đóng ứng dụng an toàn: chặn thoát khi phiên Demo cục bộ đang ghi kết quả, dừng máy chủ HTTP có giới hạn thời gian (`worker.join(timeout=5)`), và không hủy các lượt chạy từ xa (nếu có).
   - Hỗ trợ chế độ `--self-check` offline để kiểm tra toàn vẹn gói đóng băng ngay trong quá trình build và nghiệm thu.
3. **Bộ cài đặt Windows (`packaging/windows/setup.nsi` — NSIS `v3.12`, Unicode, không cần quyền Admin):**
   - `RequestExecutionLevel user` (cài cho tài khoản hiện tại dưới `HKCU`, không đòi UAC Admin).
   - Kiểm tra Windows x64 và kiểm tra ứng dụng đã dừng qua cùng Windows Mutex (`CheckAppStopped`, trả mã `2` nếu ứng dụng đang mở).
   - Kiểm tra quyền sở hữu thư mục cài đặt qua tệp đánh dấu `.pcv2-install`: từ chối ghi đè thư mục đã tồn tại không thuộc Product Classifier V2 và từ chối gỡ cài đặt nếu không có `.pcv2-install`.
   - Nâng cấp nguyên tử hai pha (`app-next` → đổi tên `app` sang `app-backup` → đổi tên `app-next` sang `app` → xóa `app-backup`). Nếu lỗi giữa chừng, tự khôi phục `app-backup` và dọn `app-next`.
   - Tạo lối tắt Desktop & Start Menu với thư mục làm việc `$INSTDIR\app`, ghi khóa `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\ProductClassifierV2` (gồm `QuietUninstallString`), và **tuyệt đối không xóa `%LOCALAPPDATA%\ProductClassifierV2`** khi nâng cấp hoặc gỡ cài đặt.
4. **Lưu bền vững Demo & Định dạng Excel chuyên nghiệp:**
   - `src/product_classifier/local_ui.py`: lưu `demo-result.json` nguyên tử sau khi hoàn tất; khi khởi động lại, xác thực chặt schema, `input_sha256`, `selection`, toàn vẹn từng dòng qua `prepare_export_rows()`, và kiểm tra 5 tệp xuất tồn tại khác rỗng (tự bỏ qua an toàn mọi bản ghi lỗi/bị sửa mà không làm sập ứng dụng).
   - `src/product_classifier/io.py`: định dạng `Combined.xlsx` (`freeze_panes=A2`, `auto_filter`, tiêu đề nền Teal `#0F766E` chữ trắng đậm, độ rộng cột, `wrap_text` cho `reason`/`errors`, nền xanh lá `#DCFCE7` cho `PER`, xanh dương `#DBEAFE` cho `FIX`, đỏ nhạt `#FEE2E2` cho trạng thái `failed`, định dạng `0.0%` cho `confidence`) mà **không thay đổi bất kỳ giá trị gốc hay quy tắc chống formula injection nào**.

---

## 2. Các Khiếm khuyết Đã Phát hiện và Khắc phục từ Bản WIP `80744857`

| Tệp | Khiếm khuyết phát hiện | Khắc phục đã áp dụng |
|---|---|---|
| `packaging/windows/build.ps1` | (1) Lệnh `python -c '... == "AMD64"'` bị PowerShell 5.1 bỏ dấu ngoặc kép gây `SyntaxError`. (2) Thiếu `PYTHONPATH=src`, `--add-data ui_assets`, `--collect-data certifi`, `--collect-submodules modal`. (3) `Set-Content -Encoding utf8` ghi UTF-8 BOM vào `version.txt` và `SHA256.json`. (4) Chưa có kiểm tra chống rò rỉ tệp riêng và `--self-check` sau build. | Sửa trích dẫn tương thích PS 5.1/7; đóng gói tường minh `ui_assets`, `certifi`, `modal`; ghi UTF-8 không BOM; thêm kiểm tra tệp cấm (trừ CA công khai `certifi\cacert.pem`) và chạy `ProductClassifierV2.exe --self-check`. |
| `packaging/windows/setup.nsi` | (1) Ghi đè `$INSTDIR` từ Registry ngay trong `.onInit` làm vô hiệu tham số `/D=`. (2) Chưa dọn `app-next` khi cài đặt thất bại. (3) Gỡ cài đặt trên thư mục không có `.pcv2-install` thoát êm với mã 0. (4) Chưa đặt thư mục làm việc cho shortcut và thiếu `QuietUninstallString`. | Thay bằng `InstallDirRegKey` chuẩn NSIS; dọn `app-next` ở nhánh `install_failed`; từ chối gỡ cài đặt kèm `SetErrorLevel 1` + `Abort` nếu thiếu `.pcv2-install`; đặt `SetOutPath "$INSTDIR\app"` trước `CreateShortcut` và bổ sung `Publisher`/`QuietUninstallString`. |
| `packaging/windows/desktop.py` | (1) Tệp `admin.json` sai cú pháp JSON làm sập hẳn quá trình khởi động thay vì lùi về Demo. (2) Chưa có `--data-dir` (khó kiểm thử cô lập/Unicode) và `--self-check`. (3) `worker.join()` không có timeout. | Bắt `(OSError, ValueError)` khi nạp `admin.json` và lùi an toàn về Demo; thêm `--data-dir`, `--self-check`, kiểm tra `ico.is_file()`, nút `Thư mục dữ liệu`, và `worker.join(timeout=5)`. |
| `src/product_classifier/local_ui.py` | `_recover_demo_jobs()` chưa xác thực cấu trúc từng bản ghi `results`, kiểu dữ liệu `elapsed_seconds`/`filename`, hay tệp export rỗng trong `demo-result.json`. | Xác thực chặt kiểu trường, tên tệp an toàn, `prepare_export_rows()`, và `export.stat().st_size > 0`. |
| `src/product_classifier/io.py` | Chưa làm nổi bật trực quan dòng `failed` trong Excel; màu `PER` là teal nhạt thay vì xanh lá. | Chuẩn hóa nền `PER` sang xanh lá `#DCFCE7` và thêm nền đỏ nhạt `#FEE2E2` trên ô `status=failed` (giữ `classification` trống hoàn toàn). |

---

## 3. Hướng dẫn Build Tái lập (Reproducible Build)

### Yêu cầu môi trường build (Windows x64)
- **CPython `3.12.6` (Windows AMD64)** trong môi trường ảo cài đúng các phiên bản ghim trong `packaging/windows/requirements-build.txt` (`pyinstaller==6.16.0`, `modal==1.6.4`, `openpyxl==3.1.5`, `pillow==12.0.0`, `certifi==2026.11.20`, ...).
- **NSIS `v3.12`** (`makensis.exe`, Unicode x64).
- Working tree sạch (`git status --porcelain` rỗng) để `SHA256.json` ghi nhận `"source_dirty": false` và đúng `source_commit`.

### Lệnh build chuẩn
```powershell
# 1. Tạo môi trường build sạch (nếu chưa có)
python -m venv runtime/r04-build-env
runtime\r04-build-env\Scripts\python.exe -m pip install -r packaging/windows/requirements-build.txt

# 2. Chạy kịch bản đóng gói
powershell -ExecutionPolicy Bypass -File packaging/windows/build.ps1 `
    -Python "runtime/r04-build-env/Scripts/python.exe" `
    -MakeNsis "<ĐƯỜNG_DẪN_TỚI>\makensis.exe" `
    -Version "0.4.0-rc.1"
```

### Đầu ra sinh ra (bên ngoài Git, trong `runtime/r04-dist/0.4.0-rc.1/` và `runtime/r04-build/0.4.0-rc.1/dist/ProductClassifierV2/`)
- `ProductClassifierV2-0.4.0-rc.1-x64-Setup.exe` — Bộ cài đặt NSIS không cần quyền Admin.
- `ProductClassifierV2-0.4.0-rc.1-x64-Portable.zip` — Gói chạy di động giải nén là chạy.
- `ProductClassifierV2.exe` — Tệp thực thi chính bên trong gói onedir.
- `SHA256.json` — Bảng kê đối chiếu `version`, `windows_version`, `architecture`, `source_commit`, `source_dirty`, `signed` và dung lượng/SHA-256 của cả 3 artifact.

---

## 4. Báo cáo Nghiệm thu trên Máy Phát triển (Development-Machine Acceptance)

> **Lưu ý trung thực:** Các kết quả dưới đây được thực thi trên **máy Windows phát triển** (`Windows 11 x64`, chỉ dùng dữ liệu tổng hợp Demo, không gọi GPU/Modal). **Không thay thế kiểm thử máy sạch độc lập R05 (G7).**

| # | Hạng mục kiểm chứng trên bản cài đặt thực tế | Kết quả | Bằng chứng chính |
|---|---|---|---|
| 1 | Từ chối ghi đè thư mục không thuộc sở hữu | **PASS** | `Setup.exe /S /D=<unowned>` trả mã `1`, giữ nguyên tệp gốc trong thư mục đó. |
| 2 | Cài đặt không quyền Admin vào đường dẫn Unicode có khoảng trắng | **PASS** | `Setup.exe /S /D=...\Cài Đặt Sản Phẩm\ProductClassifierV2` trả mã `0`; tạo `.pcv2-install`, `app\ProductClassifierV2.exe`, `Uninstall.exe`, lối tắt Desktop & Start Menu, và khóa Registry `HKCU` (`0.4.0-rc.1`). |
| 3 | Tự kiểm tra toàn vẹn gói đóng băng (`--self-check`) | **PASS** | Mã `0`: xác nhận `INDEX_HTML` 7 màn hình, toàn bộ `WORKER_MODULES` + `production_worker.py`, `openpyxl`, `modal==1.6.4`, `certifi`, `app.ico`. |
| 4 | Khởi chạy `.exe` đã cài & chế độ Demo mặc định | **PASS** | Bind duy nhất `127.0.0.1:8595`, `engine_available=false`, `production_authorized=false`, giao diện đủ 7 màn hình. |
| 5 | Chống mở trùng phiên bản (Windows Mutex) | **PASS** | Phiên thứ 2 thoát ngay với mã `2`, không bind cổng thứ 2. |
| 6 | Chặn cài đè/nâng cấp khi ứng dụng đang mở | **PASS** | `Setup.exe /S` khi app đang chạy thoát với mã `2`. |
| 7 | Luồng Demo đầy đủ (CSV + XLSX đa sheet, ánh xạ cột, khoảng dòng `2..5`, 5 tệp xuất, định dạng Excel & chống formula injection) | **PASS** | Hoàn tất `3/3` dòng (`#2, #4, #5`, bỏ dòng trống `#3`), `1 PER / 1 FIX / 1 failed`, tải đủ 5 tệp (`Personalized.csv`, `Fixed.csv`, `Failed.csv` có `classification` rỗng, `Combined.csv`, `Combined.xlsx` có tiêu đề `#0F766E`, `freeze_panes=A2`, `auto_filter`, màu `PER`/`FIX`/`failed`, `0.0%`, thoát ký tự `'@SUM`/`'+SUM`). |
| 8 | Tắt ứng dụng an toàn (`WM_CLOSE`) | **PASS** | Thoát sạch với mã `0`, ghi nhật ký `desktop.log`. |
| 9 | Xử lý xung đột cổng & phục hồi lịch sử sau khởi động lại | **PASS** | Giữ cổng `8595` → tự chuyển sang `8596`; `/api/demo/jobs` và `/api/demo/results/{job_id}` khôi phục đủ `1` phiên / `3` dòng. |
| 10 | Nâng cấp tại chỗ & phục hồi `app-backup` khi nâng cấp gián đoạn | **PASS** | Nâng cấp tại chỗ trả mã `0`; mô phỏng mất `app/` chỉ còn `app-backup/` → chạy lại `Setup.exe /S` tự khôi phục sạch và trả mã `0`, giữ nguyên dữ liệu Demo. |
| 11 | Gỡ cài đặt & bảo toàn dữ liệu người dùng | **PASS** | `Uninstall.exe /S` xóa sạch `app/`, lối tắt Desktop/Start Menu và khóa Registry `HKCU`, đồng thời bảo toàn 100% thư mục dữ liệu người dùng (`jobs/`, `demo-result.json`, `desktop.log`). |
| 12 | Gói di động Portable ZIP | **PASS** | Giải nén `ProductClassifierV2-0.4.0-rc.1-x64-Portable.zip` và chạy `ProductClassifierV2.exe --self-check` trả mã `0`. |

---

## 5. Hướng dẫn Kiểm thử Máy Sạch Độc lập & Rollback cho R05

Thực hiện trên **một máy Windows 10/11 x64 sạch** (chưa cài Python, Git, VS Code hay PowerShell script thủ công, chạy dưới tài khoản Windows thường không có quyền Admin):

1. **Đối chiếu tính toàn vẹn trước khi cài:**
   ```powershell
   Get-FileHash .\ProductClassifierV2-0.4.0-rc.1-x64-Setup.exe -Algorithm SHA256
   Get-Content .\SHA256.json
   ```
   Xác nhận `source_dirty` là `false`, `source_commit` khớp commit bàn giao, và SHA-256 khớp tuyệt đối.
2. **Cài đặt lần đầu:**
   - Nhấp đúp `ProductClassifierV2-0.4.0-rc.1-x64-Setup.exe` (nếu Windows SmartScreen cảnh báo do bản nội bộ chưa ký số `signed: false`, chọn *More info → Run anyway* theo quy trình nội bộ).
   - Xác nhận không xuất hiện hộp thoại UAC yêu cầu quyền Admin.
   - Xác nhận xuất hiện lối tắt **Product Classifier V2** kèm biểu tượng màu xanh ngọc (Teal) trên Desktop và Start Menu.
3. **Kiểm tra khởi chạy & bảo mật cơ bản:**
   - Mở từ lối tắt Desktop: cửa sổ desktop host hiện trạng thái **Demo cục bộ** và tự mở trình duyệt tại `http://127.0.0.1:8595`.
   - Nhấp đúp lối tắt lần 2 khi ứng dụng đang mở: xác nhận thông báo *"Ứng dụng đang chạy..."* và không mở tiến trình máy chủ thứ 2.
4. **Kiểm tra luồng nhân viên (dữ liệu mẫu Demo):**
   - Chuyển đổi Dark Mode ↔ Light Mode và tải lại trang để xác nhận lưu lựa chọn.
   - Nhập 1 tệp `.csv` và 1 tệp `.xlsx` đa sheet, chọn sheet, ánh xạ cột, chọn khoảng dòng tùy chọn → chạy **Chạy thử nghiệm (Giả lập)** → tải cả 5 tệp xuất → mở `Combined.xlsx` trực tiếp trong Microsoft Excel native để kiểm tra tiếng Việt, tiêu đề cố định, màu `PER`/`FIX`/`failed` và giá trị ô.
   - Bấm **Thoát ứng dụng**, mở lại từ lối tắt Desktop, vào **Lịch sử phiên** và **Kết quả chi tiết** xác nhận phiên vừa chạy vẫn được khôi phục nguyên vẹn.
5. **Diễn tập Nâng cấp & Rollback:**
   - **Nâng cấp:** Đóng ứng dụng → chạy bộ cài phiên bản mới hơn (hoặc chạy lại `Setup.exe`) → mở lại ứng dụng xác nhận toàn bộ phiên cũ và `config\admin.json` (nếu có) trong `%LOCALAPPDATA%\ProductClassifierV2` còn nguyên.
   - **Rollback về phiên bản trước:** Đóng ứng dụng → chạy trực tiếp tệp `ProductClassifierV2-<phiên_bản_trước>-x64-Setup.exe` (giữ nguyên thư mục cài đặt và `%LOCALAPPDATA%\ProductClassifierV2`) hoặc giải nén `Portable.zip` của phiên bản trước. Kiểm tra ứng dụng khởi động và đọc lại được dữ liệu cũ.
   - **Gỡ cài đặt:** Gỡ qua *Settings → Apps → Product Classifier V2 → Uninstall* → xác nhận lối tắt và `%LOCALAPPDATA%\Programs\ProductClassifierV2` đã bị xóa, còn `%LOCALAPPDATA%\ProductClassifierV2` vẫn được giữ lại.

---

## 6. Giới hạn Đã biết & Điểm Chặn Phát hành Còn lại

- **Chưa ký số Authenticode (`signed: false`):** Windows SmartScreen có thể hiển thị cảnh báo *Unknown publisher* trên máy nhân viên mới cho đến khi công ty cấp chứng chỉ ký số.
- **Chưa có bằng chứng máy sạch R05:** Nghiệm thu hiện tại thực hiện trên máy Windows phát triển; cổng **G7** chỉ đóng sau khi hoàn tất kiểm thử R05 trên máy Windows sạch độc lập.
- **Cổng G5-B & G6 vẫn mở:** R04 không thay đổi model/policy AI, không chạy GPU/Modal thật và không thay thế nghiệm thu vận hành G5-B hay chấp nhận ngoại lệ G6 của PO.
- **Giới hạn kiểm thử trên worktree sạch:** 103 ca kiểm thử trong `tests/audit/test_c01.py` và các ca đối chiếu notebook gốc trong `tests/parity/` phụ thuộc thư mục `legacy/private/` (không được phép đưa vào worktree sạch) nên không thể chạy tại đây và không được tính là đạt. Ca `tests/parity/test_performance_qa.py::test_notebook_is_reproducible_and_standalone` thất bại có sẵn từ trước trên Windows checkout do lệch ký tự xuống dòng CRLF/LF của `verification/c04/notebook.ipynb`.
