# C03 · Hợp đồng backend cho Antigravity

`product_classifier.remote.KaggleBackend(job_dir)` phục vụ một job với một tiến trình ghi local. Bên gọi có thể dùng Python API hoặc CLI tương ứng.

| Thao tác | Hợp đồng |
|---|---|
| `prepare_synthetic(job_dir, owner)` | Tạo job với 24 dòng synthetic đóng băng. Trả snapshot local `PREPARED`. Cần checkout có kit G1b. |
| `prepare_verification(job_dir, owner, dataset, manifest_path, snapshot_sha256, row_count, data_approval)` | Tạo job đối chiếu G1b dùng dataset riêng tư đã có trên Kaggle. `manifest_path` tương đối bên trong dataset, 20–30 dòng. Metadata local chỉ chứa tham chiếu và SHA-256. |
| `submit(approval, provider_permitted, max_rows=None, max_seconds=1800)` | Gửi private kernel mới cho mỗi attempt. Yêu cầu phê duyệt chạy và xác nhận quyền provider. Trả snapshot gồm attempt và remote ref. Với job synthetic, budget row áp dụng cho số dòng mới và budget thời gian bắt đầu sau khi nạp model. Job verification chạy hai lượt đầy đủ trong timeout của provider. |
| `poll()` | Một lần đọc trạng thái Kaggle. UI điều khiển nhịp poll, đề xuất 30–60 giây. Lỗi truy vấn trả `state=UNKNOWN` với `last_known_state`. |
| `fetch_results()` | Tải ZIP của attempt đã kết thúc, kiểm danh tính và bảo toàn dòng, lưu artifact đã kiểm tra rồi trả snapshot. Gọi lại trả cùng kết quả local. |
| `resume(approval, provider_permitted, ...)` | Tiếp tục job synthetic từ artifact `PARTIAL` đã xác minh. Giữ job ID, snapshot và runtime. Tạo attempt mới. |
| `status()` | Snapshot local, không gọi mạng. |

Snapshot có `schema_version=1`, `job_id`, `scope` (`synthetic` hoặc `authorized_verification`), `input_sha256`, `row_count`, `state`, `attempt` (0 trước submit), `remote_ref`, `remote_version` nếu CLI cung cấp và `result` nếu attempt hiện tại đã reconcile. `result` có `processed`, `pending`, `counts` (`PER`, `FIX`, `failed`) với job synthetic và đường dẫn `archive` local. Chỉ hiển thị progress theo dòng sau khi tải được kết quả.

| Trạng thái | Ý nghĩa cho UI |
|---|---|
| `PREPARED`, `SUBMITTING`, `QUEUED`, `RUNNING` | Đã chuẩn bị, đang gửi, chờ, đang chạy. `SUBMITTING` có thể còn sau lỗi mạng khi gửi. Poll cùng ref trước khi cân nhắc gửi lại. |
| `OUTPUT_READY` | Kaggle báo hoàn thành. Kết quả nghiệp vụ còn chờ download và kiểm tra. |
| `PARTIAL`, `COMPLETED` | Artifact đã xác minh. `PARTIAL` có dòng chờ và checkpoint dùng cho resume. |
| `FAILED`, `CANCELLED` | Lượt chạy thất bại hoặc bị Kaggle hủy. Chỉ tải chẩn đoán nếu provider còn cung cấp output. |
| `UNKNOWN` | Trạng thái quan sát khi poll thất bại hoặc CLI trả giá trị lạ. `last_known_state` giữ lịch sử local. |

ZIP synthetic chứa `summary.json`, `rows.json` và `checkpoint.jsonl` dành cho resume. Mỗi dòng `rows.json` dùng `row_index` zero-based, `status=completed|failed`, `classification=PER|FIX|null`, `confidence` và `needs_review`. Dùng index để nối lại sáu trường input trong snapshot local. Checkpoint dùng schema V1 nội bộ. Artifact verification có `summary.json` và `verification.json` theo kit G1b, gồm kết quả từng phía và diff. Hoàn thành việc tải và xác minh artifact không tự phê duyệt G1b hoặc G2.

C03 dùng clean stop tại ranh giới dòng và exit bình thường để provider có thể công bố output. SDK không dựa vào lệnh cancel hoặc kỳ vọng phục hồi được từ hard kill.
