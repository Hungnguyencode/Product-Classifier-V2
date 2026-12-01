# Hợp đồng kết nối Modal cho Antigravity

Các đường dẫn dưới đây dùng localhost của desktop app. UI chỉ chọn profile đã được IT cấu hình ngoài Git. Các yêu cầu POST cần `Origin` đúng origin hiện tại và `Content-Type: application/json`. Không gửi đường dẫn, token, tham chiếu phê duyệt hoặc cấu hình nhà cung cấp qua UI.

| API | Body | Hành vi |
| --- | --- | --- |
| `GET /api/modal/connection` | — | Chỉ đọc cục bộ. Trả trạng thái và các profile có thể chọn. |
| `POST /api/modal/connection/select` | `{"profile_id":"company-pilot"}` | Mở SDK client riêng, xác minh workspace ở server, phân giải app/function, Volume/Dict trong environment và kiểm scope bằng hàm CPU. Chỉ đổi kết nối sau khi toàn bộ kiểm tra đạt. |
| `POST /api/modal/connection/check` | `{}` | Xác minh lại kết nối hiện tại và kiểm profile/credential cục bộ có bị thay đổi. Có thể gọi khi job đang hoạt động. Hàm kiểm scope là CPU, có thể tính phí nhỏ vào workspace đã xác minh. |
| `POST /api/modal/connection/disconnect` | `{}` | Về Demo, bỏ SDK client và giữ lịch sử cục bộ. Bị chặn nếu còn job hoạt động hoặc UNKNOWN. |

Phản hồi 200 có `state` (`DISCONNECTED`, `CONNECTED`, `INVALID`), `profiles` (mỗi mục có `profile_id`, `expected_workspace`, `app`, `environment`, `expires_at`), `profile_id`, `binding` (`workspace`, `environment`, `app`, `app_id`, `deployment_version`, `function_id`) và `error`. Hai trường đơn `profile_id` và `binding` là `null` khi chưa kết nối. `GET /api/config` phản ánh `engine_available` và `production_authorized`. Sau đổi kết nối, đọc lại cấu hình và danh sách job. Job mới hiển thị `modal_connection`; job lịch sử thiếu binding vẫn có thể xem kết quả cục bộ. Chỉ bật Resume khi có kết nối phù hợp. Backend còn kiểm binding đầy đủ, gồm định danh storage và fingerprint scope riêng.

Lỗi trả `{"error":"CODE"}`. HTTP 400 cho `INVALID_PROFILE_CONFIG`, `UNKNOWN_PROFILE`, `MISSING_CREDENTIALS`, `INVALID_CREDENTIALS`, `AUTHENTICATION_FAILED`, `WORKSPACE_MISMATCH`, `DEPLOYMENT_UNAVAILABLE`, `DEPLOYMENT_CHANGED`, `SCOPE_MISMATCH`, `APPROVAL_EXPIRED`, `PROFILE_CHANGED`, `UNSUPPORTED_SDK_CONFIG`, `CONNECTION_CHECK_FAILED` hoặc `INVALID_CONNECTION_REQUEST`. HTTP 409 cho `JOB_ACTIVE_OR_UNKNOWN`, `DISCONNECTED` hoặc `CONNECTION_BUSY`. HTTP 403 cho yêu cầu khác origin hoặc thao tác job ngoài binding. HTTP 404 `UNAVAILABLE` nếu máy chủ chạy ở chế độ legacy không hỗ trợ quản lý kết nối.

Kết nối chỉ tồn tại trong phiên ứng dụng. Sau restart, chọn lại profile; nếu còn lượt đang chạy, chỉ có thể gắn lại binding gốc để theo dõi. Job cũ không lưu workspace được giữ ở chế độ xem kết quả offline. Lượt UNKNOWN cũ thiếu binding cần quản trị viên đối chiếu bằng quy trình vận hành gốc, không suy ra workspace từ tên app. Scope được kiểm lại trước Start/Resume, trước khi ghi claim hoặc upload. Sau lỗi kiểm scope, kết nối giữ định danh để có thể đọc trạng thái lượt hiện có, còn Start/Resume phải vượt kiểm tra mới. Không có thay đổi giao diện trong nhánh này.
