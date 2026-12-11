# Backlog RC.29

Ghi theo yêu cầu PO ngày 11/12/2026. Chưa làm; mỗi mục cần PO duyệt trước khi bắt đầu.

## B1. Đổi thứ tự Thiết lập AI / Cập nhật AI: deploy worker → xác minh → mới ghi Secret

- **Hiện tại:** `guided_setup` (Thiết lập AI) ghi Secret `<app>-scope` trước, rồi mới kiểm/deploy worker. Nếu deploy hỏng, worker cũ (v22) chạy với phạm vi mới. Với phạm vi HTTPS công khai, v22 chặn mọi ảnh, nên production thực tế ngừng chạy. Desktop mới từ chối gửi trong trường hợp này, nhưng không tự khôi phục.
- `update_existing_worker` (Cập nhật AI) đã theo đúng thứ tự an toàn: deploy, xác minh worker mới trên phạm vi cũ, rồi mới chuyển Secret.
- **Mong muốn:** mọi luồng chỉ ghi Secret sau khi worker mới đã deploy và được xác minh. Deploy hỏng thì phạm vi cũ còn nguyên và production vẫn chạy.
- **Lưu ý:** đây là thay đổi phía Desktop (`modal_onboarding.py`), không đổi fingerprint worker. Cần test cho từng điểm hỏng (deploy, probe, ghi Secret).

## B2. Vì sao 26/97 dòng có URL http của bộ dữ liệu A ra FAILED

- Ở RC.27, 97 dòng của bộ dữ liệu A có URL `http://` (7 tên miền, đều trong designs) cho kết quả 68 FIX, 3 PER, 26 FAILED. Các dòng này đi qua cơ chế thử lại cùng đường dẫn qua https/443.
- **Cần xem:**
  - mã lỗi từng dòng: `causes` của Recovery, `BYTE_LIMIT`, mã HTTP;
  - FAILED do tên miền không phục vụ https, do 404/403 hay do giới hạn thời gian;
  - các dòng có thumbnail https dùng được hay không.
- Chỉ phân tích chỉ-đọc trên kết quả đã có. Không mở http/80 khi chưa có quyết định của PO.
