# H02 · Hoàn tất media sau khi phát hiện trùng C08

Index đã khóa của H01 chứa 600 dòng phát triển và không có byte hash hoặc pixel hash cho bất kỳ đại diện nào trong 3.601 dòng thuộc khung canonical. Cache holdout 76 tệp chỉ bao phủ phần mẫu đã kiểm, và không tìm thấy archive local đã duyệt có đủ fingerprint cho toàn khung. Dựng lại toàn bộ cần thu thập media quy mô lớn.

Theo chỉ đạo PO trước gán nhãn, H02 giữ nguyên mẫu 200 dòng, seed, tầng, xác suất chọn và trọng số. Không dùng reserve thay lẻ và không loại dòng có media khó. Bản protocol gốc giữ nguyên. Amendment và các đầu ra private nằm trong thư mục holdout. Scope và xác nhận PO hiện có tiếp tục áp dụng.

## Quy tắc khóa trước gán nhãn

| Nhóm | Quy tắc |
| --- | --- |
| Toàn mẫu vận hành | Giữ nguyên 200 dòng, gồm cả overlap, trùng nội bộ, thiếu ảnh và không có nhãn người. Coverage tính trên tất cả dòng submit. |
| Overlap xác nhận | Có ít nhất một tham chiếu trùng byte hoặc pixel chính xác với C08. Báo riêng dù còn tham chiếu khác bị thiếu. |
| Thiếu media để xác minh | Không có match đã thấy, nhưng thiếu ít nhất một tham chiếu hoặc không có tham chiếu nào. Vẫn có thể gán nhãn nếu ảnh còn lại đủ để đọc theo workflow. |
| Không phát hiện overlap | Mọi tham chiếu đều kiểm được và không thấy byte/pixel trùng C08. |
| Tập con đã sàng | Nhóm không phát hiện overlap, đồng thời không thuộc nhóm trùng giữa sản phẩm holdout. Nhóm trùng nội bộ vẫn có số liệu riêng và vẫn ở toàn mẫu. |

Pixel là hash chính xác sau EXIF, nền trắng và resize V1, gồm các trang PDF trong giới hạn decode hiện hành. Kết quả chỉ bao phủ media khả dụng và số trang có thể kiểm theo loader, không xác minh near-duplicates hoặc ảnh chưa có byte. Nhãn mù không hiển thị nhóm, dự đoán, tầng hay trọng số.

## Cách đọc evaluator

- Toàn mẫu dùng trọng số gốc, báo quality conditional trên nhãn biết và dự đoán hợp lệ, all-cohort quality trên mọi nhãn biết, và coverage toàn bộ. Dòng không nhãn vẫn đi vào coverage và báo cận do thiếu nhãn. CI phân tầng của phân tích vận hành phản ánh quy trình đo với mức nhiễm và độ sẵn media đã quan sát. Diễn giải chung phải giữ giới hạn này.
- Tập con đã sàng và mỗi nhóm leakage chỉ báo thống kê mô tả. Báo số dòng, tổng trọng số gốc và các mẫu số nhóm. Mọi xác suất chọn giữ từ thiết kế ban đầu. Trọng số nhóm không quy đổi thành tổng 3.601. Media sẵn có và exact-match chỉ tạo nhóm quan sát được. Chưa đủ căn cứ ước lượng một miền quần thể sạch hoặc tuyên bố độc lập thống kê. Không tính CI thiết kế cho nhóm mô tả.

## Lệnh hoàn tất trước gán nhãn

```powershell
$env:PYTHONPATH = 'src'
$h = 'runtime/h01-private-final'
$c08 = 'runtime/c08-po-final'
$sha = '8f8d92a1ffa8358ec8278bc6fa752b3efdc0a731f13727087fa9a3d2b68d9892'
$media = 'C:/private/holdout-media'

python -X utf8 -m verification.holdout.acquire --work $h --cohort-sha256 $sha collect --scope "$h/h02-media-scope.json" --media-dir $media --fetch-missing
if ($LASTEXITCODE -ne 0) { throw 'H02 acquisition failed' }
python -X utf8 -m verification.holdout.amendment --work $h --development "$c08/cohort.json" --dev-media "$c08/media-gpu.json" --dev-media-dir 'C:/private/c08-media' --media-dir $media --fingerprint-index 'C:/private/h01-fingerprint-index.json'
if ($LASTEXITCODE -ne 0) { throw 'H02 amended blind preparation failed' }
```

Amendment local phải có trước khi chạy. CLI kiểm file cohort/protocol giữ nguyên, xác minh snapshot và index C08, ghi phân nhóm, rồi khóa hash trước khi tạo preview. `h02-prelabel-freeze.json` sẽ được bao gồm trong lock nhãn H01 sau này. Chế độ `prepare blind` gốc vẫn dừng khi trùng và không dùng cho thư mục có amendment.

Mỗi ZIP mù chứa một workbook và thư mục ảnh của workbook đó. Chỉ chuyển đúng ZIP tương ứng cho từng annotator. Giữ manifest, phân nhóm và các file nội bộ khác trong thư mục private. Dừng trước khi thu nhãn.

## Kết quả thực hiện 2026-11-28

- 343 ID có kết quả cuối. 293 khả dụng gồm 76 cache khớp SHA-256 cũ và 217 file mới. 50 mục còn lại gồm 18 quá cỡ, 10 bị từ chối truy cập, 10 không được phép tải (2 HTTP thiếu cache và 8 HTTPS), 10 không tìm thấy, 1 timeout và 1 lỗi tải khác.
- 149 sản phẩm sàng lọc, 48 thiếu media để xác minh và 3 trùng C08. Có 9 match pixel và 5 match byte theo tham chiếu sản phẩm. Không phát hiện trùng giữa sản phẩm holdout. Khi tạo preview, 167 sản phẩm có ảnh, 33 không có ảnh. Cả hai workbook có 200 ID, 203 ảnh nhúng, link tương đối đã kiểm hash, dropdown đúng schema và nhãn trống. Thứ tự A/B khác nhau, ZIP qua kiểm CRC.
- SHA-256 amendment `8a04e7c469ebb7a336b1e944acd9024b7e108d2badbe1b8d7f742fb20e1adc59`, media `fef45644df16a3f74c56f9abf8a7436d5bba04ae419aa46446694997e4b9421b`, leakage `3475227ff9ee1fd6dc79a51b79ade2e0af8706827c16d10f909271be99a2b8ea`, khóa trước nhãn `3a9d70c83d3971ae8e21c0498e254518f9db169209cc4eeebd96b99a17dcdad5`.
- Regression `python -X utf8 -m pytest -q tests/fixture_checks tests/parity tests/io -ra --tb=short` đạt **213 ca, 0 lỗi, 0 bỏ qua** trong 42,64 giây. Kiểm fixture xác minh đường H01 strict, đường amendment, chống đổi hash sau freeze, nhóm trùng và mẫu số mô tả, import nhãn, cache và kiểm transport hiện hành.
