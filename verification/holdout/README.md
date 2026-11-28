# H01 · Holdout độc lập 200 sản phẩm

Quy trình khóa nhãn tham chiếu AI và chạy cohort H02 đã đóng băng nằm trong [runbook H03](H03_RUNBOOK.md).

Chỉ bắt đầu sau khi PO duyệt lấy mẫu và admin duyệt quyền đọc media. H01 không tải media. Giữ cohort, media, workbook, phân xử và checkpoint trong vùng private. Stage đánh giá chỉ dùng V2 và Candidate B `v2.1-b-1`.

## 1. Chuẩn bị index và lấy mẫu

Chạy PowerShell 7 từ repo root. Cần Python với Pillow, PyMuPDF và openpyxl như C08. Thư mục `legacy/private` cần CSV gốc và ba CSV V1 final. Chuẩn bị cache C08 đã đóng băng và index product ID từ nguồn quản trị nếu có. Định dạng index ID là JSON `{"<original_row_index>":["<provider-scoped-id>"]}`. Không suy ra ID từ title hay các biến thể size. Bỏ tham số `--product-index` khi nguồn không có định danh đó, và ghi giới hạn này vào biên bản PO.

```powershell
$env:PYTHONPATH = 'src'
$c08 = 'runtime/c08-po-final'
$h = 'runtime/h01-private'
$media = 'C:/private/holdout-media'
$index = 'C:/private/h01-fingerprint-index.json'
$po = 'REPLACE_WITH_ACTUAL_PO_SAMPLING_REFERENCE'
python -X utf8 -m verification.holdout.prepare --work $h index --cohort "$c08/cohort.json" --media "$c08/media-gpu.json" --media-dir 'C:/private/c08-media' --out $index
# Thêm --product-index 'C:/private/h01-product-ids.json' ở lệnh trên nếu có.
python -X utf8 -m verification.holdout.prepare --work $h sample --source-dir 'legacy/private' --development "$c08/cohort.json" --selection 'runtime/c10/b2-vs-b-v2.json' --index $index --po-reference $po --seed 20261127
python -X utf8 -m verification.holdout.prepare --work $h inventory
(Get-FileHash "$h/cohort.json" -Algorithm SHA256).Hash.ToLowerInvariant()
```

Index có thể bao gồm fingerprint của cả khung nguồn. Mỗi key là row index gốc dạng chuỗi. Mỗi record có các mảng `product_ids`, `byte_hashes`, `pixel_hashes`. Dùng `--prior-index` với lệnh `index` và chọn output mới để gộp fingerprint sẵn có từ archive nội bộ đã được duyệt trước khi lấy mẫu. Tạo `holdout-media-scope.json` theo schema freeze C08, với hash cohort thật, mã quyền thật, danh sách/phạm vi media hợp lệ và ngoại lệ. Đặt các file đã duyệt theo ID trong `inventory.json`, dùng file overrides nếu tên khác.

## 2. Freeze và gán nhãn

```powershell
python -X utf8 -m verification.holdout.prepare --work $h freeze-media --scope 'C:/private/holdout-media-scope.json' --media-dir $media
python -X utf8 -m verification.holdout.prepare --work $h blind --development "$c08/cohort.json" --dev-media "$c08/media-gpu.json" --dev-media-dir 'C:/private/c08-media' --media-dir $media
```

Nếu có trùng với tập phát triển hoặc giữa các dòng mẫu, dừng trước gán nhãn. Bổ sung fingerprint vào index của toàn khung đủ điều kiện, dựng lại khung và chạy lại seed vào thư mục mới. Quy trình không thay riêng một hàng bằng reserve cũ. Nếu chỉ có thông tin cập nhật của các dòng đã rút, chưa đủ căn cứ để chốt trọng số cho một frame đã thay đổi. Giữ trường hợp thiếu media trong mẫu chính. Xem [protocol thống kê](../../docs/engineering/H01_PROTOCOL.md).

Gửi mỗi annotator thư mục riêng chỉ chứa workbook của họ và thư mục `images` cùng cấp. Workbook hiện tên sản phẩm, loại, size và link PNG đã decode từ byte đóng băng. Hai thứ tự hàng khác nhau. Preview dùng nền trung tính khi cần để giữ chữ mực sáng trên ảnh trong suốt. Rà lại mọi thông tin ngữ cảnh theo quyền nội bộ trước khi chia sẻ. Thu file hoàn tất về đúng tên. Người phân xử nhận riêng `adjudication.xlsx` và ảnh liên quan, điền label và lý do cho mọi dòng bất đồng.

```powershell
python -X utf8 -m verification.holdout.prepare --work $h disagreements
# Điền adjudication.xlsx trước bước kế tiếp. Nếu không có bất đồng, workbook chỉ có tiêu đề.
python -X utf8 -m verification.holdout.prepare --work $h adjudicate --adjudicator 'REPLACE_WITH_ACTUAL_ADJUDICATOR_ID'
python -X utf8 -m verification.holdout.prepare --work $h lock
```

## 3. Hai lượt GPU sau khi được duyệt

Dùng approval C08 theo đúng hash cohort, media và thêm `holdout_lock_sha256` bằng SHA-256 của `lock.json`. Chỉ điền phê duyệt thật. Package chứa mã, mapping, input và media được duyệt. Nhãn, trọng số, protocol và workbook ở local.

```powershell
$bundle = "$h/gpu-bundle"
$manifest = "$bundle/bundle.json"
python -X utf8 -m verification.holdout.prepare --work $h pack --approval 'C:/private/holdout-kaggle-approval.json' --media-dir $media --out $bundle
if ($LASTEXITCODE -ne 0) { throw 'H01 pack failed' }
tar.exe -cf "$h/h01-bundle.tar" -C $bundle .
if ($LASTEXITCODE -ne 0) { throw 'H01 archive failed' }
python -X utf8 -m verification.c08.attempt_ledger --bundle $manifest reserve v2 --max-rows 200
python -X utf8 -m verification.c08.attempt_ledger --bundle $manifest reserve v2-B --max-rows 200
```

Gắn cùng archive lên một dataset private và chạy riêng từng ticket với **cell Kaggle C09**. Dùng cùng môi trường T4 đã pin, cùng snapshot, một chunk cho mỗi arm, `resume_dir = None`. Không dùng cell C10 vì cell đó chỉ chạy B2. [Cell TAR/thư mục và live progress](../c09/README.md).

Tải hai thư mục output xuống `$h/v2-output` và `$h/b-output`. Điền SHA-256 từ stdout của từng lượt.

```powershell
$v2AttemptSha = 'PASTE_V2_ATTEMPT_SHA256'
$bAttemptSha = 'PASTE_B_ATTEMPT_SHA256'
$v2Sha = 'PASTE_V2_PREDICTIONS_SHA256'
$bSha = 'PASTE_B_PREDICTIONS_SHA256'
python -X utf8 -m verification.c08.attempt_ledger --bundle $manifest accept v2 --output "$h/v2-output" --sha256 $v2AttemptSha
python -X utf8 -m verification.c08.attempt_ledger --bundle $manifest accept v2-B --output "$h/b-output" --sha256 $bAttemptSha
python -X utf8 -m verification.holdout.evaluate --work $h --bundle $manifest --v2 "$h/v2-output/predictions.json" --v2-sha256 $v2Sha --b "$h/b-output/predictions.json" --b-sha256 $bSha --out "$h/report.json"
```

Giữ report riêng để PO review. Kết quả holdout chỉ dùng để đánh giá hai policy đã khóa.
