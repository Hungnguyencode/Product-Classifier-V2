# C08 · Windows chuẩn bị, Kaggle chạy GPU

Kaggle nhận bundle riêng tư chỉ chứa source chạy, metadata sản phẩm cần cho inference, mapping và byte media đã đóng băng. Hai trường URL dùng alias offline giữ nguyên thứ tự và cơ chế fallback. Bản cohort local vẫn chứa đủ sáu trường gốc. Workbook, nhãn, trọng số và dự đoán V1 lịch sử ở máy local. Hai bộ checkpoint có thể chứa dữ liệu sản phẩm hoặc nội dung trích từ artwork, nên phạm vi duyệt phải bao phủ cả checkpoint và output. [Điều khoản Kaggle](https://www.kaggle.com/terms).

## 1. Đóng băng media trên Windows

Từ repo root trong PowerShell 7, dùng Python có `openpyxl`, Pillow và PyMuPDF theo các pin đã duyệt. Nếu thiếu cohort hoặc manifest nhãn PO, thực hiện [bước chuẩn bị C08](README.md). Các lệnh dưới đây dùng cohort đã tạo trên máy PO.

```powershell
$env:PYTHONPATH = "src"
$c08 = "runtime/c08-po-final"
$cohort = "$c08/cohort.json"
$labels = "runtime/c08-473fd29/po-labels-v1.json"
$media = "C:/private/c08-media"
$scope = "C:/private/c08-media-scope.json"
$snapshot = "$c08/media-gpu.json"
New-Item -ItemType Directory -Force $media | Out-Null
python -X utf8 -m verification.c08.benchmark media-inventory --cohort $cohort --out "$c08/media-inventory.json"
(Get-FileHash $cohort -Algorithm SHA256).Hash.ToLowerInvariant()
```

Admin lập một [JSON phạm vi media](README.md#2-đóng-băng-media-theo-phạm-vi-đã-duyệt) dựa trên quyền thật. Dùng cache có sẵn, với tên `m00001.png`, `m00002.pdf` theo inventory hoặc `file_overrides` cho các ngoại lệ đặt tên. Chỉ khi văn bản cho phép truy xuất từ nguồn, bổ sung `fetch_approval_ref` mang mã thật và `fetch_hosts` chứa chính xác hostname HTTPS được duyệt, gồm host đích nếu có redirect. Lệnh sau kiểm lại cache và lấy các URL còn thiếu đủ điều kiện. Bỏ `--fetch-missing` để chạy hoàn toàn offline. Lệnh không ghi đè file cache hỏng hoặc tự tìm nguồn thay thế.

```powershell
python -X utf8 -m verification.c08.benchmark freeze-media --cohort $cohort --scope $scope --media-dir $media --fetch-missing --out $snapshot
(Get-FileHash $snapshot -Algorithm SHA256).Hash.ToLowerInvariant()
```

Mỗi URL đã trim map tới một ID, nên các tham chiếu lặp dùng chung kết quả truy xuất. Asset ngoài scope bị loại. File thiếu, hỏng, trùng tên hoặc không đọc được có mã riêng. Lỗi dùng HTTPS mà transport không phân loại chi tiết được ghi `download_failed`. 16 tham chiếu HTTP trong cohort cần byte cache có nguồn gốc được xác minh hoặc được tính thiếu. Giữ nguyên URL gốc trong cohort. Đối chiếu các lý do trước khi chạy để hiểu coverage. Hai engine dùng chung snapshot.

```powershell
$frozen = Get-Content $snapshot -Raw | ConvertFrom-Json -AsHashtable
$frozen.entries.Values | Group-Object { if ($_.status -eq "available") { "available" } else { $_.reason } } | Select-Object Name, Count
```

## 2. Tạo bundle local sau khi có quyền Kaggle

Admin tạo `C:/private/c08-kaggle-approval.json`. Dùng đúng SHA-256 của cohort và snapshot vừa kiểm tra. Điền mã phê duyệt thực tế và chỉ đổi cờ khi đã xác nhận provider cho phép mục đích, tài khoản, loại dữ liệu, chế độ private và lưu checkpoint/output.

```json
{
  "version": 1,
  "provider": "kaggle",
  "provider_permitted": false,
  "run_approval_ref": "",
  "data_approval_ref": "",
  "cohort_sha256": "",
  "media_sha256": "",
  "transfer": ["rows", "media", "checkpoints", "predictions"]
}
```

```powershell
$bundle = "$c08/kaggle-bundle"
$approval = "C:/private/c08-kaggle-approval.json"
python -X utf8 -m verification.c08.gpu_bundle --cohort $cohort --media $snapshot --media-dir $media --approval $approval --out $bundle
if ($LASTEXITCODE -ne 0) { throw "C08 pack failed" }
$dataset = "$c08/kaggle-dataset"
New-Item -ItemType Directory $dataset -ErrorAction Stop | Out-Null
tar.exe -cf "$dataset/c08-bundle.tar" -C $bundle .
if ($LASTEXITCODE -ne 0) { throw "C08 archive failed" }
```

Lưu `bundle_sha256` in ra từ lệnh pack. Kích thước báo bởi `bundle_bytes` là kích thước gói đã dedup theo nội dung. Pack từ chối snapshot có 0 media khả dụng. Hai lệnh trên chỉ ghi file local. Sau khi quyền được xác nhận, PO có thể tạo một Kaggle Dataset **private** từ duy nhất `c08-bundle.tar`, rồi gắn đúng phiên bản vào notebook private. Credential quản lý ngoài repo. Xác nhận private trước khi chạy. [Kaggle datasets](https://github.com/Kaggle/kaggle-cli/blob/main/docs/datasets.md).

## 3. Chạy hai arm Kaggle độc lập

Dùng hai lượt chạy riêng trên cùng loại GPU T4 và cùng runtime. Bật Internet để C05 lấy package và trọng số công khai đã pin. Worker chỉ dùng Qwen trên CUDA 0, các helper trên CPU. Dán cell sau vào notebook private. Điền `mounted` theo đường dẫn Kaggle hiển thị và thay `digest` bằng SHA đã lưu. Chạy một lượt với `arm = "v1"`, rồi một lượt riêng với `arm = "v2"`.

```python
import hashlib
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

mounted = Path("/kaggle/input/REPLACE_WITH_PRIVATE_MOUNT/c08-bundle.tar")
digest = "REPLACE_WITH_LOCAL_BUNDLE_SHA256"
arm = "v1"
attempt_name = f"c08-{arm}-a1"
max_rows = 600
resume_dir = None
resume_sha256 = None

with tempfile.TemporaryDirectory(prefix="c08-input-") as temporary:
    root = Path(temporary)
    with tarfile.open(mounted) as archive:
        archive.extractall(root, filter="data")
    manifest = (root / "bundle.json").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != digest:
        raise ValueError("C08 bundle manifest SHA-256 mismatch")
    for name, expected in json.loads(manifest)["files"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("C08 bundle member mismatch")
    command = [sys.executable, str(root / "run.py"), "--bundle", str(root), "--bundle-sha256", digest,
               "--engine", arm, "--max-rows", str(max_rows), "--out", f"/kaggle/working/{attempt_name}"]
    if resume_dir:
        command += ["--resume-dir", str(resume_dir), "--resume-sha256", resume_sha256]
    subprocess.run(command, check=True)
```

Để chia quota hoặc thời gian, đặt `max_rows = 150` cho từng lượt. Khi báo `PARTIAL`, lưu output private và SHA `attempt_sha256` in ra. Gắn output private của lượt đó vào phiên mới, đặt `resume_dir` tới thư mục chứa `attempt.json` cùng checkpoint, `resume_sha256` bằng SHA lượt trước và đổi `attempt_name` thành tên mới. Giữ bundle và arm cũ. Lặp đến `COMPLETED`. V1 resume từ JSONL và khôi phục cache gốc theo checkpoint. V2 dùng SQLite và cache trong bộ nhớ khởi động lại mỗi lượt. Kết quả được công bố khi lượt dừng sạch. Hard kill trước thời điểm công bố cần chạy lại phần sau checkpoint đã lưu.

## 4. Tải prediction hoàn tất và chấm local

Tải `predictions.json` từ mỗi arm hoàn tất. Lưu lần lượt vào `$c08/v1-gpu.json` và `$c08/v2-gpu.json`. Đối chiếu SHA-256 của mỗi file với `predictions_sha256` do lượt tương ứng in ra. Giữ cả bundle local, checkpoint và output trong vùng private được duyệt. Workbook và manifest nhãn ở local. Evaluator kiểm file prediction tham chiếu đúng bundle đã chuẩn bị.

```powershell
Get-FileHash "$c08/v1-gpu.json", "$c08/v2-gpu.json" -Algorithm SHA256
python -X utf8 -m verification.c08.benchmark evaluate --cohort $cohort --po-labels $labels --gpu-bundle "$bundle/bundle.json" --v1 "$c08/v1-gpu.json" --v2 "$c08/v2-gpu.json" --out "$c08/comparison-gpu.json"
```

`historical_v1_vs_v2` dùng V1 lịch sử. `label_sets` đối chiếu V1 chạy lại và V2 trên cùng snapshot. Hai phần đều báo raw, weighted, provider, coverage và chuyển lỗi. `runs` ghi setup, inference, processing và tổng thời gian các lượt; số này không gồm hàng đợi Kaggle hoặc upload. Chỉ số inference V1 gồm helper và inference, còn V2 báo stage riêng. Vẫn có thể dùng [lệnh chạy nội bộ](README.md#3-chạy-v1-rồi-v2-single-trên-cùng-một-máy-nội-bộ) trên cùng cohort và snapshot với hai arm nội bộ.
