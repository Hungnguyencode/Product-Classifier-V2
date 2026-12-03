# Product Classifier V2 · Bàn giao RC.18 (đồng bộ kết nối + Automatic Recovery)

Giữ nguyên bốn model, prompt, policy, dữ liệu, bảo mật; không deploy, không GPU. Luồng kết nối và thông báo chuyển tài khoản của RC.17 giữ nguyên.

## 1. Đồng bộ trạng thái kết nối UI
- Nguyên nhân: sau khi tự kết nối nền, `/api/config` (trạng thái ủy quyền/nút bắt đầu) và danh sách phiên không được tải lại nên UI vẫn hiện "Chưa kết nối" cho đến khi refresh. Nay UI tự tải lại cả hai khi kết nối thay đổi, và hỏi trạng thái mỗi 2 giây cho đến khi hết giai đoạn khôi phục (`restoring`).
- Tự kết nối chậm: lần kiểm tra đầu của `connect()` lặp lại workspace, deployment, 3 tài nguyên và scope function vừa xác minh; nay bỏ các RPC trùng (SDK thật). Mỗi lần dò worker là một container CPU single-use khởi động lạnh, nên fingerprint xác nhận lần trước được lưu (`last-profile.json`, giá trị công khai) và dò trước, tránh một lần dò hỏng. Vẫn xác minh deployment sau dò và sau khi lấy hàm nền.

## 2. Automatic Recovery
Nguồn đối chiếu: `Product_Classifier_Kaggle_*_FIXED/RESUME_4015` (đọc tĩnh, không chạy). **Mã Postprocessing và Final Recovery không có trong hai notebook hay tệp local** nên không thể kế thừa riêng chúng.

Đã kế thừa từ notebook V1 (bộ tải media):
- Thử lại tối đa nhiều lần với back-off tăng dần cho lỗi tạm thời (V1: 3 lần, 1,5–4 s). Recovery: tối đa 4 lần, chờ 2/8/20 s (mỗi lần gọi vẫn qua bộ tải HTTPS có guard), kể cả 429 (V1 cũng thử lại 429) và mọi 5xx/408/425, timeout, reset, DNS tạm thời, SSL.
- Không thử lại 401/403/404/410, nguồn không được duyệt, địa chỉ không công khai, redirect bị chặn, quá dung lượng (giống V1 và guard V2).
- Dropbox `dl=0 → dl=1` (có sẵn trong transport) và mở rộng: link Dropbox chưa có `dl` thì thêm `dl=1`.
- `http://` của host **đã được duyệt** được nâng lên `https://` (V1 chấp nhận http; V2 chặn). Host, cổng, quyền không đổi; vẫn qua `approved_target` + kiểm tra IP công khai. Dữ liệu RC.14: 83 thiết kế mww `http://fineartamerica.com` đều FAILED, 88 link `www.dropbox.com` FAILED.
- Nhiều thiết kế mỗi dòng rồi mới đến thumbnail, PDF ≤5 trang, ảnh bị cắt (loader V2 giữ nguyên V1).
- Ưu tiên: các dòng cần Recovery được xử lý theo provider có nhiều lỗi nhất trước (dữ liệu hiện tại là mww), trong giới hạn thời gian. Không hardcode provider hay số lượng.
- Giới hạn: ngân sách Recovery 30 phút/container (hết thì dòng còn lại giữ FAILED gốc); mỗi dòng ≤4 lần; chỉ các tham chiếu bị đánh dấu ở lượt đầu; dòng thành công giữ nguyên, chỉ thay dòng FAILED media kỹ thuật (kiểm tra có sẵn trong `merge_recovered`).

Chưa thể áp dụng:
- Mã Postprocessing/Final Recovery của V1 (không có nguồn).
- Tải `http://` thuần, redirect sang host không được duyệt, nguồn bị 401/403/404/410, S3 presigned hết hạn, host ngoài danh sách duyệt (cả thumbnail), đường dẫn mạng riêng — không phải lỗi tạm thời và không được nới bảo mật.
- Lý do lỗi từng dòng không được lưu trong snapshot RC.14 (chỉ mã `MEDIA_ERROR`/`NO_DECODABLE_MEDIA`), nên chưa biết bao nhiêu dòng mww/spokecustom là tạm thời. `production.spokecustom.com` 248/248 FAILED (cả design và thumbnail), nhiều khả năng không phải lỗi tạm thời.
- 150 sản phẩm V1 từng phục hồi: danh tính các dòng này nằm ở CSV V1 private, không đưa lên worker; cần chạy Recovery thật (GPU) trên job mới để biết số lượng khôi phục thực.

## 3. Cập nhật worker (b452ecc và các sửa Recovery)
- Worker v6 vẫn được nhận (fingerprint ghim). Worker này **chưa có** sửa Resume checkpoint rỗng và Recovery mới. Khi kết nối worker cũ nhưng tương thích, UI hiện "Có bản cập nhật AI (không bắt buộc)" và nút **Cập nhật AI** (khi không có phiên chạy dở). Bấm cập nhật dùng đúng đường cập nhật hiện có (giữ Secret, Volume, Dict).
- Chống lặp lỗi hash: test `test_worker_fingerprint_change_must_be_released_deliberately` ghim fingerprint hiện tại; mọi thay đổi mã worker bắt buộc cập nhật ghim và thêm fingerprint đã deploy vào `LEGACY_WORKER_SHA256`.
- Sau khi cập nhật lên bản này, phiên gắn deployment cũ không tiếp tục được (binding theo deployment); hoàn tất phiên PARTIAL trước khi cập nhật (đã có chặn).

## Chưa kiểm thử
Chạy: 10 test tương thích/Recovery mới, 8 test nền Modal hiện có, 13 test UI JS (đạt). Không chạy regression đầy đủ, không GPU, không deploy. Chưa kiểm thử live: tự kết nối, nút Cập nhật AI với v6, hiệu quả Recovery thực, số dòng khôi phục.
