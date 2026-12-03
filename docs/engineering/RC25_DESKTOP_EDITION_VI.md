# RC.25 · Desktop Edition (cửa sổ Windows WebView2) · báo cáo kỹ thuật và handoff

Ngày 04/12/2026. Nhánh `claude/rc25-desktop-edition`, tách từ `claude/rc23-handoff` tại `16d052e`. Commit mã đã build: `236f2596a6673a33953da2283249618754efd110`. **Chưa merge, chưa phát hành.** RC.23 giữ nguyên làm bản dự phòng.

## 1. Phạm vi
Mở `ProductClassifierV2.exe` là hiện ngay giao diện chính trong **một cửa sổ desktop Windows** (pywebview 6.2.1 + Microsoft Edge WebView2), thay cho launcher Tk nhỏ + trình duyệt ngoài. Giao diện HTML/CSS/JS và backend loopback hiện tại được dùng lại nguyên vẹn.

Chỉ thay đổi lớp đóng gói (`packaging/windows/`) và test. **Không đổi gì trong `src/`**: model, prompt, policy, Recovery, checkpoint, định dạng dữ liệu, T4, worker và UI assets giữ nguyên. Không deploy Modal, không chạy GPU, không tải model.

| Bất biến | Giá trị | Kiểm chứng |
|---|---|---|
| Fingerprint worker (compatibility) | `39f90a4ee65a732ce7bb487b6d9b3f47b0013f30a2fb6157d691533f3c73f4bd` (= RC.23) | `test_desktop_edition_does_not_touch_worker_or_ui_sources` |
| Fingerprint bundle job | `f0393884a4070175c335d97229ef5748865faefd6a507f75529db4bcebaf32d8` (= RC.23) | như trên |
| `git diff 16d052e -- src` | rỗng | như trên |
| 36 tệp nguồn `.py/.js/.html/.css` trong gói | giống từng byte với `16d052e` (bỏ qua CRLF) | so sánh gói Portable đã giải nén |

Vì worker không đổi, chuyển qua lại RC.23 ↔ RC.25 **không cần Cập nhật AI**.

## 2. Thiết kế
| Hạng mục | Cách làm |
|---|---|
| Cửa sổ | `webview.create_window` trỏ vào `http://127.0.0.1:<port>` (cùng backend cũ). Kích thước mặc định 1366×860, tối thiểu 1024×640; resize, maximize, minimize; icon lấy từ exe (title bar và taskbar). Cho phép chọn/copy chữ và zoom. Nền khởi tạo `#0B1117` (màu canvas của theme tối) để không nháy trắng. |
| Menu cửa sổ "Ứng dụng" | Chứng thực Modal (cục bộ)…, Mở thư mục dữ liệu, Tải lại giao diện, Mở giao diện trong trình duyệt, Thoát ứng dụng. Thay 4 nút của launcher cũ; không sửa HTML. |
| Chứng thực Modal cục bộ | Dùng lại nguyên hộp thoại Tk của RC.23. Tk chạy trên một luồng ẩn riêng (`DialogHost`); hộp thoại topmost, căn giữa màn hình. Mở được từ menu và từ nút trong giao diện (API `native-credential` cũ). Token vẫn không đi qua HTTP/DOM/log. |
| Đăng nhập Modal qua trình duyệt | `window.open`/`target=_blank` (trang Modal) mở bằng trình duyệt mặc định; cửa sổ ứng dụng ở lại giao diện. |
| Nhập CSV/XLSX | `<input type=file>` mở hộp thoại Open gốc của Windows (lọc `*.csv;*.xlsx`). Kéo thả tệp từ Explorer: mã UI không đổi, chưa kiểm thử trong cửa sổ (mục 6). |
| Tải xuống kết quả | Mọi liên kết "Tải xuống" mở hộp thoại **Save as** gốc (mặc định thư mục Downloads, tên tệp gợi ý giữ nguyên). |
| Vòng đời backend | Một backend dùng chung cho cả cửa sổ và fallback: khởi động trước cửa sổ, giữ cổng cũ (`port.txt`, dải 8595–8615), tự kết nối lại hồ sơ Modal đã lưu như trước; đóng cửa sổ thì dừng HTTP server sạch, **không hủy phiên trên Modal**. |
| Đóng cửa sổ | Demo đang chạy: chặn thoát (như RC.23). Có phiên Cloud `STARTING/RUNNING/UNKNOWN`: hỏi xác nhận (mặc định **Không**), nói rõ Modal vẫn chạy và tính phí, mở lại để theo dõi/tải kết quả. Menu "Thoát" đi qua cùng cơ chế. |
| Một phiên bản (single instance) | Giữ Mutex `Local\ProductClassifierV2-Desktop-cfa521` (Setup dùng cùng Mutex để chặn cài khi app mở). Mở lần hai: khôi phục và đưa cửa sổ đang chạy lên trước, tiến trình mới thoát mã 2. |
| Mở lại ngay sau khi đóng | Chờ tối đa 15 s cho tiến trình WebView2 cũ nhả khóa hồ sơ (`EBWebView/lockfile`), tránh lỗi `0x800700AA`. |
| Hồ sơ WebView2 | `%LOCALAPPDATA%\ProductClassifierV2\webview2` (không private mode): giữ lựa chọn giao diện Sáng/Tối; không ghi vào thư mục cài. |
| Fallback | Không có WebView2 Runtime, không nạp được .NET/pythonnet, WebView2 khởi tạo lỗi (phát hiện ngay qua log pywebview) hoặc không tải được giao diện trong 45 s → báo người dùng và chạy **launcher RC.23 + trình duyệt mặc định** trên cùng backend. Không bao giờ dùng engine MSHTML/IE. `--browser` ép dùng fallback. |
| QA | `--smoke-test <report.json>` (bắt buộc `--data-dir` riêng, Mutex riêng): mở cửa sổ thật, kiểm tra giao diện/CSS/localStorage, nạp CSV tổng hợp, chạy Demo, tải export, ghi báo cáo, tự đóng. |

## 3. Tệp thay đổi (commit `236f259`)
| Tệp | Thay đổi |
|---|---|
| `packaging/windows/desktop.py` | Host WebView2, menu, close guard, single-instance focus, fallback, `DialogHost`, smoke test; launcher cũ giữ làm fallback. |
| `packaging/windows/build.ps1` | Đóng gói pywebview/pythonnet/WebView2 SDK; kiểm tra DLL WebView2 trong payload; **chờ đúng mã thoát** của exe GUI khi `--self-check` (trước đây `&` không chờ exe GUI nên self-check có thể không được kiểm); tùy chọn `-DesktopSmoke`. |
| `packaging/windows/requirements-build.txt` | Thêm pin: `pywebview==6.2.1`, `pythonnet==3.2.1`, `clr_loader==0.3.1`, `cffi==2.1.1`, `pycparser==3.12`, `bottle==0.13.5`, `proxy_tools==0.1.0`. Các pin cũ giữ nguyên. |
| `tests/ui/test_rc25_desktop_edition.py` | 14 test offline (không mở cửa sổ). |
| `tests/ui/desktop_e2e_harness.py` | Công cụ QA thủ công điều khiển cửa sổ thật (không thuộc pytest, không vào gói). |
| `evidence/RC25_DESKTOP_EDITION_QA.json` | Bằng chứng QA tóm tắt (commit tài liệu), dữ liệu tổng hợp, không đường dẫn máy. |
| `setup.nsi`, `icon.py`, `src/**` | Không đổi. |

## 4. Kiểm thử đã chạy (04/12/2026, Windows 11, WebView2 Runtime 158.0.4370.45)
| Lệnh | Kết quả |
|---|---|
| `runtime/r25-test-env/Scripts/python.exe -m pytest -q tests` (venv `--system-site-packages` + pywebview 6.2.1), 4 lần trên `236f259` | Lần 3 và 4: **397 passed** (383 của RC.23 + 14 mới), 0 skip. Lần 1: 395 passed, 2 failed (không ghi lại tên). Lần 2: 396 passed, 1 failed `test_local_ui_demo_mode_and_server_protections` (`WinError 10053` ở bước tải lên quá cỡ: server trả 413 và đóng kết nối khi client còn gửi; test có từ trước, server cổng ngẫu nhiên, không dùng mã Desktop). Chạy riêng `tests/ui/test_local_ui.py` 3 lần: 11/11 passed. Đánh giá: test chập chờn có sẵn, cần theo dõi. |
| `$env:PYTHONPATH="src"; runtime/r25-build-env/Scripts/python.exe tests/ui/desktop_e2e_harness.py <thư mục trống>` (từ mã nguồn, cửa sổ thật) | **passed**: nhập CSV và XLSX qua nút "Chọn tệp" + hộp thoại Open thật; tải `Combined.xlsx` qua hộp thoại Save as thật, tệp lưu **giống từng byte** export của backend; `window.open` trang Modal chuyển sang trình duyệt mặc định (ghi nhận, không mở thật), cửa sổ ở lại giao diện; nút chứng thực trong UI mở hộp thoại Tk hiển thị + topmost; đóng cửa sổ khi có phiên Cloud (giả lập) → hỏi xác nhận, chọn Không → cửa sổ vẫn mở |
| `packaging/windows/build.ps1 … -Version 0.4.0-rc.25 -DesktopSmoke` (một lần, 114 s) | **pass**: PyInstaller, kiểm tra asset/DLL/tệp cấm, `--self-check` của exe đóng gói, smoke cửa sổ Desktop đóng gói, NSIS, Portable, manifest |
| Smoke exe đóng gói (trong build) và exe giải nén từ Portable | `renderer=edgechromium`, dashboard + CSS + localStorage OK, nạp 2 dòng, Demo `COMPLETED`, tải export HTTP 200 |
| Vòng đời exe đóng gói (dữ liệu tạm) | maximize ✓, minimize ✓, resize 1100×700 ✓; mở lần hai khi đang thu nhỏ → thoát mã 2 sau 1,7 s, cửa sổ cũ được khôi phục và lên trước ✓; đóng → thoát mã 0 sau 1,5 s ✓; mở lại ngay trên cùng hồ sơ → tải giao diện bình thường ✓; WebView2 lỗi khởi tạo (giả lập bằng `WEBVIEW2_BROWSER_EXECUTABLE_FOLDER` sai) → fallback launcher cũ trong <1 s ✓; `--browser` → launcher cũ ✓; icon ứng dụng trên title bar ✓ |
| Kiểm tra gói | 3 artifact khớp kích thước + sha256 trong `SHA256.json`; Portable 1.178 mục, `testzip` sạch, không có `admin.json/kaggle.json/.env/.sqlite/.csv/.xlsx/.key/.pem` (trừ CA công khai certifi); exe trong zip khớp manifest; có `Python.Runtime.dll` và WebView2 SDK |

Lỗi phát hiện và đã sửa trong quá trình test: (1) đối tượng Tk bị hủy trên sai luồng làm tiến trình abort khi thoát (`Tcl_AsyncDelete`); (2) WebView2 khởi tạo lỗi chỉ được phát hiện sau 45 s; (3) mở lại quá nhanh có thể gặp `0x800700AA` do hồ sơ còn bị khóa; (4) hộp thoại chứng thực hiện ở góc màn hình, bị cắt.

## 5. Gói đã build (không nằm trong Git)
Thư mục `runtime/r04-dist/0.4.0-rc.25/`. Manifest `SHA256.json`: `source_commit=236f2596a6673a33953da2283249618754efd110`, `source_dirty=false`, `signed=false`.

| Tệp | Byte | SHA-256 |
|---|---|---|
| `ProductClassifierV2-0.4.0-rc.25-x64-Setup.exe` | 25.705.255 | `7c6d2d77c14ef08a46c21828d62e646a888cd382bd1909d7b16f7e09a2231a22` |
| `ProductClassifierV2-0.4.0-rc.25-x64-Portable.zip` | 32.874.250 | `e99667a4ee312b43224a13c2d3cd795e1e6f21d788afb6d5b95b0e8915426b75` |
| `ProductClassifierV2.exe` (trong gói) | 12.575.999 | `302caced2c3db146c080817e6cc39990af1f69af750f901c8f003b7590278db9` |

Build lại: tạo venv `runtime/r25-build-env` từ CPython 3.12.6 x64, `pip install -r packaging/windows/requirements-build.txt`, rồi chạy trong một tiến trình PowerShell riêng (PowerShell 5.1 biến stderr của PyInstaller thành lỗi nếu chuyển hướng `*>`):
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File packaging/windows/build.ps1 `
  -Python runtime/r25-build-env/Scripts/python.exe `
  -MakeNsis runtime/r04-tools/mingw64/bin/makensis.exe -Version 0.4.0-rc.25 -DesktopSmoke
```
`-DesktopSmoke` cần phiên Windows có màn hình. Venv `runtime/r04-build-env` của RC.23 không bị sửa.

## 6. Chưa kiểm thử (NOT TESTED)
- **Chạy Setup RC.25**: không chạy trên máy phát triển vì Setup ghi đè khóa gỡ cài đặt HKCU và lối tắt của bản RC.23 đang cài. NSIS biên dịch thành công từ cùng payload đã qua smoke; cài/gỡ/nâng cấp/quay lui phải nghiệm thu trên máy sạch theo [hướng dẫn nghiệm thu](../HUONG_DAN_NGHIEM_THU_RC25_DESKTOP_VI.md).
- Đăng nhập Modal thật, kết nối workspace, Thiết lập/Cập nhật AI, phiên Cloud thật trong cửa sổ Desktop (ngoài phạm vi: không deploy, không GPU). Phần chuyển link sang trình duyệt và mở hộp thoại token đã kiểm, nhưng chưa xác thực token thật.
- Máy không có WebView2 Runtime thật (Windows 10 cũ/LTSC). Fallback đã kiểm bằng giả lập lỗi khởi tạo; nhánh "không có Runtime" kiểm bằng unit test.
- Kéo thả tệp từ Explorer vào cửa sổ Desktop.
- Màn hình DPI cao/nhiều màn hình, trình đọc màn hình, mở `Combined.xlsx` bằng Excel gốc, ký số Authenticode.

## 7. Hạn chế và rủi ro đã biết
- Cần **Microsoft Edge WebView2 Runtime** (có sẵn trên Windows 11; Windows 10 thường có qua Edge). Không có → tự dùng chế độ trình duyệt như RC.23. Gói không kèm bộ cài WebView2 (cần mạng và chính sách IT).
- Phím tắt riêng của trình duyệt (F5, Ctrl+R, Ctrl+F, Ctrl+P) và menu chuột phải tắt trong cửa sổ (mặc định của pywebview khi không debug). Thay thế: menu **Ứng dụng → Tải lại giao diện** hoặc **Mở giao diện trong trình duyệt**. Ctrl+C/Ctrl+V, Ctrl+cuộn chuột để zoom vẫn dùng được.
- pywebview tự chèn đối tượng `window.pywebview` vào trang; ứng dụng **không** đăng ký hàm Python nào cho JS (không `js_api`), và trang ngoài không được mở trong cửa sổ (chỉ có giao diện loopback). Nếu sau này UI thêm liên kết ngoài **cùng tab** (không `target=_blank`), liên kết đó sẽ mở trong cửa sổ: cần giữ quy ước `target=_blank`.
- Thêm thư mục hồ sơ `webview2` (vài chục MB) trong thư mục dữ liệu; trình gỡ cài không xóa (như `jobs`/`config`).
- Lựa chọn Sáng/Tối lưu theo cổng; nếu cổng 8595 bận và app dùng cổng khác, theme quay về mặc định.
- Gói lớn hơn RC.23 khoảng 2,3 MB (Setup) do .NET interop và WebView2 SDK. Chưa ký số.

## 8. Quay lui
RC.23 giữ nguyên (`runtime/r04-dist/0.4.0-rc.23/`, nhánh `claude/rc23-handoff`). Chạy Setup RC.23 đè lên RC.25 (cùng thư mục cài, cùng Mutex). Dữ liệu `jobs`/`config` không đổi định dạng; RC.23 bỏ qua thư mục `webview2`. Worker giống nhau nên không cần thao tác gì trên Modal. Chưa thực hiện thực tế (xem mục 6).

## 9. Handoff (task RC.25)
- Nhánh/commit: `claude/rc25-desktop-edition` · base `16d052e` · mã `236f259` · tài liệu ở commit kế tiếp.
- Phụ thuộc tiếp theo: PO xem xét nhánh; IT/PO nghiệm thu trên máy sạch theo [HUONG_DAN_NGHIEM_THU_RC25_DESKTOP_VI.md](../HUONG_DAN_NGHIEM_THU_RC25_DESKTOP_VI.md) (mục cài đặt, đăng nhập Modal, phiên Cloud thật, quay lui).
- `HANDOFF.md` trung tâm chưa sửa: integrator đối chiếu sau review. Không merge, không deploy bởi agent.
