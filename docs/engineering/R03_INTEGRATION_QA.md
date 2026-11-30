# R03-INTEGRATION-QA — Kiểm toán UI và backend

Nhánh `qa/r03-integration` bắt đầu tại `67c059ce954a11f45b31c150704ea1b6d30bf9dd`. Xác minh chuỗi tổ tiên `4d4c65e → 70b168d → 0ab5895 → 67c059c` và trạng thái sạch của worktree Codex, `main` và Antigravity trước khi tạo nhánh.

## Bằng chứng vận hành

- PO xác nhận giao diện Dark/Light, nhập Excel bốn sản phẩm, tự ánh xạ sáu trường, xem trước đúng dòng 2–3 và chạy Demo 2/2. Demo ghi 0 PER, 2 FIX và 0 FAILED. Lịch sử trong phiên hiển thị sheet/khoảng dòng, màn chi tiết có truy vết nguồn, confidence, reason, nguồn media và trạng thái rà soát. Năm lựa chọn xuất đều có mặt. PO chấp nhận hướng thiết kế. Đây là kết quả giả lập, chỉ xác nhận thao tác giao diện.
- Đã chạy lại verifier chỉ đọc trên job Modal G5-A `81b0f968f81348ac`. Đối chiếu biên nhận và SHA-256 của hai archive, hai checkpoint và năm tệp xuất với báo cáo đã lưu. PARTIAL 2/4 → restart → COMPLETED 4/4, 2 PER, 2 FIX, 0 FAILED. Giữ bằng chứng cũ theo [biên bản G5-A](R03_G5A_ACCEPTED.md).

## Kiểm toán bảy tệp R03-UI

| Tệp | Kết quả và sửa lỗi |
| --- | --- |
| `pyproject.toml` | Khai báo package data gồm ba asset. Wheel offline chứa đúng các asset UI và tải được khi import trực tiếp. |
| `local_ui.py` | Giữ ID job, kết quả đã kiểm và các tuyến Start/Resume/Export. Dùng `importlib.resources` để đọc UI trong gói. API chi tiết chỉ gửi bốn trường mô tả, số lượng media và hostname. Dùng `null` cho phân loại Demo FAILED, xuất ô trống. Chặn Origin khác với origin HTTP của app, kể cả một dịch vụ localhost khác. |
| `ui_backend.py` | Thay đổi R03-UI chỉ thêm trạng thái/trường hiển thị và thông báo Modal. Provider được lấy từ job. Phê duyệt và token không nằm trong `/api/config`. Chỉ trả hostname và định danh Modal đã qua kiểm tra cấu hình. Quyền C03 chỉ áp dụng cho cấu hình Kaggle. |
| `ui_assets/app.js` | Thay đổi file/sheet/cột/vùng xóa preview, vô hiệu hóa hai nút Start và bỏ phản hồi đọc/xác thực cũ. Poll chỉ có một request mỗi lượt, phản hồi cũ không ghi đè job đang xem. Kết quả có guard riêng. Bỏ lỗi thô khỏi bảng chẩn đoán. KPI AI thật chỉ cộng job thật. Thời gian lượt remote lấy từ artifact đã xác minh. ETA chưa khả dụng khi thiếu tốc độ xử lý trực tiếp. |
| `ui_assets/index.html` | Giữ bố cục được PO duyệt. Chỉnh nhãn KPI và thời gian để xác định đúng phạm vi số đo. |
| `ui_assets/styles.css` | Giữ nguyên Dark/Light, responsive và font hệ thống. Asset tĩnh không cần CDN. |
| `tests/ui/test_r03_professional_ui.py` | Bổ sung xác nhận token giả lập không xuất hiện trong kết quả chi tiết và Demo FAILED trả `null`. Bộ test Node riêng chạy mã JS thực với phản hồi HTTP giả lập đến sai thứ tự. |

### Hành vi và giới hạn đã kiểm

- Nguồn nhiều sheet, ánh xạ tự động/thủ công, khoảng bao gồm hai cận, dòng trống xen giữa, tọa độ gốc, cột Design-only/Thumbnail-only và đầu vào sai đã được kiểm offline. Phần ánh xạ gửi sáu trường C05 theo hợp đồng. Design nhiều ảnh và dự phòng Thumbnail vẫn chạy qua engine cũ.
- Resume dùng đúng snapshot đã băm và checkpoint cũ. Test bao phủ phục hồi sau restart, chặn gửi job trùng khi còn job đang chạy hoặc UNKNOWN, từ chối sửa snapshot, tương thích job lịch sử và bảo toàn kết quả đã commit. Thay đổi QA không chạm engine, model, prompt, policy, checkpoint hay transport Modal/Kaggle.
- Năm tệp xuất được đối chiếu theo cột, số dòng và giá trị với artifact đã xác minh. `source_sheet` và `source_data_row` có ở job dùng selection, gồm cả header của bảng rỗng. Bản ghi giữ `confidence`, `reason`, `source_used`, `needs_review`, `status`, `errors`. PER/FIX là hai nhãn. FAILED là lỗi kỹ thuật với nhãn `null` trong JSON và ô rỗng khi xuất. Công thức bảng tính tiếp tục được trung hòa. Tệp xuất và snapshot riêng vẫn giữ dữ liệu đầu vào gốc theo hợp đồng.
- Mã hiển thị escape giá trị chèn vào HTML. Kết quả chi tiết chỉ hiển thị hostname, không yêu cầu tải media từ trình duyệt. Từ trình duyệt, các lệnh `fetch` dùng API localhost. Truy cập media HTTPS chỉ qua worker và kiểm tra allowlist hiện có. G5-B vẫn cần kiểm thử mạng trực tiếp.
- CRLF/LF trong báo cáo R02 được tái hiện bằng cách đổi đầu ra LF sang CRLF, khiến so byte với generator LF thất bại. Commit `dd7decf` đã thêm `/verification/**/*.ipynb text eol=lf`. `git checkout-index` vào thư mục mới với `core.autocrlf=true` giữ LF và khớp byte với generator của cả C06 và G1b. Không cần thay generator, notebook hay `.gitattributes`.
- Smoke đóng gói offline dùng `python -m pip wheel --no-deps --no-index --no-build-isolation`. Import trực tiếp từ wheel ban đầu lỗi vì `Path(__file__)` truy cập asset bên trong ZIP như tệp thường. Sau khi dùng `importlib.resources`, wheel import thành công với CSS/JS nội tuyến, không CDN và không có workbook/notebook private. Chưa tạo installer.

### Kết quả hồi quy

- Windows, Python 3.12.6. `python -X utf8 -m pytest -q tests -ra --tb=short` tại base R03-UI đạt 295 ca. Sau sửa đạt **296 passed, 0 failed, 0 skipped** trong 64,50 giây. Cả chín tệp nguồn legacy private có mặt. Bộ chính thức chạy đầy đủ, không có fixture thiếu làm chặn ca nào.
- Node 24.22.1. `node --test tests/ui/r03_browser_races.cjs` đạt **4 passed, 0 failed, 0 skipped**. `node --check src/product_classifier/ui_assets/app.js` đạt.

## Nghiệm thu Modal cho UI tích hợp

Chỉ chạy sau khi PO phê duyệt riêng **một job mới với hai lượt**, ghi phạm vi dữ liệu và thời hạn lưu theo quy trình Modal. Quyền của lần G5-A trước không tự động áp dụng. Admin xác minh workspace/app/environment, quyền truyền fixture, allowlist, cấu hình server/client khớp, CUDA:0, `auto_resume=false`, ngân sách và trạng thái các lượt còn mở. Dùng profile và `admin.json` đã được phê duyệt cho lần này. Dừng nếu còn trạng thái UNKNOWN hoặc chưa xác minh cấu hình. [Quy trình cấu hình Modal](R03_GPU_02_MODAL.md)

```powershell
Set-Location 'C:/Users/Admin/Product-Classifier-V2-Codex'
$env:PYTHONPATH = "$PWD/src"
$p = 'C:/private/r03/modal'
$fixtures = 'C:/private/r03/g5a'
$case = "$p/integration-qa"
$admin = "$case/admin.json"  # Admin chuẩn bị riêng theo phê duyệt của lần này
$work = "$case/ui"
New-Item -ItemType Directory -Force "$case/downloads" | Out-Null
python -X utf8 -m product_classifier.local_ui --host 127.0.0.1 --port 8501 --work-dir $work --admin-config $admin
```

1. Mở `http://127.0.0.1:8501`. Trong **Phiên mới**, nhập `smoke.csv`, xác minh sáu trường tự khớp và xem trước bốn dòng. Sau đó nhập `smoke.xlsx`, chọn sheet chứa bốn dòng, kiểm tra ánh xạ và chọn vùng **2–4**. Kiểm tra preview hiện đúng ba dòng nguồn 2, 3, 4. Đã đối chiếu hai tệp cục bộ, ba dòng tương ứng lần lượt có một Design, hai Design và chỉ Thumbnail. Sau khi cố ý đổi một cột hoặc một cận, xác nhận preview ẩn và Start khóa. Khôi phục lựa chọn, bấm xác thực lại. Verifier dưới đây dùng sheet đang hoạt động của workbook và ánh xạ tự động cuối cùng. Nếu chọn sheet khác hoặc giữ ánh xạ thủ công, ghi chính xác `sheet` và `mapping` vào JSON trước khi gửi.
2. Trong **Tùy chọn nâng cao**, đặt `max_rows=2` và chọn tắt tự động tiếp tục. Bấm **Phân loại bằng AI thật** một lần. Đợi **Tạm dừng 2/3**. Ghi nhận job ID, provider và nguồn dòng 2–3 ở kết quả một phần. Giữ receipt lượt đầu bằng lệnh dưới đây trong cửa sổ PowerShell khác.

```powershell
Set-Location 'C:/Users/Admin/Product-Classifier-V2-Codex'
$env:PYTHONPATH = "$PWD/src"
$p = 'C:/private/r03/modal'
$fixtures = 'C:/private/r03/g5a'
$case = "$p/integration-qa"
$id = Read-Host 'Ma job C05 Modal moi'
'{"start_row":2,"end_row":4}' | Set-Content -Encoding utf8 "$case/selection.json"
$verify = @('--root', "$case/ui", '--admin', "$case/admin.json", '--job-id', $id,
            '--evidence', "$case/attempt-1.json", '--csv', "$fixtures/smoke.csv",
            '--xlsx', "$fixtures/smoke.xlsx", '--selection', "$case/selection.json")
python -X utf8 -m verification.r03.modal_acceptance @verify
if ($LASTEXITCODE) { throw 'Kiem tra PARTIAL that bai. Dung truoc Resume.' }
```

3. Dừng UI bằng Ctrl+C và chạy lại lệnh launch với cùng work-dir. Từ **Lịch sử**, mở đúng job và bấm **Tiếp tục phiên** một lần. Nếu trạng thái UNKNOWN, dùng **Theo dõi lại** đúng job. Chờ **Hoàn tất 3/3**. Kiểm tra sheet, dòng 2–4, trường chi tiết và nguồn Design/Thumbnail. Chỉ suy ra nhãn thực từ kết quả này.
4. Tải cả năm tệp cuối từ **Xuất tệp** vào thư mục `downloads` mới, giữ nguyên tên. Chạy lệnh dưới đây. Verifier kiểm snapshot CSV/XLSX, hash đầu vào, hai lượt, checkpoint cha, bảo toàn các bản ghi lượt đầu, nguồn media, mọi ô của năm tệp và SHA-256. Ghi riêng kiểm tra mở file bằng Microsoft Excel Windows.

```powershell
python -X utf8 -m verification.r03.modal_acceptance @verify --downloads "$case/downloads" |
    Tee-Object -FilePath "$case/verification.json"
if ($LASTEXITCODE) { throw 'Doi chieu artifact hoac export that bai' }
```

## Cổng bàn giao

G5-A baseline đã xác minh. Lượt Modal cho UI tích hợp còn chờ phê duyệt riêng và thực thi bởi operator. G5-B cần kiểm mạng HTTPS có kiểm soát và log nguồn/đích. G6 cần PO chấp thuận pilot. Mở tệp bằng Microsoft Excel native vẫn cần bằng chứng. Installer và release nằm ở bước sau.
