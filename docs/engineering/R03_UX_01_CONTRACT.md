# R03-UX-01 — Hợp đồng API cho Antigravity

Giao diện có thể gọi các API localhost hiện có để triển khai bộ chọn sheet, cột và khoảng dòng. G5-A đã được ghi nhận riêng tại `R03_G5A_ACCEPTED.md`.

| Bước | API | Dữ liệu |
| --- | --- | --- |
| Khảo sát | `POST /api/input/inspect` | `{filename, content_b64, sheet?}`. Trả về `format`, `worksheets`, `sheet`, `headers`, `mapping`, `last_data_row`, `nonblank_rows`. XLSX mặc định dùng sheet đang hoạt động. CSV trả `worksheets: []`, `sheet: null`. |
| Xác thực | `POST /api/validate` | `{filename, content_b64, selection: {sheet?, mapping?, start_row?, end_row?}}`. Dùng `selection: {}` để chọn toàn bộ bảng với ánh xạ tự động. Trả `job_id` của lần nhập, `row_count`, tối đa 5 `preview_rows` và `selection` đã chuẩn hóa. |
| Chạy | `POST /api/engine/start` | `{upload_job_id, max_rows?, auto_resume?}`. Gửi ID lần nhập đã xác thực. `max_rows` là giới hạn xử lý của lượt chạy. |
| Trạng thái | `GET /api/engine/job/{job_id}` | Dùng ID job engine mà Start trả về. Job có lựa chọn trả kèm `selection`, kể cả sau phục hồi. |
| Tiếp tục | `POST /api/engine/resume/{job_id}` | `{max_rows?, auto_resume?}`. Gửi lựa chọn mới sẽ nhận HTTP 400. |
| Chi tiết | `GET /api/engine/results/{job_id}` | `{selection, results}` từ kết quả đã xác minh ở trạng thái `INTERRUPTED` hoặc `COMPLETED`. HTTP 404 cho job chưa biết, HTTP 409 khi kết quả chưa có hoặc đọc xác minh thất bại. |
| Xuất | `GET /api/export/v2_engine/{job_id}/{key}` | Năm khóa hiện có `personalized_csv`, `fixed_csv`, `failed_csv`, `combined_csv`, `combined_xlsx`. |

## Quy tắc chọn nguồn

- Hiển thị số dòng từ 1, bỏ dòng tiêu đề, tính cả hai cận. Với XLSX, dòng dữ liệu 1 là dòng 2 trong sheet. Với CSV, một bản ghi có ô chứa xuống dòng vẫn tính là một dòng dữ liệu. Dòng trống xen giữa giữ vị trí nguồn và không tạo sản phẩm. `last_data_row` là vị trí bản ghi có dữ liệu cuối cùng. Mặc định `start_row = 1`, `end_row = last_data_row`. Bảng có tiêu đề ở dòng đầu.
- `mapping` ghi theo chiều trường C05 → tên cột nguồn chính xác sau khi bỏ khoảng trắng ở hai đầu. Ví dụ `{"title":"Tên sản phẩm","designs":"Link thiết kế","thumbnail":null}`. Khóa bỏ qua dùng gợi ý tự động. `null` bỏ cột tương ứng. Dùng các khóa `provider`, `title`, `product_type`, `size`, `designs`, `thumbnail`. Bốn trường đầu và ít nhất một trong hai cột media phải được ánh xạ tới các cột khác nhau. Một cột media bị bỏ sẽ truyền chuỗi rỗng cho C05. Dòng thiếu cả hai giá trị media vẫn được giữ để C05 xử lý trạng thái kỹ thuật.
- Header trùng sau chuẩn hóa, ánh xạ sai, vùng ngoài bảng hoặc vùng không có bản ghi trả HTTP 400. `/api/input/inspect` trả `null` cho gợi ý thiếu hoặc mơ hồ để UI yêu cầu chọn cột. Tệp vượt giới hạn nhập trả HTTP 413.
- `selection` phản hồi gồm `version`, `source_sha256`, `sheet`, `mapping`, `start_row`, `end_row`, `source_data_rows`. Ghép preview thứ `i` với `source_data_rows[i]`. C05 đóng băng lựa chọn trong snapshot `input.json` dùng cho fingerprint và Resume. Provider nhận snapshot chuẩn hóa kèm metadata nguồn, gồm tên sheet, tên cột, tọa độ dòng và hash của tệp. Tệp Excel/CSV gốc lưu cục bộ.
- Kết quả giữ `row_index` zero-based trong job để tương thích checkpoint. Job có lựa chọn thêm `source_sheet` và `source_data_row` one-based vào kết quả API và cuối mỗi tệp xuất. CSV có `source_sheet: null` trong JSON và ô trống trong tệp xuất. Hiển thị `reason`, `confidence`, `source_used`, `needs_review`, `status`, `errors` theo bản ghi trả về. `failed` là trạng thái kỹ thuật với `classification` rỗng trong export. Design nhiều artwork, thứ tự ưu tiên Design và Thumbnail fallback tiếp tục do engine hiện có xử lý.
- Client cũ có thể bỏ `selection` trong `/api/validate`. Job lịch sử tiếp tục dùng snapshot và cấu trúc export cũ. Đổi lựa chọn cần xác thực đầu vào mới và tạo job mới.
