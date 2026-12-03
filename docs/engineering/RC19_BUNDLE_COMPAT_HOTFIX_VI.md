# Product Classifier V2 · RC.19 (hotfix job Failed.csv trên worker v6)

## Nguyên nhân gốc
Job `cd56d29f5e9f48b1` (816 dòng) thất bại với `Background worker interrupted (ValueError)`. ValueError gốc là kiểm tra đầu tiên của worker, `validate_attempt()` (`linux_worker.py`): "Input snapshot or installed C05 worker fingerprint does not match". Worker chỉ nhận job có `bundle_sha256` bằng băm các tệp `WORKER_MODULES` + `production_worker` của chính nó. RC.18 sửa `production_media.py` (thuộc `WORKER_MODULES`) nên `bundle_sha256` của job (`74a314fb…`) khác băm của worker v6 (`e7a4a04c…`, tính từ mã RC.15). Fingerprint tương thích (`check_connection_scope`) đã được ghim cho v6 nên kết nối vẫn "xanh", còn bundle thì không. Đây là lỗi thứ hai cùng họ với lỗi hash RC.15, nằm ở lớp khác. Lỗi này xác định bằng đối chiếu code và băm tại các commit, vì log Modal từ xa không có trong máy local (log local chỉ ghi loại ngoại lệ).
Worker bọc mọi ngoại lệ thành RuntimeError nên Modal retry 3 lần (4 lượt) vô ích.

## Đã sửa
- Khôi phục `production_media.py` về đúng mã RC.15; `rewrite_url` chuyển sang `production_recovery.py` (không thuộc bundle). Băm bundle hiện tại bằng v6: tương thích ngược. Phần mở rộng Recovery vẫn ở worker mới khi cập nhật; v6 chạy được nhưng chưa có chúng.
- Client biết băm bundle của từng worker đã phát hành (`LEGACY_WORKER_BUNDLE_SHA256`) và từ chối gửi nếu job được chuẩn bị bằng bộ tệp khác, với thông báo rõ, trước khi tốn GPU.
- Lỗi vĩnh viễn (ValueError validate, trừ JSONDecodeError và không đè receipt có sẵn): worker ghi receipt `FAILED` có xác minh rồi trả về, không raise nên Modal không retry. (Hiệu lực sau khi cập nhật worker.)
- Cập nhật AI: bước chặn `_assert_update_idle` coi receipt `RUNNING` của lượt đã chết (call kết thúc/hết retry) là đã dừng; trước đó receipt RUNNING còn sót của job này sẽ chặn Cập nhật AI vô thời hạn. Call chưa xác định vẫn chặn.
- Test mới ghim băm bundle bằng v6 và test lỗi vĩnh viễn → FAILED receipt.

## Nhập lại Failed.csv / lô lớn
Failed.csv (816 dòng) hợp lệ và qua được khâu chuẩn bị; `run_background` xử lý theo cửa sổ 256 dòng/120 s. Sau bản sửa job chạy lại được trên v6 (Recovery cũ). Muốn dùng Recovery mới: Cập nhật AI rồi chạy lại.
