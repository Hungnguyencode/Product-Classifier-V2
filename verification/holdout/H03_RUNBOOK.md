# H03 · Khóa nhãn tham chiếu và chạy hai arm holdout

## Xác minh khóa trên Windows

Chạy từ thư mục gốc repo. H03 dùng hai workbook đã điền trong thư mục private. Hai bản sao cùng một nguồn nhãn AI, nên kiểm theo Holdout_ID và không chạy lệnh tính độ đồng thuận. Nếu PO đã thực sự rà soát hoặc chấp nhận toàn bộ bộ nhãn **trước khi khóa**, thêm `--po-review-reference` cùng tham chiếu tới hồ sơ review thật vào lệnh `reference-labels`.

```powershell
$ErrorActionPreference = 'Stop'
$env:PYTHONPATH = "$PWD/src"
$h = 'runtime/h01-private-final'
$media = 'C:/private/holdout-media'
# Chỉ dùng lệnh reference-labels khi chưa có lock.json.
if (!(Test-Path "$h/lock.json")) {
    python -X utf8 -m verification.holdout.prepare --work $h reference-labels
    if ($LASTEXITCODE) { throw 'Reference validation failed' }
}
python -X utf8 -m verification.holdout.prepare --work $h lock
if ($LASTEXITCODE) { throw 'Lock verification failed' }
```

## Đóng gói và đặt hai lượt

Chỉ chạy khối sau khi hồ sơ provider và dữ liệu thực sự cho phép chạy holdout trên Kaggle. Hồ sơ private `C:/private/holdout-kaggle-approval.json` cần `version: 1`, `provider: "kaggle"`, `provider_permitted: true`, các hash `cohort_sha256`, `media_sha256`, `holdout_lock_sha256` của ba tệp tương ứng, hai tham chiếu thật `run_approval_ref` và `data_approval_ref`, và danh sách `transfer: ["rows", "media", "checkpoints", "predictions"]`. Quyền tải media về máy đã ghi nhận trong H02. Bundle `h03-local-stage` chỉ dùng xác minh ngoại tuyến và bị ledger lẫn worker từ chối.

```powershell
$bundle = "$h/h03-gpu-bundle"
$manifest = "$bundle/bundle.json"
$archive = "$h/h03-gpu-bundle.tar"
python -X utf8 -m verification.holdout.prepare --work $h pack --approval 'C:/private/holdout-kaggle-approval.json' --media-dir $media --out $bundle
if ($LASTEXITCODE) { throw 'Kaggle pack failed' }
tar.exe -cf $archive -C $bundle .
if ($LASTEXITCODE) { throw 'TAR failed' }
python -X utf8 -c "import sys,tempfile; from pathlib import Path; from hashlib import sha256; from verification.c09.kaggle_bootstrap import stage_and_verify; a,m = map(Path,sys.argv[1:]); t = tempfile.TemporaryDirectory(); print(stage_and_verify(a,Path(t.name),sha256(m.read_bytes()).hexdigest())); t.cleanup()" $archive $manifest
if ($LASTEXITCODE) { throw 'TAR verification failed' }
Get-FileHash $manifest,$archive
foreach ($arm in @('v2','v2-B')) {
    $ticket = python -X utf8 -m verification.c08.attempt_ledger --bundle $manifest reserve $arm --max-rows 200
    if ($LASTEXITCODE) { throw "Ticket failed for $arm" }
    $ticket | Set-Content -Encoding utf8NoBOM "$h/h03-ticket-$arm.json"
}
```

## Kaggle và tải kết quả

1. Gắn **chỉ TAR đã được phép** vào dataset private. Dùng hai notebook private riêng có cùng môi trường T4 và một GPU logic `cuda:0`. Worker cài các gói đã pin, giữ PyTorch CUDA của image và yêu cầu PyTorch ≥ 2.6. Môi trường cần truy cập được các gói và trọng số công khai đã pin từ Hugging Face và ModelScope. Hai arm phải khớp môi trường được worker ghi nhận.
2. Dán nguyên [cell C09 kiểm tra TAR và chạy worker](../c09/README.md) vào mỗi notebook. Điền đường dẫn mount vào `mounted`. Điền nội dung ticket `h03-ticket-v2.json` cho baseline hoặc `h03-ticket-v2-B.json` cho Candidate B `v2.1-b-1`. Giữ `resume_dir = None`. Cell kiểm tra manifest, thành phần và blob trước khi chạy, hiển thị tiến độ thực của worker trên stderr và in SHA-256 kết quả. Mỗi arm chạy đủ 200 dòng trong một lượt.
3. Sau khi worker báo `COMPLETED`, chạy cell dưới đây trong từng notebook. Tải ZIP từ phần Output và giải nén vào `runtime/h01-private-final/v2-output` hoặc `runtime/h01-private-final/b-output`. Giữ lại SHA-256 từ stdout của worker để đối chiếu độc lập.

```python
from shutil import make_archive
from IPython.display import FileLink, display

archive_path = make_archive(str(out_dir), "zip", root_dir=out_dir)
display(FileLink(Path(archive_path).name))
```

## Chấp nhận kết quả và đánh giá cục bộ

```powershell
$v2Attempt = Read-Host 'V2 attempt_sha256 tu stdout'
$bAttempt = Read-Host 'B attempt_sha256 tu stdout'
$v2Pred = Read-Host 'V2 predictions_sha256 tu stdout'
$bPred = Read-Host 'B predictions_sha256 tu stdout'
python -X utf8 -m verification.c08.attempt_ledger --bundle $manifest accept v2 --output "$h/v2-output" --sha256 $v2Attempt
if ($LASTEXITCODE) { throw 'V2 receipt rejected' }
python -X utf8 -m verification.c08.attempt_ledger --bundle $manifest accept v2-B --output "$h/b-output" --sha256 $bAttempt
if ($LASTEXITCODE) { throw 'B receipt rejected' }
python -X utf8 -m verification.holdout.evaluate --work $h --bundle $manifest --v2 "$h/v2-output/predictions.json" --v2-sha256 $v2Pred --b "$h/b-output/predictions.json" --b-sha256 $bPred --out "$h/h03-report.json"
if ($LASTEXITCODE) { throw 'Evaluation failed' }
```

Coverage, lỗi kỹ thuật và thời gian dùng đủ 200 dòng. Accuracy có điều kiện dùng các dòng có nhãn hợp lệ và có dự đoán. Accuracy all-cohort trên nhãn đã biết tính lỗi kỹ thuật vào mẫu số. Khoảng biên missing-label bổ sung các kịch bản cho nhãn chưa biết trên toàn mẫu. Báo cáo tách 149 dòng qua sàng lọc, 48 dòng chưa đủ media để xác minh và 3 dòng trùng tập phát triển. Các kết quả theo nhóm chỉ mang tính mô tả và giữ nguyên trọng số gốc. Chỉ số chất lượng đo độ khớp với nhãn tham chiếu AI và khoảng biên thiếu nhãn không đo sai số của các nhãn AI đã biết.
