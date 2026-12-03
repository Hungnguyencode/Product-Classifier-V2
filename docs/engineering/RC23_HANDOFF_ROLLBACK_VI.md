# RC.23 bàn giao · Tương thích và quay Modal v10 (RC.24) về RC.23

Ngày 04/12/2026. Chỉ đọc code, mô phỏng offline và kiểm gói. **Chưa deploy, chưa Cập nhật AI thật, chưa chạy GPU.** Quay lui trên workspace thật là NOT TESTED.

Hai worker liên quan: RC.23 (v9) compatibility `39f90a4e…3f4bd`; RC.24 (v10) `32211bfb…12f1`. Bundle job của cả hai là `f0393884…2d8` (RC.24 không sửa module nào trong `WORKER_MODULES`).

## 1. Hai chiều kết nối
| Client | Worker trên Modal | Kết quả |
|---|---|---|
| RC.24 | RC.23 (v9) | Kết nối được. `39f90a4e…` nằm trong `LEGACY_WORKER_SHA256`, bundle trùng nên vẫn gửi phiên T4. L4 bị tắt, hiển thị gợi ý Cập nhật AI. Đã có test (`test_rc24_gpu_profile.py`, `test_worker_legacy_compat.py`). |
| **RC.23** | **RC.24 (v10)** | Fingerprint `32211bfb…` không có trong danh sách của RC.23. `verify_scope_and_worker` trả `WORKER_VERSION_MISMATCH` (không phải `SCOPE_MISMATCH`), UI báo "Worker Modal cũ. Chọn Cập nhật AI." Có phiên đang tồn tại thì client vào chế độ `reconcile_only` (chỉ theo dõi/tải kết quả, từ chối phiên mới). Đã mô phỏng offline trên cây `d8602ea`. |

Vì vậy quay lui là một lần **Cập nhật AI** bằng client RC.23, cùng đường dẫn `update_existing_worker` đã dùng cho RC.21–RC.24, không cần lệnh Modal thủ công.

## 2. Việc Cập nhật AI (RC.23) làm và không làm
- Giữ nguyên scope (Secret `<app>-scope`): `scope_sha` băm `ProductionConfig`, RC.24 không đổi lớp này nên hai bản trùng. `update_existing_worker` không ghi Secret.
- Giữ nguyên Volume `<app>-jobs`, `<app>-models` (model cache ~10–12 GB) và Dict `<app>-attempts` vì cùng tên với `create_if_missing`. Sau deploy, code đối chiếu `object_id` của cả ba; sai khác thì dừng với `DEPLOYMENT_CHANGED`.
- Chỉ deploy lại hàm. Id hàm T4 `run_background` quan sát ổn định qua nhiều lần deploy (mọi `job.json` background T4 từ các phiên ngày 03/12 đến phiên T4 chạy bằng RC.24 ngày 04/12 đều ghi cùng một `modal_function_id`).
- Chặn khi đang bận. Phía client: có phiên đang chạy/UNKNOWN thì `JOB_ACTIVE_OR_UNKNOWN`; có phiên `PARTIAL` hoặc `FAILED/CANCELLED` còn checkpoint thì `RESUMABLE_JOB_SCOPE_LOCKED` ("Hoàn tất phiên tạm dừng trước…"). Phía Modal: backlog/input đang chạy, container đang chạy, mọi claim `submit:`/`run:` trong Dict chưa có receipt cuối đều chặn. Hàm L4 không nằm trong danh sách thống kê của guard RC.23, nhưng container L4 đang chạy được tính trong `n_running_tasks` của app, và mọi lượt L4 đã gửi đều có claim `submit:` trong Dict.
- Không xóa job, receipt, kết quả hay model. Hàm `run_background_l4` không còn trong code RC.23 nên không còn được gọi. Việc Modal gỡ hàm đó khỏi app sau deploy chưa quan sát được; dù còn hay mất thì không tốn phí (`min_containers=0`) và RC.23 không tham chiếu.

## 3. Dữ liệu cục bộ
- Bộ cài NSIS chỉ thay thư mục `app` trong `%LOCALAPPDATA%\Programs\ProductClassifierV2`, không chặn cài bản cũ hơn đè lên. Dữ liệu ở `%LOCALAPPDATA%\ProductClassifierV2` (`config`, `jobs`, `desktop.log`) không bị bộ cài hay trình gỡ động tới. Cần đóng ứng dụng trước (bộ cài tự chặn nếu còn mở).
- Phiên **T4 của RC.24 không có trường `modal_gpu`**, giống hệt job của RC.23 theo cả hai chiều.
- Phiên **L4 đã hoàn tất** (`COMPLETED`): có thêm trường `modal_gpu="L4"`. RC.23 bỏ qua trường lạ; mô phỏng trên mã RC.23: `status()` = COMPLETED, `results()` đủ số dòng. Xem kết quả và xuất 5 tệp đọc từ dữ liệu cục bộ, không cần Modal.
- Phiên L4 **chưa xong** (`PARTIAL`, hoặc `FAILED` còn checkpoint): **RC.23 không Resume được.** Mô phỏng: `resume()` ném `RemoteError` "Modal submission could not be confirmed", job chuyển `SUBMITTING` attempt 2 và **không có call mới** (hàm T4 khác `modal_function_id` của hàm L4 cũ). Đây là hành vi RC.23 với job lạ, không phải thay đổi mới. Phòng ngừa: hoàn tất các phiên L4 bằng RC.24 trước khi quay lui (guard `RESUMABLE_JOB_SCOPE_LOCKED` cũng đang chặn Cập nhật AI cho tới lúc đó).
- Binding của job chứa `deployment_version`, đổi sau mỗi lần deploy. Phiên đã kết thúc chỉ đọc cục bộ nên không ảnh hưởng. Phiên chưa kết thúc không đi qua được Cập nhật AI (xem mục 2) nên không bị mồ côi.
- Hồ sơ Modal, `admin.json`, thông tin xác thực: RC.24 không đổi định dạng.
- Trạng thái máy phát triển lúc kiểm (04/12/2026): các phiên L4 hiện có (`532cc7983b464033`, `b1092dda2f18438d`) đều `COMPLETED`; không có phiên L4 chờ Resume.

## 4. Quy trình quay lui (workspace đã chạy RC.24)
Điều kiện: không có phiên đang chạy; không có phiên `PARTIAL`; đã tải/xuất các kết quả cần giữ.
1. Mở ứng dụng RC.24, xem **Lịch sử phiên**: mọi phiên L4 phải `COMPLETED` (hoặc chấp nhận bỏ). Hoàn tất phiên L4 dở bằng RC.24.
2. Sao lưu thư mục `%LOCALAPPDATA%\ProductClassifierV2\jobs` (sao chép, không đổi tên).
3. Đóng hẳn ứng dụng. Chạy `ProductClassifierV2-0.4.0-rc.23-x64-Setup.exe` đã đối chiếu sha256 (xem `HANDOFF.md` mục 1). Portable thì giải nén vào thư mục riêng.
4. Mở RC.23, vào **Cài đặt & Kết nối**, chọn đúng hồ sơ, **Kết nối**. Dự kiến: "Worker Modal cũ. Chọn Cập nhật AI."
5. Chọn **Cập nhật AI**, xác nhận. Không chọn thao tác thiết lập lại, đổi tài khoản hoặc xóa hồ sơ.
6. Sau khi xong, ứng dụng tự kết nối lại. Kiểm: trạng thái Đã kết nối; Lịch sử còn nguyên số phiên; mở một phiên T4 và một phiên L4 cũ xem kết quả.
7. Nghiệm thu nhanh: chạy 8 dòng mẫu một lần bằng T4, so với kết quả đã biết (FIX 5, PER 3, FAILED 0, thời gian ~2 phút nếu nguồn ảnh bình thường).

Dừng và không tiếp tục nếu: có mã `JOB_ACTIVE_OR_UNKNOWN`, `RESUMABLE_JOB_SCOPE_LOCKED` (xử lý phiên đó trước), `DEPLOYMENT_CHANGED` (có ai đổi app giữa chừng; kết nối lại rồi thử lại, báo IT nếu lặp lại), hoặc `UPDATE_NOT_REQUIRED` (worker đã là RC.23: Kết nối kiểm tra lại là đủ).

## 5. Workspace mới (công ty)
Không có worker v10 nên không cần quay lui. Cài RC.23, **Thiết lập AI** deploy trực tiếp worker RC.23, khởi tạo cache model (1 lượt T4 ~3–6 phút, ước tính ~$0,05–$0,12 một lần theo màn hình Thiết lập).

## 6. Bằng chứng
- Gói RC.23: 3 hash khớp manifest, 36 tệp nguồn đóng gói khớp `git show d8602ea`, gói Portable sạch (xem `HANDOFF.md` mục 2).
- `python -m pytest -q tests` trên `d8602ea`: 383 passed. Trên `claude/rc24-gpu-profile` (`d15743b`): 412 passed.
- Mô phỏng RC.23 trên bản trích xuất `d8602ea` (`git archive`, ngoài repo): `WORKER_VERSION_MISMATCH` với worker v10; job L4 `COMPLETED` đọc được; job L4 `PARTIAL` Resume bị từ chối không spawn.

## 7. Việc cần PO thực hiện/ghi nhận
Chạy mục 4 một lần trên workspace phát triển và ghi: thời điểm, `deployment_version` trước/sau, kết quả bước 6–7. Phần này **NOT TESTED** cho tới khi có ghi nhận đó.
