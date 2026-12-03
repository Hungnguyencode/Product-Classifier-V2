# Product Classifier V2 · Bàn giao RC.16 (hotfix tương thích worker v6)

Build từ commit `cd5c4d446a59ea0630c7d1c3bb601a821e18ffb6` (nhánh `codex/final-product-completion`, nền RC.15 `b452ecc`). Windows x64 0.4.0.16, chưa ký số.

## Nguyên nhân lỗi
1. **Dấu vân tay worker thay đổi sau khi deploy v6.** `worker_compatibility_sha256()` của RC.15 băm cả `modal_app_entry`, `modal_background`, `production_recovery`. Commit cuối `b452ecc` sửa `modal_background.py`, nên hash của client mới khác hash worker v6 (deploy từ mã RC.15 đóng gói, hash `2e89ace6…aab1e`). Kết quả: `WORKER_VERSION_MISMATCH` → "Worker Modal cũ". Máy đang cài RC.14 cũng báo v6 là worker cũ vì công thức hash khác.
2. **Vòng khóa.** Phiên `1e5b21ecb8524904` (nền, deployment v6) còn `RUNNING` cục bộ. Không kết nối được (mismatch) nên không đối soát được; trong khi phiên chưa đối soát thì UI khóa nút Cập nhật AI và backend từ chối thiết lập (`JOB_ACTIVE_OR_UNKNOWN`).

## Đã sửa
- Client ghim thêm một fingerprint đã phát hành (`LEGACY_WORKER_SHA256`, v6/RC.15). Worker vẫn tự kiểm tra mã của chính nó với giá trị client gửi; fingerprint lạ vẫn bị báo là worker cũ. Sau lần xác nhận đầu, các lần kiểm tra sau ghim đúng fingerprint đó.
- Khi worker cũ nhưng đang có phiên hiện hữu, ứng dụng kết nối ở chế độ **chỉ đối soát** (`reconcile_only`): giữ nguyên kiểm tra workspace, scope, deployment và binding; theo dõi/tải kết quả được; **từ chối gửi hoặc tiếp tục lượt mới**. Khi hết phiên đang chạy, nút **Cập nhật AI** hiện lại; bấm Cập nhật sẽ tự đóng phiên chỉ-đối-soát.
- Không đổi bốn model, prompt, policy, giao diện, Secret, scope; không deploy, không GPU, không đụng dữ liệu/job `8a4fa1194cce4c10`.

## Khả năng tương thích worker v6
Chấp nhận v6 (RC.15 đóng gói). Hạn chế đã biết: v6 chưa có các sửa worker-side của `b452ecc` (Resume từ checkpoint rỗng sau khi tạm dừng **trước khi nạp model**). Trường hợp đó trên v6 có thể thất bại; tránh bấm Tạm dừng ngay sau Bắt đầu cho tới khi worker được cập nhật.

## Chưa kiểm thử
Không chạy test regression/benchmark/GPU. Chỉ chạy 4 test mới (`tests/ui/test_worker_legacy_compat.py`, đạt), self-check bản đóng băng (đạt) và build. Chưa xác minh live: hash v6 thực tế trên Modal (suy ra từ mốc thời gian và mã RC.15), kết nối thực, chế độ chỉ-đối-soát, Safe Pause/Resume/polling với v6, vòng cài/gỡ trên máy sạch.

## Nghiệm thu thủ công
1. Cài RC.16 (Setup hoặc Portable), mở với dữ liệu hiện có; kiểm tra danh sách phiên, đặc biệt `8a4fa1194cce4c10` (4.409 kết quả) còn nguyên.
2. Chọn hồ sơ `van21727/main`, bấm **Kết nối**. Kỳ vọng: kết nối thành công (v6 được nhận); nếu báo worker cũ thì phiên `1e5b…` vẫn được theo dõi (chế độ chỉ đối soát) và phiên chuyển về trạng thái cuối.
3. Khi hết phiên chạy dở: nếu báo worker cũ, nút **Cập nhật AI** hiện (PO tự quyết định bấm). 
4. Chạy một tệp nhỏ (≤6 dòng): Bắt đầu → thoát ứng dụng → mở lại → tải năm tệp. Thử Tạm dừng an toàn sau khi model đã chạy (có tiến độ) rồi Tiếp tục.
5. Xác nhận Recovery (503/timeout) chỉ thử lại một lần cho nguồn tạm thời.
