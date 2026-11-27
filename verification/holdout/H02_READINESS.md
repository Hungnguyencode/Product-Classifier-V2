# H02 · Chuẩn bị media và workbook mù

Đã xác minh cohort H01 có 200 sản phẩm, 13 tầng, tổng trọng số 3.601 và 3.401 reserve khác mẫu chính. Nội dung inventory khớp kết quả tái lập, gồm 353 tham chiếu, 343 ID và 25 host. Có 341 URL HTTPS và 2 URL HTTP. Đối chiếu metadata thấy 0 URL trùng C08, cả trước và sau chuẩn hóa. Kiểm trùng bằng byte và pixel chờ snapshot holdout.

Kế hoạch private nằm tại `runtime/h01-private-final/h02-media-plan.json`. File ghi ID, host, giao thức và vị trí tham chiếu. URL đầy đủ vẫn nằm trong cohort. Thu thập ưu tiên cache đã duyệt.

PO đã xác nhận quyền thực hiện H02 trong cuộc trao đổi hiện tại. Hồ sơ riêng `h02-po-authorization.json` gắn xác nhận với cohort và protocol đã có. Mã cũ giữ trong protocol để truy vết và không được xem là bằng chứng độc lập. Cohort, seed và trọng số giữ nguyên. Scope thực thi `h02-media-scope.json` nằm cạnh hồ sơ này ngoài Git. Scope cho phép các host HTTPS nguồn có trong cohort, không thêm host redirect ngoài danh sách đó và giữ hai URL HTTP ở chế độ cache-only.

## Phạm vi quyền và tên cache

Dùng schema C08 `version`, `cohort_sha256`, `approval_ref`, `scope_note`, `eligible` và tùy chọn `exceptions`/`file_overrides`. `sampling_confirmation.reference` khớp mã trong protocol, còn `evidence_reference` trỏ xác nhận hiện hành. Chỉ bật `--fetch-missing` khi scope thực tế cho phép. Đặt tên file cache theo STEM trong kế hoạch, ví dụ `m00001.png`. Với archive đã duyệt, dùng `file_overrides` trỏ tới tệp tương đối trong cache, sau khi xác nhận nguồn gốc đúng URL.

C08 xử lý redirect HTTPS, IP công khai, timeout, giới hạn 30 MiB, kiểm Pillow/PDF và publish nguyên tử. Manifest riêng từng ID dùng `available`, `not_authorized`, `access_denied`, `not_found` (gồm 404/410), `timeout`, `too_large`, `corrupt` (media không hợp lệ hoặc không giải mã được) và mã khác khi lỗi không thuộc các nhóm đó. Một URL báo lỗi chung không chứng minh đã hết hạn.

## Lệnh PowerShell sau khi xác nhận quyền

```powershell
$env:PYTHONPATH = 'src'
$h = 'runtime/h01-private-final'
$c08 = 'runtime/c08-po-final'
$media = 'C:/private/holdout-media'
$scope = "$h/h02-media-scope.json"
$sha = '8f8d92a1ffa8358ec8278bc6fa752b3efdc0a731f13727087fa9a3d2b68d9892'

# Có thể bỏ --fetch-missing nếu quyền chỉ bao phủ file local.
python -X utf8 -m verification.holdout.acquire --work $h --cohort-sha256 $sha collect --scope $scope --media-dir $media --fetch-missing
if ($LASTEXITCODE -ne 0) { throw 'H02 collection failed' }
Get-FileHash "$h/media.json" -Algorithm SHA256
python -X utf8 -m verification.holdout.prepare --work $h blind --development "$c08/cohort.json" --dev-media "$c08/media-gpu.json" --dev-media-dir 'C:/private/c08-media' --media-dir $media --embed-previews
if ($LASTEXITCODE -ne 0) { throw 'H02 media/leakage validation failed' }
```

Nếu thấy byte/pixel trùng C08 hoặc trong holdout, dừng trước khi tạo workbook và xử lý toàn khung theo H01. Giữ nguyên mẫu và trọng số khi media thiếu. Khi đạt, output gồm `label-A.xlsx`, `label-B.xlsx`, thư mục `images/` và `preview.json` private. Chỉ đóng gói riêng workbook của mỗi annotator cùng thư mục ảnh. Họ nhập trên sheet `Nhan`; sheet `Xem nhanh` chỉ hiện ID, nguồn ảnh và ảnh nhỏ. Link ảnh đầy đủ vẫn có trên `Nhan`. Bỏ `--embed-previews` nếu muốn workbook nhẹ hơn. Dừng sau khi chuẩn bị package.

Kiểm thử offline `python -X utf8 -m pytest -q tests/parity/test_independent_holdout.py tests/parity/test_quality_benchmark.py tests/parity/test_production_backend.py -ra --tb=short` đạt 24 ca trong 26,15 giây.
