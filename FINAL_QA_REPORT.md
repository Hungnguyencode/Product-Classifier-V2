# FINAL QA REPORT — Product Classifier V2, Release Candidate V19 (05/12/2026)

> **Bản công khai đã khử nhạy cảm (05/12/2026).** Đã thay App ID Modal, mã job và tên thư mục job Desktop, đường dẫn trên máy phát triển, số dư tài khoản và tên workbook nhãn người bằng nhãn trung tính. Số liệu đo và nội dung kỹ thuật giữ nguyên. Bản nội bộ gốc được lưu nguyên byte ngoài repo.

> **Cập nhật RC.26 (05/12/2026, tối):** nghiệm thu cuối trên production và bản build `0.4.0-rc.26` ở **mục 10** và `RELEASE_ACCEPTANCE_RC26.md`. Trạng thái các phát hiện ở mục 3 đã được cập nhật; số liệu "NF4 live, 372 nhãn" ở mục 4 được đính chính ở mục 10.3.

Nhãn bằng chứng:
- **MEASURED**: đo từ job, log hoặc checkpoint thật.
- **SIMULATED**: tính offline trên dữ liệu thật đã có.
- **ESTIMATED**: ước tính, chưa chạy.
- **UNVERIFIED**: đã cài hoặc đã thiết kế nhưng chưa chạy trên Modal hoặc máy sạch.
- **BLOCKED**: thiếu dữ liệu, GPU hoặc phê duyệt.

Không chạy Modal trả phí, không deploy, không tải model, không đóng gói, không commit/push. Log Modal được đọc ở chế độ chỉ đọc. Tài liệu chỉ chứa mã lỗi và số tổng hợp, không có URL, tiêu đề sản phẩm hay bí mật. Chi tiết kỹ thuật nằm ở `PERFORMANCE_OPTIMIZATION.md`, mục 20.

## 1. Kết luận

| Hạng mục | Kết luận |
|---|---|
| Đóng gói bản V19 | **GO có điều kiện** (mục 9). Không có lỗi P0. Ba lỗi P1 đã sửa, có test hồi quy. Full suite chạy trong môi trường RC.25: 685 passed, 1 failed là test chập chờn có sẵn |
| Hiệu năng V19 | **Giữ nguyên.** Mã worker thực thi giống V19 từng byte (đã kiểm). Profile mặc định chính là cấu hình V19 đã đo |
| Chất lượng phân loại | **Chưa đạt mục tiêu nghiên cứu** (recall PER ≥ 85 %, Macro-F1 ≥ 90 %, coverage ≥ 93 %). Bản này giữ nguyên chất lượng đã đo của V18/V19. Không thay đổi chính sách nào chưa được kiểm chứng |

## 2. Baseline V19 và checkpoint

| | Thời gian (người dùng đo) | Kết quả | Chi phí |
|---|---|---|---|
| 21 dòng (600–620), job `c05_…(đã ẩn)` | 41,2 s | 19 FIX / 2 FAILED | — |
| 21 dòng (4380–4400), job `c05_…(đã ẩn)` | 47,8 s | 21 FIX | — |
| 100 dòng (600–699), job `c05_…(đã ẩn)` | 115 s | 3 PER / 92 FIX / 5 FAILED | ≈ $0,04 |
| 816 FAILED, job `c05_…(đã ẩn)` | 9m12s (V18: 12m34s) | 5 PER / 169 FIX / 642 FAILED | ≈ $0,16 |

- **Cấu hình hiệu lực (MEASURED, `desktop.log` lúc 10:18–10:19 ngày 05/12):**
  - `Deploy profile: l4-v19-candidate (source=argument) deploy_config=06498cf1…4d0c`;
  - Update AI với đúng 15 biến của `l4-v19`;
  - worker được ghi nhận `72e3b2e8…dd9a` (`last-profile.json`).
- **Checkpoint V19:** `<thư mục archive nội bộ>\v19-checkpoint-20261205\`
  - Nội dung: 74 tệp, patch, git bundle, `CHECKPOINT.json`, `RESTORE.md`, script tạo checkpoint.
  - Đã xác minh: giải nén zip khớp từng tệp; restore sạch; fingerprint worker `72e3b2e8…`, bundle `3b91e87f…`; patch qua `git apply --check`.
- **Checkpoint V18** (`…\v18-checkpoint-20261205\`) giữ nguyên.
- **So sánh V18 và V19 theo từng dòng (MEASURED):** 4 cặp job, 958 dòng.
  - Status, nhãn, mã lỗi và `source_used` **giống hệt nhau 958/958**. `needs_review` cũng giống hệt.
  - Chỉ có 7 khác biệt confidence và 9 khác biệt chuỗi evidence (`reason`), do bf16 với thành phần batch khác nhau.

## 3. Phát hiện theo mức độ

| ID | Mức | Phát hiện | Nguyên nhân gốc | Trạng thái |
|---|---|---|---|---|
| P1-1 | P1 | Bản cài thiếu nguồn worker cho Modal image: `deploy_config.py`, `user_messages.py`, 5 tệp `fast_v2`; các tệp `fast_v2` còn lại bị đặt phẳng sai thư mục. Build sẽ dừng ở `--self-check` (fingerprint đọc các tệp này); thiếu `user_messages.py` thì self-check không phát hiện, nhưng "Cập nhật AI" sẽ hỏng trong container | Danh sách nguồn trong `build.ps1` viết tay, có trước fast_v2 và deploy_config | **ĐÃ SỬA** (mục 19 + 20): `build.ps1` lấy toàn bộ `fast_v2/*.py` theo đúng thư mục; `--self-check` nay kiểm tra các tệp nguồn của image; test bao đóng import thất bại trên script cũ |
| P1-2 | P1 | `python -m product_classifier.local_ui` không áp profile. Khi V19 thành worker legacy, UI mời "Cập nhật AI"; bấm từ entry point này sẽ deploy image mặc định (không fast) đè lên production | Profile chỉ được áp trong `desktop.py` | **ĐÃ SỬA**: `local_ui.main` áp cùng profile và cùng thứ tự ưu tiên, thêm `--deploy-profile`; 3 test |
| P1-3 | P1 | `desktop.py` chạy từ source cần `$env:PYTHONPATH="src"`; nếu máy có bản `product_classifier` khác đã cài thì có thể import nhầm và deploy mã khác | Không tự định vị thư mục `src` | **ĐÃ SỬA**: tự thêm `<repo>/src` khi không chạy bản frozen (bản frozen không đổi); test chạy không có `PYTHONPATH` |
| P2-1 | P2 | Bảng profile (chỉ Desktop dùng) nằm trong `deploy_config.py`, một tệp thuộc fingerprint worker, nên mỗi lần đổi profile hay đổi mặc định là đổi fingerprint và buộc Cập nhật AI | Thiết kế ở mục 19 | **ĐÃ SỬA**: chuyển sang `deploy_profiles.py` (ngoài fingerprint, image không import; có test). Fingerprint đổi **một lần**; V19 được giữ tương thích (mục 6) |
| P2-2 | P2 | Mỗi tiến trình GPU tốn thêm 8–13 s ở batch đầu vì Triton build lại 7 launcher `.so` (MEASURED: `new_native_files` = 7 ở mọi tiến trình V19, kể cả batch Recovery chỉ có 1 dòng mất 17,3 s) | Cache Triton cố ý không khôi phục mã native từ Volume (ranh giới bảo mật, mục 14) | **HOÃN** (mục 5) |
| P2-3 | P2 | Recall PER thấp: 0,726 trên 528 nhãn khớp của production cuối (mục 10.3); 0,718 trên 597 nhãn (mục 13.4) | PER bị đoán FIX với evidence `commercial_art`, confidence 0,95, không bật review (mục 4) | **HẠN CHẾ ĐÃ BIẾT** của quy trình có người rà soát; cải thiện cần GPU và PO |
| P2-4 | P2 | Bản phát hành sẽ build từ cây chưa commit (manifest ghi `source_dirty=true`): khó tái lập | Chưa có phê duyệt commit | **ĐÃ XỬ LÝ (RC.26)**: commit release cục bộ, build từ cây sạch (mục 10) |
| P2-5 | P2 | Worker image dùng PyMuPDF (AGPL-3.0); repo chưa có tệp LICENSE/NOTICE | Chưa rà soát pháp lý | **ĐÃ XỬ LÝ cho dùng nội bộ (RC.26)**: gói Desktop có `THIRD_PARTY_NOTICES.txt` (mọi thư viện đóng gói đều permissive); build chặn PyMuPDF trong gói Desktop. PyMuPDF chỉ được cài vào image trên tài khoản Modal của người dùng. Phân phối ra ngoài công ty vẫn cần rà soát pháp lý |
| P3-1 | P3 | `test_local_ui_demo_mode_and_server_protections` chập chờn (WinError 10053) | **Lỗi thật của server** (RC.26): POST bị từ chối trước khi đọc body → socket đóng còn dữ liệu chưa đọc → Windows gửi RST | **ĐÃ SỬA (RC.26)**: đọc bỏ body chưa đọc; test hồi quy (mục 10.4) |
| P3-2 | P3 | 3 test fail khi tiến trình test có sẵn biến `PC_FAST_*` của v18/v19 (test giả định môi trường mặc định) | Test hygiene. Cây v18 khôi phục cũng fail cùng 3 test (mục 19.11) | MỞ, không ảnh hưởng sản phẩm |
| P3-3 | P3 | Ảnh rất lớn (≤ 180 MP) được chuyển sang RGBA ở độ phân giải đầy đủ trước khi thu nhỏ, nên tốn RAM | Mã giải mã V1-parity; số lượt giải mã song song đã bị chặn | Giữ nguyên, vì đổi sẽ phá V1 parity |
| P2-6 | P2 | `QWEN_INVALID_OUTPUT` trên toàn bộ dữ liệu: 16 dòng (NF4/T4 lịch sử) → 51 (L4 bf16); 35 dòng từng là FIX nay FAILED (−0,79 điểm coverage) | Hành vi bf16 đã biết (dòng 601); output không hợp lệ không bao giờ bị đổi thành nhãn | **HẠN CHẾ ĐÃ BIẾT** (RC.26, mục 10.2). Parser V2.1 vẫn tắt, cần PO + kiểm chứng trả phí |
| P3-5 | P3 | `qa_audit` chọn archive theo thứ tự chuỗi (`result-a99.zip` sau `result-a186.zip`) | Lỗi công cụ của mục 20 | **ĐÃ SỬA (RC.26)**, có test; số liệu mục 4 được đính chính ở mục 10.3 |
| P3-4 | P3 | `QWEN_INVALID_OUTPUT` (ví dụ dòng 601) không ghi lại *cấu trúc* output, nên không xác nhận được Parser V2.1 có cứu được dòng đó không | Telemetry chưa có | **HOÃN**: thêm vào worker sẽ đổi bundle và làm hỏng việc tiếp tục các job V19 đang lưu |

Các mục đã kiểm và **không** thấy lỗi:
- Chống chèn công thức CSV/XLSX: `= + - @` sau khoảng trắng.
- SSRF: chỉ HTTPS tới host được duyệt; mọi bước redirect đều xác minh địa chỉ public; chống DNS rebinding bằng cách kết nối đúng địa chỉ đã kiểm.
- Dropbox: `dl=0` được đổi thành `dl=1`.
- Ảnh không có phần mở rộng: Pillow tự nhận dạng định dạng.
- Ảnh trong suốt: ghép lên nền trắng.
- Giới hạn PDF 4 trang và giới hạn byte.
- Bí mật: không có token Modal trong `desktop.log`, dữ liệu job hay repo; các chỗ khớp đều là slug URL hoặc mã nguồn.
- Dữ liệu riêng: `legacy/`, `runtime/`, `*.xlsx`, `*.csv`, `*.sqlite*` đều đã được git-ignore.
- Hành vi mới của V19 trên production:
  - `length_rejects` = 197, khớp đúng 197 `BYTE_LIMIT` của V18;
  - host dispatch giữ lại 15–94 dòng mà nhãn không đổi.

## 4. Chất lượng: PER bị đoán FIX

- **Dữ liệu:** 600 nhãn người (`Blind_600`), loại S023/S113/S567, còn 597.
  - Ghép theo khóa chính xác (tiêu đề, designs, thumbnail), không theo vị trí.
  - Prompt và policy của job V2 NF4 live (`c05_…(đã ẩn)`, chạy được 2.946 dòng) giống V19 (`prompt 775a6ae0…`, `v2-po-direction-1`).
  - Kết quả ghép: job V2 NF4 khớp 372 nhãn; các job V18/V19 (600–699) chỉ khớp 10 nhãn. **So sánh V19 với ứng viên trên cùng tập nhãn: BLOCKED**, cần lượt chạy ở mục 8.
- **Công cụ mới:** `python -m verification.perf.qa_audit`.
  - Ghép theo khóa; chia calibration/test theo nhóm, không để hai tập dùng chung design, thumbnail hay tiêu đề (seed `pc-v2-qa20-split-1`, nhóm lớn nhất 39); tính McNemar; chỉ in số tổng hợp.
  - Có 3 test trên dữ liệu tổng hợp.

| Tập | Coverage | Macro-F1 | PER P | PER R |
|---|---|---|---|---|
| Mục 13.4: L4 bf16, media đóng băng, 597 nhãn (MEASURED trước đây) | 0,913 | 0,862 | 0,983 | 0,718 |
| V2 NF4 live, 372 nhãn khớp (MEASURED trên lượt dở dang `result-a99`, xem đính chính mục 10.3) | 0,879 | 0,820 | 0,975 | 0,678 |
| — phần calibration (216) | 0,898 | 0,870 | 1,000 | 0,750 |
| — phần test (156) | 0,853 | 0,747 | 0,932 | 0,577 |
| V18 = V19 = NF4 trên 10 nhãn chung | 1,000 | 0,867 | 1,000 | 0,667 |

- **Hồ sơ 55 dòng PER bị đoán FIX (SIMULATED trên 372 nhãn):**
  - 53/55 có evidence `commercial_art`; 46 dòng confidence 0,95; 49 dòng không bật `needs_review`.
  - Chỉ 2/55 tiêu đề có dấu hiệu cá nhân hóa (custom/personalized).
  - Recall theo provider: jondohd 11/36 (31 %), mww 58/73, printway 47/61.
  - Nhóm FIX đúng có cùng hồ sơ: `commercial_art`, 0,95, không review. Vì vậy **metadata không tách được FN khỏi TN**.
- **Các nhóm nghi vấn** (F1, thể thao, phim, chân dung khách hàng/gia đình/thú cưng, tên kèm chức danh, chữ tương phản thấp):
  - **UNVERIFIED**: cột "Evidence / lý do" của bộ nhãn trống ở cả 265 dòng PER.
  - Từ khóa trong tiêu đề hầu như không xuất hiện ở các dòng FN. Đây là dấu hiệu nằm trong ảnh, cần mô hình nhìn ảnh mới xác định được.
- **Bộ chọn "lượt hai" theo metadata (SIMULATED, chọn trên calibration, đo trên test):**
  - Theo provider: bắt 3/26 FN trên calibration nhưng 11/29 trên test → **không ổn định**.
  - Theo loại sản phẩm: 0/29 trên test.
  - Theo nguồn thumbnail: 3/29.
  - **LOẠI**: không có bộ chọn đủ tin cậy.
- **Lượt hai bằng ảnh (prompt khác hoặc tập trung vào chữ/khuôn mặt):** BLOCKED. Cần PO duyệt chính sách và một lượt GPU trên 597 nhãn.
- Không bao giờ suy PER từ khuôn mặt, tên hay thú cưng. Không đổi nhãn tự động.
- **Uncovered:** 43/45 dòng là `MEDIA_ERROR` (chủ yếu provider mww); 2 dòng là `QWEN_INVALID_OUTPUT`. Muốn coverage ≥ 93 % thì phải giải quyết media, không phải model.
- **Parser V2.1-strict:**
  - Đã đọc lại: parser **giữ nhãn PER/FIX của chính model**, chỉ bỏ mã evidence ngoài danh mục, bật `needs_review` và trả mã `QWEN_EVIDENCE_UNKNOWN`. **Không** đổi output lỗi thành FIX.
  - Dòng 601: không có cấu trúc output để xác nhận (P3-4).
  - Vẫn tắt; PO quyết định.

## 5. Hiệu năng

MEASURED, từ log V19 (5 tiến trình).

| Chỉ số | Giá trị |
|---|---|
| Batch đầu | 14,8 / 18,2 / 21,1 s (12 dòng); 17,3 s (Recovery, 1 dòng); luôn `new_native_files = 7` |
| Batch sau (đã ấm) | 5,7–8,7 s |
| verify_overlapped | 6,3 / 6,4 / 20,3 / 20,7 / 20,7 s (hai cụm; có lẽ do cache của Volume, không điều khiển được) |
| qwen_ready | 16,4–25,7 s |
| Triton restore | 7,2–8,8 s (`key_seconds` 3,8–5,8 s), nằm ngoài đường găng |
| 816 dòng | `length_rejects` 197; host dispatch giữ tối đa 36 dòng; Recovery ≈ 287 s (V18 ≈ 400 s); large_wait 395 s (V18 447 s) |

- **Đã cài trong vòng này:** không có thay đổi hiệu năng ở worker. Có chủ đích: mọi thay đổi worker sẽ đổi bundle, làm các job V19 đang lưu không tiếp tục được, và đưa release lên mã chưa đo.
- **Hoãn: build sẵn launcher.** Sau khi verify xong, chạy một lượt sinh giả (ảnh tổng hợp, kết quả bỏ đi) trong lúc media của batch đầu đang tải. Thiết kế:
  - Biến opt-in `PC_FAST_PREWARM`; chạy sau `verify_overlapped`, nên không chạm tới kiểm tra hash.
  - ESTIMATED: −6…−10 s mỗi tiến trình. R21 ≈ 38–42 s, Recovery cũng nhanh hơn 6–10 s.
  - Cần đổi worker và chạy kiểm tra trả phí (R21 ×2, ≈ $0,02).
  - Phương án khôi phục `.so` từ Volume bị **loại**, vì phá ranh giới "Volume không cung cấp mã native".
- **Loại hoặc không lặp lại:** đổi GPU/model, Hybrid, bỏ verify, host cap 8 (chưa đo), các thí nghiệm đã bị loại ở mục 13–19.

## 6. Cấu hình phát hành và tương thích

**Mặc định release:** profile `l4-v19`, digest `06498cf15ea226ec2e2f04d74923968caa4297268cfa3e2271252d035cc04d0c`.

| Biến | Giá trị |
|---|---|
| `PC_ENGINE` | `fast` |
| `PC_FAST_BATCH` | `12` |
| `PC_FAST_EARLY_FEATURES` | `1` |
| `PC_FAST_HOST_DISPATCH` | `1` |
| `PC_FAST_HOST_LIMIT` | `4` |
| `PC_FAST_KERNELS` | `fla` |
| `PC_FAST_LENGTH_PRECHECK` | `1` |
| `PC_FAST_MEDIA_WORKERS` | `12` |
| `PC_FAST_PRECISION` | `bf16` |
| `PC_FAST_REUSE_MB` | `256` |
| `PC_FAST_THREADS` | `24` |
| `PC_FAST_TRITON_CACHE` | `1` |
| `PC_FAST_VERIFY_READERS` | `8` |
| `PC_MODAL_GPU` | `L4` |
| `PC_RECOVERY_POLICY` | `adaptive` |

- **Người dùng thường:** mở app là được, không cần Python, PowerShell hay biến môi trường.
- **Chạy từ source:** `.\runtime\r25-build-env\Scripts\python.exe packaging\windows\desktop.py` (không cần `PYTHONPATH`).
- **Thứ tự ưu tiên:** biến `PC_*` đặt tay > `--deploy-profile` > `%LOCALAPPDATA%\ProductClassifierV2\config\deploy-profile.json` > `l4-v19`.
- Tên cũ `l4-v19-candidate` vẫn dùng được (cùng biến, cùng digest).
- **Fingerprint:**
  - worker mới `4cd1b489595ff1fbfd9b58bf2f7ff031fd4a2d13097f8291b22e8a27f55f399b`;
  - bundle **không đổi** `3b91e87ffa98d79bb151af9af14df81d4046d2dd69a53bcf3502e38a8e5b8118`.
  - Trong 38 tệp thuộc fingerprint, chỉ `deploy_config.py` khác V19, và chỉ khác ở chỗ đã bỏ bảng profile. Hai tệp khác chỉ lệch ký tự xuống dòng.
- **Tương thích:**
  - Worker V19 đang deploy (`72e3b2e8…`) nằm trong danh sách legacy, ánh xạ tới bundle hiện tại. App mới kết nối và chạy bình thường, chỉ hiện gợi ý "Cập nhật AI" (không bắt buộc). Ở chế độ legacy, kiểm tra cấu hình được bỏ qua theo thiết kế.
  - Nếu Cập nhật AI (deploy, cần duyệt): worker mới có cùng mã thực thi và cùng digest.
  - Job V19 đang lưu hoặc tạm dừng: tiếp tục được trên cả hai worker, vì bundle không đổi.
  - Job V18 tạm dừng (bundle `4b96da48…`): chỉ chạy được trên worker V18, vốn đã bị thay từ khi deploy V19. Không có gì thay đổi so với trước.
  - Tài khoản Modal và profile đã lưu: không đổi định dạng.
- **Quay lui:**
  - tạo `deploy-profile.json` với `{"profile": "l4-v18"}` (hoặc `"t4-v13"`), rồi Cập nhật AI;
  - quay lui mã: khôi phục checkpoint V19 hoặc V18 theo `RESTORE.md`.

## 7. Kiểm thử

| Lệnh | Kết quả |
|---|---|
| `runtime/r25-test-env` (không đặt `PYTHONPATH`): `python -m pytest -q -p no:cacheprovider tests` (full suite, chạy một lần) | **685 passed, 1 failed** (`test_local_ui_demo_mode_and_server_protections`, WinError 10053, chập chờn có sẵn: chạy riêng 5 lần thì 3 pass, trên cây V19 gốc 5/6 pass) |
| `tests/perf/test_release_candidate.py` | 48 passed (gồm test mới: profile V19, profile chỉ dùng ở Desktop, local_ui, khởi động không cần `PYTHONPATH`, nguồn đóng gói) |
| `tests/perf/test_qa_audit.py` (mới) | 3 passed |
| `desktop.py --self-check` (từ source, không đặt `PYTHONPATH`) | exit 0 |

## 8. Kế hoạch kiểm chứng trả phí tối thiểu (CẦN DUYỆT)

| Bước | Mục đích | Ngân sách (ESTIMATED) |
|---|---|---|
| 1. Cài bản mới trên máy sạch, kết nối worker V19 (legacy), chạy R21 | Xác nhận cài đặt, profile và tương thích | ≈ $0,01 |
| 2. (Tùy chọn) Cập nhật AI (deploy), rồi chạy lại R21 | Xác nhận worker `4cd1b489…` cho kết quả như V19 | ≈ $0,01 |
| 3. Chạy toàn bộ 4.409 dòng (nghiệm thu), rồi `qa_audit` trên 597 nhãn | Đo chất lượng V19 trên cùng tập nhãn; ≈ 70–85 phút | ≈ $1,3–1,7 |
| 4. (Vòng sau) thí nghiệm build sẵn launcher (mục 5) | −6…−10 s mỗi tiến trình | ≈ $0,02 + deploy |

**Tổng ≈ $1,5–2,0.**

## 9. Checklist nghiệm thu và GO/NO-GO

**Điều kiện để GO đóng gói:**
- [ ] PO/Integrator duyệt commit cây release (để `source_dirty=false`), hoặc chấp nhận build từ cây chưa commit.
- [ ] Rà soát pháp lý PyMuPDF/LICENSE (P2-5). Không chặn việc build, nhưng chặn phân phối ra ngoài công ty.
- [ ] `build.ps1 -DesktopSmoke`: self-check và smoke đều pass; manifest SHA256 được tạo.

**Cài trên máy sạch:**
- Máy chưa có Python, chưa từng đặt `PC_*`. Cài bằng Setup.exe; bản Portable cũng thử.
- `desktop.log` có dòng `Deploy profile: l4-v19 (source=default) deploy_config=06498cf1…`.
- Không có WebView2 thì tự chuyển sang trình duyệt mặc định.
- Thư mục `_internal\product_classifier\` có `deploy_config.py`, `user_messages.py` và đủ 12 tệp `fast_v2\`.
- Đăng nhập tài khoản Modal; kết nối worker V19 (gợi ý cập nhật là tùy chọn).
- Chạy R21: ≈ 45–50 s, 21 FIX.
- Đủ 5 export; chống chèn công thức (ô bắt đầu bằng `=` được thêm `'` ở đầu).

**Chức năng RC.25/V19:**
- Job nền tiếp tục khi đóng app.
- Tạm dừng / Tiếp tục; tiếp tục từ checkpoint.
- Intelligent Recovery cùng ledger (`manual_retry`).
- Thử lại thủ công; tái sử dụng media.
- Bỏ phiên / Mở lại phiên.
- Chuyển tài khoản.
- Cập nhật AI theo cấu hình; chặn cập nhật khi đang có job tạm dừng.

**Chạy toàn bộ 4.409 dòng:**
- Đủ 4.409 dòng, không trùng, đúng thứ tự.
- Mỗi dòng là PER, FIX hoặc FAILED kỹ thuật, kèm mã lỗi.
- Ghi lại thời gian và chi phí.
- `qa_audit` trên 597 nhãn:
  - PER precision ≥ 0,97;
  - recall, Macro-F1 và coverage không thấp hơn mục 13.4 quá biên nhiễu (McNemar p ≥ 0,05 so với tham chiếu).
- Mục tiêu nghiên cứu (recall ≥ 0,85, Macro-F1 ≥ 0,90, coverage ≥ 0,93) **không** phải điều kiện của bản này.

**Phán quyết:**
- **GO cho đóng gói** khi đủ các điều kiện trên.
- **NO-GO cho việc tuyên bố đạt mục tiêu chất lượng nghiên cứu.**

## 10. Cập nhật RC.26: nghiệm thu cuối trên production (05/12/2026)

Nguồn: job, checkpoint, export và `desktop.log` có sẵn; log Modal đọc ở chế độ chỉ đọc. Không chạy Modal trả phí, không deploy, không thử lại URL. Chi tiết số liệu: `PERFORMANCE_OPTIMIZATION.md` mục 21; đóng gói: `RELEASE_ACCEPTANCE_RC26.md`.

### 10.1 Production và toàn vẹn dữ liệu (MEASURED)
- Worker v20 = profile `l4-v19` (digest `06498cf1…`), fingerprint `4cd1b489…`, bundle `3b91e87f…`, GPU L4 (cấu hình bake trong image).
- Full 4.409 dòng: 69m26s worker time, setup 61 s, PER 543 / FIX 3.185 / FAILED 681. Bị preempt một lần, tự tiếp tục từ checkpoint.
- Recovery bổ sung trên 681 FAILED: 6m31s, 4 FIX (người dùng đã xác nhận thủ công), 677 FAILED.
- **Gộp theo ID: PER 543, FIX 3.189, FAILED 677, coverage 84,65 %, worker time 75m57s.**
- `rc26_acceptance`: không thiếu/trùng dòng; Recovery ánh xạ 1-1, đúng thứ tự lên đúng 681 dòng failed (6 trường); không ghi đè dòng đã phân loại; số đếm, summary, manifest và SHA-256 archive khớp; 5 tệp export của cả hai job khớp từng dòng, không có ô công thức chưa được vô hiệu hóa.

### 10.2 So với lịch sử (MEASURED)
- Worker time 468m20s → 75m57s (**6,2×**). Chi phí quan sát ≈ $8,43 → ≈ $1,5 (Recovery bổ sung chưa đo riêng).
- Lịch sử gộp: PER 578, FIX 3.180, FAILED 651 (coverage 85,23 %). 145 dòng đổi trạng thái: PER→FIX 68, FIX→PER 33, FIX→FAILED 35, FAILED→FIX 9.
- **35 dòng FIX→FAILED đều là `QWEN_INVALID_OUTPUT`** (P2-6). Không phải lỗi toàn vẹn dữ liệu; output không hợp lệ không bị đổi thành nhãn. Trên nhãn người, hai kết quả không khác biệt có ý nghĩa (10.3), nên tôi **không** coi đây là hồi quy chặn phát hành. Đây là hạn chế cần PO biết.

### 10.3 Chất lượng (MEASURED, 528/597 nhãn khớp chính xác)
| | Coverage | Macro-F1 | PER P | PER R |
|---|---|---|---|---|
| Cuối gộp | 0,947 | 0,860 | 0,989 | 0,726 |
| — test (208) | 0,928 | 0,794 | 0,980 | 0,583 |
| Lịch sử gộp | 0,949 | 0,855 | 0,972 | 0,726 |
| Lịch sử full | 0,905 | 0,855 | 0,972 | 0,734 |

- McNemar cuối vs lịch sử gộp: 8/10, p = 0,81.
- Tiêu chí mục 9: precision ≥ 0,97 **đạt**; recall, Macro-F1 và coverage không thấp hơn tham chiếu quá biên nhiễu **đạt**. Mục tiêu nghiên cứu (recall 0,85, Macro-F1 0,90, coverage 0,93 trên toàn bộ dữ liệu) **không đạt**; recall PER thấp là hạn chế đã biết của quy trình có người rà soát.
- 69 nhãn không khớp vì design/thumbnail trong workbook khác dữ liệu job; không nới cách ghép.
- **Đính chính mục 4:** số liệu "V2 NF4 live, 372 nhãn" lấy từ archive dở dang `result-a99.zip` do lỗi sắp xếp của `qa_audit` (P3-5, đã sửa). Số đúng của job đó là dòng "Lịch sử full". Kết luận định tính về FN `commercial_art` không đổi.

### 10.4 Lỗi đã sửa trong RC.26
- **P3-1 (WinError 10053):** không phải test sai mà là lỗi server. POST bị từ chối trước khi đọc body → socket đóng còn dữ liệu → Windows gửi RST → client nhận lỗi kết nối thay cho phản hồi 403. Tái hiện 172/600; sau sửa 0/600. Test hồi quy fail khi bỏ bản sửa. Không nới assertion nào.
- **P3-5:** `qa_audit` đọc archive của attempt hiện tại.
- **Đóng gói:** `THIRD_PARTY_NOTICES.txt`; kiểm từng nguồn worker trong gói trùng byte với cây release; chặn PyMuPDF trong gói Desktop; đo thời gian khởi động trong `desktop.log`.

### 10.5 Kiểm thử
Full suite (`runtime/r25-test-env`, không `PYTHONPATH`): **691 passed, 0 failed**.

### 10.6 Phán quyết
- Không có lỗi toàn vẹn dữ liệu hay hồi quy vật chất chặn phát hành. GO/NO-GO cho bàn giao nội bộ: `RELEASE_ACCEPTANCE_RC26.md` mục 8.
- **NO-GO** cho việc tuyên bố đạt mục tiêu chất lượng nghiên cứu.
