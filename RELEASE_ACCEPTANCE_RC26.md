# RELEASE ACCEPTANCE — Product Classifier V2 `0.4.0-rc.26` (05/12/2026)

> **Bản công khai đã khử nhạy cảm (05/12/2026).** Đã thay App ID Modal, mã job và tên thư mục job Desktop, đường dẫn trên máy phát triển, số dư tài khoản và tên workbook nhãn người bằng nhãn trung tính. Số liệu đo và nội dung kỹ thuật giữ nguyên. Bản nội bộ gốc được lưu nguyên byte ngoài repo.
>
> Biên bản ghi phạm vi nghiệm thu tại thời điểm 05/12/2026 (bàn giao nội bộ). Phát hành trên GitHub là quyết định riêng: xem [RELEASE_NOTES_RC26.md](RELEASE_NOTES_RC26.md). Commit build `36eb2fe` không được công bố; tag `v0.4.0-rc.26` trỏ về commit công khai `42e4c71` có mã nguồn trùng tree hash với commit build.

Nhãn bằng chứng: **MEASURED** (đo từ job, log, checkpoint, bản build thật), **ESTIMATED** (ước tính), **UNVERIFIED** (chưa chạy), **NOT TESTED** (chưa kiểm tra). Tài liệu chỉ chứa số tổng hợp, không có URL, tiêu đề sản phẩm hay bí mật. Không chạy Modal trả phí, không deploy, không push, không phát hành công khai.

## 1. Kết luận và định danh bản

| Mục | Giá trị |
|---|---|
| Phán quyết bàn giao nội bộ | **GO** (mục 8), kèm các hạn chế đã biết và checklist máy sạch còn lại |
| Phiên bản | `0.4.0-rc.26` (Windows `0.4.0.26`), x64, chưa ký số, **chỉ dùng nội bộ** |
| Commit release | `36eb2fe1fc57ed60f478da69a2d30e3a5b9b7ada` (nhánh `claude/rc25-desktop-edition`, base `71ea4db`; chưa push) |
| `SHA256.json` | `source_commit=36eb2fe1…`, `source_dirty=false`, `signed=false` |
| Fingerprint worker / bundle | `4cd1b489595ff1fbfd9b58bf2f7ff031fd4a2d13097f8291b22e8a27f55f399b` / `3b91e87ffa98d79bb151af9af14df81d4046d2dd69a53bcf3502e38a8e5b8118`. Tính lại từ nguồn trong gói và từ bản clone sạch: trùng khớp |
| Profile mặc định | `l4-v19`, digest `06498cf15ea226ec2e2f04d74923968caa4297268cfa3e2271252d035cc04d0c`, GPU L4. Worker production v20 = chính bản này |
| Giữ nguyên | 4 model, policy `v2-po-direction-1`, Fast V2, Recovery thích ứng, mọi tính năng Desktop RC.25. **Tắt:** Parser V2.1, Prewarm, Hybrid |
| Checkpoint | Trước commit: `<thư mục archive nội bộ>\rc26-precommit-20261205\` (86 tệp, restore sạch ra đúng fingerprint). Sau commit: `…\rc26-release-20261205\` (git bundle của nhánh, artifact, `CHECKPOINT.json` ghi sha256 của bundle, `RESTORE.md`; clone từ bundle ra đúng commit và fingerprint) |

## 2. Production (MEASURED)

Công cụ: `python -m verification.perf.rc26_acceptance` (`PERFORMANCE_OPTIMIZATION.md` mục 21). Kết quả `accepted = true`.

| | Lịch sử | RC.26 (worker v20, L4) |
|---|---|---|
| Full 4.409 dòng | 430m01s worker time, 186 lượt, setup 45m53s | **69m26s**, 1 lượt (1 lần preempt, tự tiếp tục), setup 61 s; worker wall 72m41s |
| Full: PER / FIX / FAILED | 572 / 3.021 / 816 | 543 / 3.185 / 681 |
| Recovery | 38m19s: 6 / 159 / 651 | Recovery bổ sung trên 681 FAILED: **6m31s**, setup 23,4 s: 0 / 4 / 677 (4 FIX đã được người dùng xác nhận) |
| **Gộp theo ID** | 578 / 3.180 / 651, coverage 85,23 %, 468m20s | **543 / 3.189 / 677, coverage 84,65 %, 75m57s** |
| Chi phí quan sát | ≈ $7,85 + ≈ $0,58 | ≈ $1,38 (theo chênh lệch số dư tài khoản) + Recovery bổ sung chưa đo riêng (ESTIMATED ≈ $0,11–0,13) |

- Worker time nhanh hơn **6,2×**; setup nhanh hơn ≈ 45×. Thời gian người dùng chờ (wall-clock) xấp xỉ worker wall ở trên; không đo riêng phía Desktop.
- **Toàn vẹn:** mỗi job đúng một kết quả cho mỗi dòng; số đếm khớp `job.json`/`summary.json`; SHA-256 archive khớp manifest; full cuối và lịch sử cùng `input_sha256`. Đầu vào Recovery bổ sung trùng từng dòng, đúng thứ tự với 681 dòng failed (6 trường); gộp 1-1, không ghi đè dòng đã phân loại.
- **5 tệp export** (Personalized/Fixed/Failed/Combined CSV, Combined.xlsx) của job full và job Recovery: khớp từng dòng với archive đã xác minh (4.409/543/3.185/681 và 681/0/4/677), ô bắt đầu bằng `= + - @` đều được vô hiệu hóa. Ứng dụng không tự tạo một bộ export đã gộp; kết quả gộp ở trên do công cụ nghiệm thu tính.
- **Chuyển trạng thái (gộp):** PER→FIX 68, FIX→PER 33, FIX→FAILED 35, FAILED→FIX 9 (145 dòng, 3,3 %). 35 dòng FIX→FAILED đều là `QWEN_INVALID_OUTPUT` (bf16), không phải lỗi dữ liệu (mục 2.1).
- Benchmark V19 riêng trên 816 FAILED gốc (`job#9`, 9m12s, 5 / 169 / 642, ≈ $0,16) **không** gộp vào số liệu trên.

### 2.1 Chất lượng phân loại (MEASURED, `qa_audit`)
528/597 nhãn người khớp chính xác (69 nhãn có design/thumbnail khác dữ liệu job; không nới cách ghép).

| | Coverage | Macro-F1 | PER precision | PER recall |
|---|---|---|---|---|
| **RC.26 gộp** | **0,947** | **0,860** | **0,989** | **0,726** |
| — tập test theo nhóm (208) | 0,928 | 0,794 | 0,980 | 0,583 |
| Lịch sử gộp | 0,949 | 0,855 | 0,972 | 0,726 |

- McNemar RC.26 vs lịch sử gộp: 8/10, p = 0,81: không khác biệt có ý nghĩa. Precision tăng (FIX→PER sai giảm từ 5 xuống 2).
- Mục tiêu: precision ≥ 0,97 **đạt**; recall ≥ 0,85, Macro-F1 ≥ 0,90 **không đạt**; coverage ≥ 0,93 đạt trên tập nhãn, **không đạt** trên toàn bộ dữ liệu (84,65 %).
- **Hạn chế đã biết:** recall PER thấp (bỏ sót ≈ 27 % PER trong các dòng được phân loại; 33 % nếu tính cả dòng FAILED). Quy trình có người rà soát 100 % là bắt buộc.
- `QWEN_INVALID_OUTPUT`: 16 dòng (NF4/T4 lịch sử) → 51 (full RC.26) → 49 (sau gộp). Các dòng này giữ FAILED + review, không bao giờ bị gán nhãn. Cần PO quyết về Parser V2.1 (đang tắt) và một lượt kiểm chứng trả phí nếu muốn xử lý.

## 3. 677 FAILED còn lại (MEASURED, log Modal chỉ đọc + `rows.json`)
| Nhóm | Dòng | Khả năng cứu |
|---|---|---|
| Nguồn không còn (404/410) | 283 | Không; cần nguồn ảnh mới |
| Bị từ chối truy cập (401/403), kể cả 26 dòng có thêm host bị chặn | 106 | Không |
| http→https rewrite vẫn 403 | 83 | Không (0/83 mọi lượt) |
| Vượt giới hạn an toàn: BYTE_LIMIT kể cả khi streaming 21, quá số pixel 6 | 27 | Không (giới hạn bảo mật) |
| Không giải mã được | 3 | Không |
| **Lỗi nguồn vĩnh viễn** | **502** | |
| Host chưa được duyệt (`MEDIA_SCOPE_BLOCKED`) | 6 | Chỉ khi admin duyệt host |
| Timeout (80) và lỗi máy chủ 5xx (31), đã hoãn (`manual_retry` = 111) | 111 | Có thể thử lại thủ công; lịch sử 0/111 qua 4 lượt production |
| `QWEN_INVALID_OUTPUT` (32 media đủ, 17 media một phần) | 49 | Không bằng thử lại |
| `MEDIA_ERROR` không có mã trong log | 9 | UNVERIFIED |
| **Tổng** | **677** | |

## 4. Kiểm thử hồi quy (MEASURED)
| Lệnh | Kết quả |
|---|---|
| Full suite, `runtime/r25-test-env` (CPython 3.12.6, pytest 8.4.2), không `PYTHONPATH`, trên cây release | **691 passed, 0 failed** |
| Test chập chờn WinError 10053: nguyên nhân là lỗi server (POST bị từ chối đóng socket khi body chưa đọc → RST). Đã sửa, không nới assertion | Tái hiện 172/600 → 0/600; test hồi quy fail khi bỏ bản sửa |
| `tests/ui/desktop_e2e_harness.py` (cửa sổ WebView2 thật từ mã RC.26, dữ liệu tổng hợp) | **pass**: nhập CSV và XLSX qua hộp chọn tệp thật, lưu export qua "Save as" (trùng byte với export backend), liên kết ngoài mở bằng trình duyệt mặc định, hộp thoại thông tin đăng nhập hiện và nằm trên cùng, chặn đóng khi bận |

## 5. Đóng gói và kiểm tra bản build (MEASURED)

**Artifact** (`<thư mục repo>\runtime\r04-dist\0.4.0-rc.26\`, bản sao ở checkpoint release):

| Tệp | Byte | SHA-256 |
|---|---|---|
| `ProductClassifierV2-0.4.0-rc.26-x64-Setup.exe` | 25.899.792 | `2ff131099aefbb95e049042f2db4a82740a267456c767d090065daeb06ab2f96` |
| `ProductClassifierV2-0.4.0-rc.26-x64-Portable.zip` | 33.124.314 | `5f57606515d064f1fbd9a38eb21a548a91b9f1285914fa2fa0e49101d51490b2` |
| `ProductClassifierV2.exe` (trong gói) | 12.697.976 | `07718498b885c9e61304cdf730a6d9beff0b6784dfaced0647f111f9d1c2958a` |
| `SHA256.json` | 1.108 | manifest; hash của hai artifact được tính lại và khớp |

**Build** (`build.ps1 -Version 0.4.0-rc.26 -DesktopSmoke`, CPython 3.12.6 + `requirements-build.txt` đúng pin, NSIS 3.12): pass toàn bộ các bước: asset UI, dữ liệu Modal SDK, DLL WebView2, tệp cấm, `THIRD_PARTY_NOTICES.txt`, **47 nguồn worker trùng byte với cây release**, không có PyMuPDF, `--self-check` của exe đóng gói, smoke cửa sổ Desktop, NSIS, Portable, manifest.

**Nội dung gói Portable** (1.178 tệp, 62 MB):
- Có `ProductClassifierV2.exe`, `THIRD_PARTY_NOTICES.txt`, `_internal\product_classifier\` (47 nguồn worker, đủ 12 tệp `fast_v2`, `deploy_config.py`, `user_messages.py`, `ui_assets`). `deploy_profiles.py` được biên dịch vào exe; bằng chứng là dòng `Deploy profile: l4-v19 (source=default) deploy_config=06498cf1…` khi chạy.
- Fingerprint tính trực tiếp từ nguồn trong gói: `4cd1b489…` / `3b91e87f…`.
- Không có CSV/XLSX/SQLite/khóa/`.env`/`admin.json`/notebook/model/log/cấu hình người dùng. `.pem` duy nhất là bộ CA công khai của certifi. Quét bí mật: chỉ có chuỗi ví dụ `ak-0123…` trong stub của Modal SDK (giống RC.25); không có định danh workspace, email hay tên tệp khách hàng.
- Exe là **GUI subsystem**: không mở cửa sổ console.
- Hạn chế: zip tạo bằng `Compress-Archive` của Windows PowerShell dùng `\` trong đường dẫn (giống RC.25). Giải nén bằng Windows Explorer bình thường; một số công cụ khác báo cảnh báo.

**Khởi chạy exe đóng gói thật** (đo bằng thời điểm tạo tiến trình → sự kiện UI đã tải, ghi trong `desktop.log`):

| Kịch bản | UI tải xong | Kết quả |
|---|---|---|
| Smoke trong build (Demo + export) | 4,26 s | pass |
| Portable đã giải nén, `--self-check` | — | exit 0 |
| Portable, smoke Demo + export | 1,65 s | pass: dashboard, CSS, upload 2 dòng, Demo COMPLETED, tải export HTTP 200 |
| Portable, người dùng mới (thư mục dữ liệu trống), mở lần đầu | 1,77 s | UI + 4 API HTTP 200; trạng thái Modal "chưa kết nối" (đúng cho người dùng mới); mở lần hai → exit 2 (giữ một phiên); đóng cửa sổ → exit 0 sau 1,65 s; log 0 lỗi |
| Portable, mở lại | 2,13 s | như trên; đóng sau 1,29 s |
| **Setup cài đè RC.25 đang dùng** (`/S`, 7 s, exit 0) | — | Thay đúng exe (`07718498…`), registry `0.4.0-rc.26`, shortcut Desktop và Start Menu trỏ exe mới, không còn `app-backup` |
| Mở bằng **shortcut Desktop** (như double-click), dữ liệu thật | 5,22 s (lần đầu sau khi cài) | Profile `l4-v19` mặc định; 3 profile Modal giữ nguyên; tự kết nối lại sau ≈ 15–20 s ở nền (UI vẫn dùng được trong lúc đó) → `CONNECTED`, `can_start=true`, **không yêu cầu Cập nhật AI**; 46 phiên hiển thị, hai job production COMPLETED, đủ 5 export |
| Đóng, rồi mở lại bằng **shortcut Start Menu** | 2,24 s | đóng sau 3,8 s, exit 0, ghi "remote attempts, if any, were not cancelled" |
| Dữ liệu người dùng trước/sau nâng cấp và 2 lần chạy | — | **845/845 tệp `config\` và `jobs\` giữ nguyên hash**; không thêm, không mất |

Không cần Python, PowerShell, `PYTHONPATH` hay biến môi trường (máy kiểm tra không có biến `PC_*`).

## 6. Cài đặt, cập nhật, quay lui

**Cài mới (người dùng mới):**
1. Đối chiếu sha256 của Setup với bảng ở mục 5.
2. Chạy `ProductClassifierV2-0.4.0-rc.26-x64-Setup.exe`, theo trình hướng dẫn. Cài cho người dùng hiện tại vào `%LOCALAPPDATA%\Programs\ProductClassifierV2`, không cần quyền admin. Tạo shortcut Desktop và Start Menu. SmartScreen có thể cảnh báo vì chưa ký số: chọn "More info → Run anyway" nếu sha256 khớp.
3. Mở app bằng shortcut → **Cài đặt & Kết nối** → đăng nhập/nhập token Modal của chính mình → **Thiết lập AI** (deploy worker L4 lên tài khoản đó; có phí Modal theo tài khoản).
4. Portable: giải nén zip vào một thư mục, chạy `ProductClassifierV2.exe`. Dùng chung dữ liệu `%LOCALAPPDATA%\ProductClassifierV2` với bản cài.

**Cập nhật từ RC.25/V19:** đóng app (bộ cài từ chối chạy khi app đang mở) → chạy Setup RC.26. Tài khoản, phiên, job, export giữ nguyên.
- Worker production v20 đã là RC.26: **không cần Cập nhật AI**.
- Worker V19 (`72e3b2e8…`): vẫn chạy, chỉ hiện gợi ý Cập nhật AI (tùy chọn; cùng mã thực thi).
- Worker cũ hơn (RC.23/RC.25, T4): app vẫn nhận ra (danh sách legacy) và gợi ý Cập nhật AI. Nên Cập nhật AI để chạy trên L4 với cấu hình đã kiểm chứng, nhưng chỉ khi không có job đang chạy hoặc tạm dừng.

**Quay lui:**
- **Cấu hình worker (khuyến nghị):** giữ app RC.26, tạo `%LOCALAPPDATA%\ProductClassifierV2\config\deploy-profile.json` với `{"profile": "l4-v18"}` (hoặc `"t4-v13"`), mở app → Cập nhật AI. Xóa tệp này và Cập nhật AI để về `l4-v19`.
- **Ứng dụng về RC.25:** đóng app, chạy Setup RC.25 (`runtime\r04-dist\0.4.0-rc.25\`, sha `7c6d2d77…`), rồi Cập nhật AI. RC.25 không nhận worker RC.26 và sẽ deploy worker T4 của nó. Job RC.26 đang tạm dừng không tiếp tục được trên worker RC.25, nên hoàn tất hoặc bỏ trước. Dữ liệu người dùng không bị xóa.
- **Mã nguồn:** `rc26-release-20261205\RESTORE.md` (commit release) hoặc checkpoint V19/V18.
- **Gỡ cài đặt:** Settings → Apps → Product Classifier V2 → Uninstall. Chỉ xóa thư mục ứng dụng và shortcut; dữ liệu `%LOCALAPPDATA%\ProductClassifierV2` được giữ.

## 7. Còn phải kiểm tra trên máy sạch (NOT TESTED)
Mọi kiểm tra ở mục 5 chạy trên máy phát triển (có Python, có repo, đã có WebView2 Runtime 158). **Chưa thực hiện nghiệm thu trên máy sạch.** Checklist cho IT:
- [ ] Windows 10/11 x64 chưa từng có Python, repo hay biến `PC_*`; tài khoản người dùng thường.
- [ ] Đối chiếu sha256; cài Setup; SmartScreen; shortcut Desktop/Start Menu mở app bằng double-click, không console.
- [ ] Máy **không** có WebView2 Runtime: app tự mở UI bằng trình duyệt mặc định và báo rõ.
- [ ] `desktop.log`: `Deploy profile: l4-v19 (source=default) deploy_config=06498cf1…`; thời gian `UI loaded` (so với 1,6–5,2 s ở mục 5).
- [ ] Người dùng mới: đăng nhập Modal qua UI, Thiết lập AI trên tài khoản mới (có phí), chạy R21 (≈ 45–50 s, ≈ $0,01).
- [ ] Demo, nhập CSV/XLSX, 5 export, mở `Combined.xlsx` bằng Excel.
- [ ] Pause/Resume, đóng app khi job nền đang chạy rồi mở lại, Bỏ/Mở lại phiên, chuyển tài khoản.
- [ ] Bản Portable trên máy sạch; gỡ cài đặt.
- [ ] Rà soát pháp lý trước khi phân phối ra ngoài công ty (PyMuPDF AGPL trong image worker; `THIRD_PARTY_NOTICES.txt`).

## 8. GO / NO-GO
- **GO cho bàn giao nội bộ.** Không có lỗi P0/P1 mở, không có lỗi toàn vẹn dữ liệu, không có hồi quy vật chất chặn phát hành. Full suite xanh. Cả Setup và Portable đều khởi chạy bình thường bằng double-click/shortcut, không cần lệnh thủ công. Nâng cấp giữ nguyên tài khoản và phiên. Cấu hình AI đóng gói đúng profile L4 đã kiểm chứng.
- Điều kiện kèm theo: IT chạy checklist máy sạch (mục 7) trước khi phát cho nhiều người; nhân viên rà soát 100 % kết quả.
- **NO-GO** cho: tuyên bố đạt mục tiêu chất lượng nghiên cứu (recall PER 0,726 < 0,85); phát hành công khai hoặc phân phối ra ngoài công ty khi chưa rà soát pháp lý và chưa ký số.
