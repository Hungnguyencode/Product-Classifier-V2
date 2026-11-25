# C05 · Hợp đồng phân loại tổng quát cho Antigravity

`product_classifier.production.ProductionBackend(job_dir, admin)` dùng thư mục job local và một cấu hình quản trị đã nạp bằng `ProductionConfig.load(path)`. Một instance xử lý một job, có thể mở lại sau khi UI khởi động lại. Worker dùng C04, vận chuyển và trạng thái Kaggle dùng C03. UI không nhận credential, quyền dữ liệu hay thông tin GPU từ form nhân viên.

| API | Kết quả |
|---|---|
| `prepare_rows(rows)` | Kiểm tra sáu trường chuỗi theo schema A03, giữ thứ tự và giá trị. Tạo snapshot bất biến ở `PREPARED`. |
| `prepare_file(path)` | Đọc CSV/XLSX bằng A03, rồi gọi cùng luồng chuẩn bị. |
| `submit(*, max_rows=None)` | Gửi private attempt đầu tiên nếu admin có phê duyệt thực tế. `max_rows` dùng cho smoke test hoặc giới hạn lượt. |
| `status()` và `poll()` | `status` đọc local. `poll` hỏi Kaggle một lần. UI đặt nhịp 30–60 giây. |
| `fetch_results()` | Tải và kiểm tra ZIP của attempt, rồi trả snapshot cập nhật. Chỉ công bố `PARTIAL`/`COMPLETED` sau xác minh. |
| `resume(*, max_rows=None)` | Gửi attempt mới từ checkpoint `PARTIAL` đã xác minh, chỉ xử lý index chưa commit. Sau `FAILED` hoặc `CANCELLED`, dùng lại checkpoint đã xác minh gần nhất nếu có. |
| `results()` | Các dòng đã xác minh, theo index gốc. |
| `export(output_dir, *, allow_partial=False)` | A03 xuất Personalized, Fixed, Failed và Combined CSV/XLSX. Chọn rõ `allow_partial=True` để xuất dở. |

Snapshot giữ hợp đồng C03 với `scope="classification_v2"`. `OUTPUT_READY` nghĩa là Kaggle đã có output, cần gọi `fetch_results`. `UNKNOWN` là kết quả poll không xác định, có `last_known_state`. `PARTIAL` có checkpoint tải được. `COMPLETED` bảo toàn đủ index. `result` chứa `processed`, `pending`, `counts` (`PER/FIX/failed`) và đường dẫn ZIP local. Tiến độ theo dòng là số đã xác minh từ artifact, không có stream theo dòng trong lần chạy Kaggle đang mở.

`results()` trả schema A03 gồm `row_index`, `status=completed|failed`, `classification=PER|FIX|null`, `needs_review`, `confidence`, `reason`, `source_used` và `errors`. UI có thể ghép sáu trường local qua index. ZIP chứa `summary.json`, `rows.json` và `checkpoint.sqlite3`. SQLite được backup sau khi writer dừng, có checksum và ràng buộc chung với input, attempt, cấu hình và dữ liệu đã commit trước đó.

Admin cấu hình một lần các trường `kaggle_owner`, `written_approval`, `provider_permitted`, `data_approval`, `media_hosts` và tùy chọn `qwen_devices` (ví dụ `[0]` hoặc `[0,1]`), `max_seconds`. Tài liệu phê duyệt phải bao phủ cả row, URL, checkpoint và kết quả trong private kernel. App chỉ kiểm sự hiện diện và phạm vi cấu hình. Quyền thật do đơn vị quản trị xác nhận. Media URL phải dùng HTTPS với host đã duyệt, kể cả redirect. Credential vẫn do CLI quản lý bên ngoài. Sau hard kill có thể thiếu artifact. C05 chỉ khôi phục được phần đã xác minh ở lượt trước và không tự gửi lại.
