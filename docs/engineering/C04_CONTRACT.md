# C04 · Hợp đồng engine cho Antigravity

`product_classifier.engine_v2.ClassificationEngine(work_dir, load_row=…, config=…)` nhận các dòng sáu trường từ `read_products(...).rows` của A03. Engine dùng index zero-based và lưu nội bộ bản sao input. `load_row(index, row)` là adapter media do bên gọi cung cấp, trả `{"artworks": [{"image": rgb_image, "source": "design"|"thumbnail", …}], "errors": [...]}`. Có thể dùng `MediaLoader.load_row` hoặc adapter snapshot. IO, phân quyền provider và giao diện người dùng nằm ở tầng gọi.

| Phương thức | Dữ liệu trả về |
|---|---|
| `start(rows, *, max_rows=None)` | `job_id` ngay sau khi lưu input và bắt đầu worker local. Budget tùy chọn giới hạn số dòng mới của lượt. |
| `status(job_id)` | `job_id`, `state`, `row_count`, `processed`, `pending`, `counts` với `PER/FIX/failed`, `devices`, `setup_seconds`, `elapsed_seconds` và mã lỗi job nếu có. Số dòng lấy từ checkpoint đã commit. |
| `results(job_id)` | Danh sách kết quả đã commit, theo `row_index`. Có thể đọc trong lúc chạy. Khi xuất partial qua A03 cần truyền `allow_partial=True`. |
| `resume(job_id, *, max_rows=None)` | `job_id` cũ. Chỉ xử lý index chưa commit. Dữ liệu và fingerprint phiên bản phải khớp. |

Trạng thái job gồm `STARTING`, `RUNNING`, `INTERRUPTED`, `COMPLETED`, `FAILED`. `INTERRUPTED` bao gồm hết budget hoặc tiến trình giữ checkpoint đã dừng. `FAILED` ở cấp job cho thấy lượt không hoàn tất do lỗi hạ tầng. Một job hoàn tất có thể chứa dòng failed kỹ thuật.

Mỗi job có một writer và một file SQLite trong thư mục local. Có thể mở lại với cùng cấu hình sau khi tiến trình kết thúc. Bên gọi nên cung cấp `EngineConfig.media_revision` bằng hash của snapshot media. Nếu dùng adapter đọc URL có thể thay đổi, bên gọi cần kiểm chứng tính bất biến của media giữa các lượt. Bên gọi điều phối tối đa một job hoạt động trên cùng tập GPU.

Kết quả dùng `row_index`, `status=completed|failed`, `classification=PER|FIX|null`, `needs_review`, `confidence`, `reason`, `source_used`, `errors`. `reason` và `errors` chỉ trả mã, không chứa tên OCR, URL hay raw model output. Export ghép lại với input local bằng index. Review giữ nguyên nhãn model khi bằng chứng hợp lệ còn mơ hồ. Dòng không có suy luận hợp lệ mang trạng thái failed và nhãn null.

Đây là interface engine local, bên chạy có trách nhiệm quyết định môi trường thực thi và cấu hình GPU. C03 giữ contract remote hiện tại. C04 không sửa module IO/UI của A03.
