# C05 · Chạy từ file sản phẩm đến export

## Smoke test offline

```powershell
python -X utf8 -m pytest -q tests/parity/test_production_backend.py -ra
```

Hai ca CSV/XLSX tạo cùng bộ dữ liệu synthetic bốn dòng, có dòng trùng và media lỗi. Bộ thử thực thi C04 với model stub, đóng gói theo C03 với CLI giả lập, tải và kiểm tra SQLite, resume, rồi xuất CSV/XLSX qua A03. Không cần tài khoản, GPU, model hoặc kết nối Kaggle.

## Cấu hình quản trị

Lưu config JSON local bên ngoài repo và chỉ cấp quyền đọc cho ứng dụng và admin. Dùng một config cho các thao tác. Nạp lại ứng dụng khi phê duyệt hoặc cấu hình thay đổi. Mẫu bên dưới được khóa ở trạng thái chưa có quyền.

```json
{
  "kaggle_owner": "your-kaggle-owner",
  "written_approval": "",
  "provider_permitted": false,
  "data_approval": "",
  "media_hosts": ["images.example.invalid"],
  "qwen_devices": [0],
  "max_seconds": 1800
}
```

Admin xác nhận quyền thật trước khi thay các giá trị phê duyệt. Dùng mã tham chiếu không bí mật, chỉ bật `provider_permitted` sau khi đã xác nhận provider cho phép mục đích, tài khoản và phạm vi dữ liệu. Phê duyệt dữ liệu phải bao phủ private script chứa input gốc, URL, checkpoint SQLite và kết quả. Dùng credential CLI chính thức bên ngoài ứng dụng. Không đặt token hoặc mật khẩu trong config, command hay file sản phẩm. [Hướng dẫn C03 và xác thực Kaggle](../../verification/c03/README.md).

Chỉ dùng đúng hostname HTTPS đã duyệt, kể cả redirect. C05 từ chối IP không công khai và URL có userinfo. `[0,1]` chọn hai Qwen worker nếu có hai thiết bị phù hợp. Worker dùng lại lựa chọn fallback của C04 và ghi devices thực tế. C05 khóa byte input và URL, trong khi nội dung tại URL do provider quản lý. Admin cần đảm bảo URL còn hiệu lực và trỏ cùng dữ liệu giữa các lượt. Không chỉnh checkpoint để thay link hết hạn.

## Vòng đời khi đã được phép

Từ repo root với môi trường A03 có `openpyxl` và CLI Kaggle đã xác thực, chuẩn bị file bằng cùng hợp đồng nhận CSV/XLSX của A03.

```powershell
$env:PYTHONPATH = "src"
$admin = "C:/private/product-classifier-admin.json"
$job = "runtime/jobs/production-001"
python -X utf8 -m product_classifier.production --admin $admin prepare $job INPUT_FILE.xlsx
python -X utf8 -m product_classifier.production --admin $admin submit $job
python -X utf8 -m product_classifier.production --admin $admin poll $job
```

Lặp `poll` mỗi 30–60 giây. Khi thấy `OUTPUT_READY`, gọi `fetch`. Nếu trả `PARTIAL`, gọi `resume`, rồi lặp poll và fetch. Nếu provider xác nhận lượt mới FAILED/CANCELLED và đã có checkpoint từ lượt trước, `resume` có thể dùng lại checkpoint đó. Không gửi job mới khi push có kết quả mơ hồ. Poll ref đã lưu hoặc kiểm tra với provider trước.

```powershell
python -X utf8 -m product_classifier.production --admin $admin fetch $job
python -X utf8 -m product_classifier.production --admin $admin export $job runtime/jobs/production-001/exports
```

`export` mặc định đợi đủ index. Dùng `--allow-partial` nếu cần xuất phần đã xác minh. Input gốc được giữ local và khớp index trong A03. Giữ toàn bộ thư mục job, kể cả ZIP đã xác minh, cho tới khi hoàn tất. C05 giới hạn input JSON ở 8 MiB và tổng member đã giải nén của ZIP ở 32 MiB. Khả năng provider chấp nhận kích thước private script phải được xác nhận trong lượt authorized.

`max_seconds` là thời gian inference mềm sau khi model được nạp. Khi hết thời gian, worker dừng nhận dòng và đợi công việc đã bắt đầu đủ để ghi checkpoint. Timeout hoặc hard kill phía provider có thể chặn công bố artifact. Trước khi chuyển dữ liệu thật, xác minh private visibility, smoke test dữ liệu synthetic qua provider, và rà quyền lưu trữ.
