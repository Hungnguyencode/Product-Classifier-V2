# R07 — Kiểm toán độc lập ứng viên phát hành Windows

Nhánh `qa/r07-final-release`. Baseline `2c139bad55504e7add4f1d27a6e8b613a2a893ef`. Chuỗi đã kiểm `8074485` (Codex WIP) → `d35c288` (Anti R04) → `820404f` (Anti R05/R06). Phạm vi ban đầu là 16 tệp, 1.994 dòng thêm, 4 dòng xóa. R07 giữ nguyên engine, policy, model, prompt, provider transport và hợp đồng checkpoint; rà soát mã WIP lẫn bản hoàn chỉnh. Worktree Anti và main chỉ được đọc.

## Phát hiện và xử lý

| Mức | Phát hiện và bằng chứng | Xử lý |
| --- | --- | --- |
| Cao | rc.1 nhảy vào nhánh dọn `app-next` dù chưa xác nhận thư mục thuộc ứng dụng. Kiểm độc lập trên thư mục mới chỉ có tệp tổng hợp cho kết quả exit 1 nhưng mất tệp đánh dấu trong `app-next`. Bài R04 cũ chỉ kiểm tệp ở thư mục gốc nên vẫn đạt. | Tách nhánh từ chối trước khi có quyền dọn. Kiểm cùng ca với rc.2. Dừng phân phối rc.1. |
| Cao | `AdminRemoteConfig.load()` biến `null`, số, boolean và các kiểu không hợp lệ thành chuỗi tham chiếu phê duyệt. Chuỗi không rỗng qua được điều kiện cục bộ nếu các trường khác hợp lệ. Provider/worker vẫn có kiểm tra riêng. | Từ chối kiểu sai thay vì ép thành chuỗi. Desktop trở về Demo khi cấu hình sai. Năm giá trị lỗi được test. |
| Trung bình | Verifier máy sạch bỏ qua bộ cài/ZIP bị thiếu, kiểm tra gỡ cài đặt chỉ nhìn Registry/lối tắt/thư mục runtime rồi kết luận binary đã xóa. | Yêu cầu đúng hai artifact và đối chiếu hash/kích thước. Gỡ cài đặt kiểm đường dẫn executable đã ghi trước thao tác. Hướng dẫn so hash job/config để chứng minh bảo toàn. |
| Trung bình | Hướng dẫn bàn giao khuyên bỏ qua SmartScreen, mô tả binary theo người dùng là chỉ đọc và dùng cấu hình ví dụ bật quyền gửi. | Xóa hướng dẫn bỏ qua cảnh báo ở R04/R05/R06. Yêu cầu IT phê duyệt kênh cài. Mẫu cấu hình khóa quyền. `icacls` trên thư mục cài mặc định của máy phát triển cho thấy quyền thừa kế Full Control cho tài khoản hiện tại. Token chạy QA có integrity Medium, nhóm Administrators chỉ dùng để từ chối. `.pcv2-install` xác định phạm vi thao tác installer; quyền bảo vệ vẫn do Windows ACL quyết định. |
| Trung bình | Các bài Anti chỉ cài lại cùng bản và phục hồi staging/backup mô phỏng. | R07 diễn tập rc.2 → rc.1 → rc.2 với runtime Demo tổng hợp. Thu hẹp cam kết tới dữ liệu, phiên bản và ca đã kiểm. Giữ kiểm tra lỗi đĩa, reparse point, chính sách endpoint và máy sạch trong phạm vi QA độc lập. |
| Thấp | Tài liệu gán `confidence` cho sản phẩm nói chung và nhầm thời gian/xuất nguyên tử của toàn nhóm. | Mô tả confidence của artwork được chọn theo đúng engine. Tài liệu ghi rõ atomic từng tệp, phân biệt tọa độ nguồn và index job. |
| Thông tin | Test notebook được báo fail ở worktree Anti. Chính xác là C06 `C06_GPU_Benchmark.ipynb`, có 631 CRLF trong bản Anti; G1b có 2.101 CRLF. Cả hai khớp generator khi chuẩn hóa LF. Checkout mới với `core.autocrlf=true` giữ LF và byte khớp trực tiếp. Biến thể CRLF tái tạo lệch byte; chưa biết khi nào file Anti có CRLF. | Giữ `.gitattributes` và logic notebook. Sửa tham chiếu sai C04 trong tài liệu. |

## Đối chiếu 16 tệp

| Phạm vi | Kết quả |
| --- | --- |
| `packaging/windows/{build.ps1,desktop.py,icon.py,requirements-build.txt,setup.nsi}` | PyInstaller onedir chứa Python 3.12, UI nội tuyến, icon, openpyxl và Modal 1.6.4. NSIS chạy cho tài khoản hiện tại qua HKCU. Probe cục bộ dùng Mutex và bind 127.0.0.1, thử lại khi cổng bị chiếm. Thoát sạch không hủy job remote; Demo đang chạy ngăn thoát. Build dựa trên pin, phiên bản và manifest; chưa chứng minh build lặp giống byte (ZIP có metadata thời gian). |
| `src/product_classifier/{local_ui.py,io.py}` | Demo lập snapshot sau khi xuất, kiểm hash input, lựa chọn, schema từng kết quả và năm tệp khác rỗng khi phục hồi. Chưa xác minh lại hash mỗi export Demo sau khi khởi động lại. C05 có cơ chế kiểm fingerprint riêng. Kết quả XLSX giữ thứ tự/giá trị, định dạng `0.0%` trên số, freeze A2, filter, màu/wrap; CSV giữ UTF-8 BOM và `;`; công thức đầu ô được trung hòa. |
| `tests/ui/{test_r04_windows_packaging.py,test_r05_lifecycle_qa.py}` và `verification/r05/{verify_r04_installed.py,verify_r05_lifecycle_gaps.py,clean_machine_check.ps1}` | Đọc test thực tế và chạy trên máy phát triển bằng thư mục tổng hợp. Mọi cài lại/nâng cấp của verifier dùng `/D` trỏ tới đúng thư mục thử. Kiểm tra trước HKCU/lối tắt và token không nâng quyền. Giữ nguyên thư mục cài mặc định đã có trên máy và dữ liệu operator. |
| `docs/engineering/{R04_WINDOWS_PACKAGING.md,R05_LIFECYCLE_AND_CLEAN_MACHINE_QA.md,R05_R06_CODEX_AUDIT_INDEX.md}` và `docs/R06_PRODUCT_HANDOVER_GUIDE_VI.md` | Các số liệu Anti được giữ như bằng chứng lịch sử. R07 sửa mô tả phân phối, quyền, xác thực, rollback, CRLF và trạng thái cổng. Nhóm mục Quick-Start/thao tác thường ngày và mục quản trị/kỹ thuật trong chính tài liệu R06 để tránh nhân bản. |

## R06 — Hợp đồng sản phẩm và xác thực Modal

- `input_selection.ALIASES` khớp đủ sáu danh sách R06. Ưu tiên tên chuẩn, chuẩn hóa hoa/thường và cụm khoảng trắng/`_`/`-`, alias mơ hồ cần ánh xạ. Input `.csv` UTF-8 có hoặc không BOM dùng `;`/`,` hoặc `.xlsx`. Tệp ≤15 MiB, JSON ≤22 MiB. Sheet mặc định là sheet active. Khoảng một-based gồm hai cận và giữ khe dòng trống. Trường CSV xuống dòng có dấu ngoặc kép vẫn là một bản ghi. Một trong Design/Thumbnail có thể được bỏ khỏi mapping.
- `row_index` là index zero-based trong tập đã chọn, `source_data_row` là tọa độ one-based của dữ liệu nguồn. C05 giữ hash snapshot và phạm vi qua Resume. Trạng thái từ xa PREPARED/SUBMITTING/QUEUED được UI nhóm thành STARTING, RUNNING/OUTPUT_READY thành RUNNING, PARTIAL thành INTERRUPTED; UNKNOWN phải theo dõi đúng job. Counts đến từ kết quả đã xác minh. Bản nháp/phiên Demo chưa hoàn tất không có checkpoint Resume. Chủ động mở lại danh sách chỉ đọc local; Theo dõi/Resume có thể gọi cloud.
- Năm export giữ 14 cột chuẩn và hai cột nguồn khi dùng selection; `FAILED` để `classification` trống. Parser V2 duyệt confidence do Qwen sinh, hữu hạn trong `[0,1]`, chọn cùng assessment với artwork được giữ (FIX hợp lệ đầu tiên nếu không gặp PER, dừng ở PER hợp lệ đầu tiên). Điểm chưa hiệu chuẩn, không phải xác suất đúng đã đo. Demo dùng điểm giả lập. [Hợp đồng lựa chọn](R03_UX_01_CONTRACT.md)
- Đường dẫn default: binary `%LOCALAPPDATA%\Programs\ProductClassifierV2\app`; runtime `%LOCALAPPDATA%\ProductClassifierV2`, gồm `config/admin.json`, `jobs/demo_*`, `jobs/c05_*`, `desktop.log`, `port.txt`. Theme lưu theo origin trình duyệt, nên cổng khác có thể dùng lựa chọn khác. Log desktop xoay vòng theo ngưỡng 256.000 byte, hai bản backup. Dữ liệu/URL nguồn có thể còn trong input/export riêng theo hợp đồng.
- Modal adapter gọi SDK đã đóng gói từ tiến trình desktop. Chứng thực dùng profile `~/.modal.toml` hoặc `MODAL_CONFIG_PATH`/`MODAL_PROFILE`, hoặc cặp biến `MODAL_TOKEN_ID` và `MODAL_TOKEN_SECRET` do IT cấp cho đúng tài khoản Windows. Không phụ thuộc CLI/Python cài riêng trên máy nhân viên cho Modal; Kaggle adapter vẫn gọi CLI riêng. Cấu hình local, credential, phê duyệt bằng văn bản và Secret/scope phía worker là bốn điều kiện riêng. `--self-check` cùng so khớp nguồn worker chứng minh bundle cục bộ; chưa chứng minh xác thực và end-to-end bằng executable đóng gói trên máy nhân viên. [Modal SDK configuration](https://modal.com/docs/sdk/py/latest/config)

## Bằng chứng G5-A và các cổng

| Cổng | Trạng thái |
| --- | --- |
| G5-A | Hai hồ sơ R03 đối soát chỉ đọc. `81b0f968f81348ac`: PARTIAL 2/4, restart, COMPLETED 4/4, 2 PER/2 FIX. `bdb23ab6521a41f4`: PARTIAL 2/3, restart, COMPLETED 3/3, 1 PER/2 FIX. Mỗi job khớp năm export, hai checkpoint và hai archive. PO xác nhận Excel native cho job tích hợp, 3 dòng, 16 cột. Scope tích hợp đã khóa. Các lượt này dùng UI chạy từ nguồn. |
| G5-B | Mở. CPU offline có bằng chứng. Còn HTTPS có kiểm soát và log nguồn/đích, cùng lỗi egress từ worker đã triển khai hoặc quyết định giới hạn có chữ ký. [Runbook G5-B](R03_G5B_SECURITY_ACCEPTANCE.md) |
| G6 | Chờ PO ký. H03 V2 weighted conditional accuracy 90,52%, precision 97,19%, recall 65,91%, F1 78,55%, coverage có trọng số 76,96%. Nhãn tham chiếu AI chưa được người rà soát độc lập. Pilot phải rà **từng** dòng PER/FIX/FAILED trước khi dùng cho nghiệp vụ. [Nghiên cứu đã khóa](R01_RESEARCH_CLOSEOUT.md) |
| G7 / xác thực | Máy Windows sạch, Excel native với XLSX mới từ bản đóng gói, và Modal từ executable trên máy nhân viên vẫn NOT TESTED. Không gọi thêm GPU trong R07. |
| Authenticode | rc.1 và rc.2 chưa ký. Kiểm tra hash là một phần của quyết định phân phối do IT kiểm soát. |

## Artifact và hồi quy độc lập

| Artifact | Byte | SHA-256 |
| --- | ---: | --- |
| rc.1 Setup | 22.926.687 | `147a7c7e78ffa5efa400bd764cd1148ebf1027fbb576c40274044f052365be3d` |
| rc.1 Portable | 29.799.097 | `28f4a336d39712c2ce9179509e6b1e139655e02d4ad12d6918c3cddbeb7d2b48` |
| rc.1 executable trong ZIP | 10.469.671 | `ec84245341394a368b6377aac0b10e49ff4d49dfac558b2647767fd75a4b3937` |
| rc.2 Setup | 22.937.773 | `85bfcb98eea28d7d033d44f44bddec76a1bbee6796310adff6ed9b3c3dba959a` |
| rc.2 Portable | 30.381.106 | `0cd7c9266e1e52636608e3c97be66de2796ac3ec5b7ecc76070e11a033574eb2` |
| rc.2 executable trong ZIP | 10.469.850 | `1f6bc4cd34cbb2e9c008fffd9cb38b33197a6df4cb0c1dd1b8f049640d8c2e33` |

rc.1 gốc thuộc worktree Anti, manifest trỏ `d35c288e453fbdd98f874f2cc35c5e53dc650e3f`, `source_dirty=false`. Build cuối rc.2 tại `runtime/r04-dist/0.4.0-rc.2/`, manifest trỏ commit sạch `7770d7ebf01af48476a23f3278d18695e588bbc1`, bao gồm sửa mã tại `813ff5e`. Setup và executable của cả hai bản có Authenticode `NotSigned`. PE executable trong Portable xác nhận AMD64. Đã đối chiếu 21 nguồn worker, asset UI và danh sách tệp đóng gói. Không thấy tệp cấu hình quản trị, dữ liệu khách hàng, notebook, checkpoint hay trọng số trong các gói đã kiểm. Bản build thử rc.2 có manifest `source_dirty=true` được cách ly khỏi thư mục phân phối. Giữ nguyên các tệp gốc rc.1.

| Kiểm thử | Thu thập / đạt / lỗi / bỏ qua / lỗi thu thập |
| --- | --- |
| `python -X utf8 -m pytest -q tests -ra --tb=short` tại `820404f`, có đủ 9 nguồn private | **303 / 303 / 0 / 0 / 0**, 109,65 s |
| Cùng lệnh sau sửa mã tại `813ff5e` | **308 / 308 / 0 / 0 / 0**, 79,15 s |
| `node --test tests/ui/r03_browser_races.cjs` | **6 / 6 / 0 / 0 / 0** |
| `verify_r04_installed.py` và `verify_r05_lifecycle_gaps.py` | R04 **12/12**, R05 **6/6** cho rc.1 và rc.2 trên máy phát triển; log JSON trong `runtime/r07/`. Script R05 nhóm sáu kiểm tra vào bốn mục JSON. |
| Hồi quy bảo toàn thư mục ngoài phạm vi | rc.1 exit 1, tệp tổng hợp mất; rc.2 exit 1, tệp tổng hợp giữ nguyên. |
| `clean_machine_check.ps1 -Step VerifyHashes` | Hai bản pass. Manifest thiếu file bắt buộc bị từ chối bởi verifier đã sửa. |
| Diễn tập đổi phiên bản bổ sung | rc.2 từ chối approval `null` và vẫn chạy Demo. rc.2 → rc.1 → rc.2 cùng thư mục cài cô lập, cả hai bản đọc lại job Demo. Hash của các tệp dưới `config/` và `jobs/` giữ nguyên qua đổi phiên bản và gỡ cài đặt. |

Kiểm thử lifecycle dùng thư mục cài và dữ liệu tổng hợp, chỉ chạy khi HKCU và lối tắt không xung đột. Kiểm qua executable thật gồm Unicode, `--self-check`, Demo mặc định, một instance, xung đột cổng, CSV/XLSX, năm export, phục hồi sau restart, cài lại cùng bản, từ chối gỡ thư mục không nhận diện và giữ cấu hình/lịch sử khi gỡ. Đây là máy phát triển, dùng openpyxl để đọc XLSX. Đổi phiên bản trên job C05, runtime thật và máy sạch vẫn chưa được kiểm.

**Phán quyết kỹ thuật:** **TECHNICAL AUDIT PASS** trong phạm vi R07 cho rc.2; rc.1 **FAIL** tại ca dọn thư mục ngoài phạm vi. **PILOT RELEASE NOT READY** vì G5-B, G6, G7 và nghiệm thu Modal bằng bản cài chưa hoàn tất. Không ký, phát hành hoặc merge trong R07.

## Việc còn lại cho operator

1. IT duyệt kênh phân phối, so commit/version/hash từ manifest và chạy checklist G7 trên Windows x64 sạch với tài khoản chuẩn. Dừng khi có cảnh báo endpoint. Lưu chứng cứ Excel native từ bản cài đang nghiệm thu.
2. Admin được cấp quyền chạy probe G5-B với endpoint đã duyệt, đối chiếu log nguồn/đích. Mọi kiểm thử Modal end-to-end bằng bản cài cần phê duyệt mới cho dữ liệu và lượt thực thi; giữ đóng scope nghiệm thu cũ. PO quyết định và ký G6.
3. Trước **2026-12-07 23:59:59 UTC+7**, admin kiểm kê `C:/private/r03/modal/integration-qa/ui/c05_jobs/c05_667a0b4df2f2`, xác nhận `job.json` đúng ID `bdb23ab6521a41f4`. Đối chiếu `input.json`, `result-a1.zip`, `result-a2.zip` (chứa checkpoint), `exports`, `C:/private/r03/modal/integration-qa/downloads` và `C:/private/r03/modal/integration-qa/attempt-1.json`. Trên `pc-c05-r03-v1-jobs` chỉ đối chiếu hai prefix `bdb23ab6521a41f4/a1` và `bdb23ab6521a41f4/a2` cùng các khóa `submit:`/`run:` tương ứng của ledger. Xử lý theo approval, ghi mốc và phạm vi, kiểm retention riêng của log/metadata. Giữ nguyên `81b0f968f81348ac`, model cache, deployment và hồ sơ tổng hợp được phép lưu. Không xóa trong R07.

Kiểm kê chỉ đọc trước khi admin thực hiện bước 3:

```powershell
$case = 'C:/private/r03/modal/integration-qa'
$job = "$case/ui/c05_jobs/c05_667a0b4df2f2"
$id = 'bdb23ab6521a41f4'
if ((Get-Content -LiteralPath "$job/job.json" -Raw | ConvertFrom-Json).job_id -ne $id) {
    throw 'Job khong khop; dung kiem ke'
}
Get-ChildItem -LiteralPath $job, "$case/downloads" | Select-Object Name, Length
Get-Item -LiteralPath "$case/attempt-1.json", "$case/verification.json" | Select-Object Name, Length
foreach ($attempt in @('a1', 'a2')) {
    python -m modal volume ls pc-c05-r03-v1-jobs "/$id/$attempt" --env main --profile van21727
    if ($LASTEXITCODE) { throw 'Doi chieu Volume that bai' }
}
```

Chỉ sau khi xác minh đúng workspace, app đã idle và scope đã khóa, admin dùng công cụ retention được công ty duyệt cho đúng hai prefix đã kiểm kê và các bản sao cục bộ của job. Xác nhận lại hai prefix đích và kiểm kê cục bộ sau thao tác. Chuyển yêu cầu xóa log/metadata do provider quản lý cho quản trị viên workspace. Giữ biên bản tổng hợp và hồ sơ phê duyệt theo chính sách.
