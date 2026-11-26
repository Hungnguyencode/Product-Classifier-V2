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

Mỗi URL đã trim map tới một ID. File chỉ được công bố sau khi tải, kiểm decode, flush và đổi tên nguyên tử. Manifest phân biệt thiếu, từ chối quyền, redirect không hợp lệ, quá cỡ, timeout, giới hạn lượt tải và ảnh hỏng. 16 tham chiếu HTTP cần byte cache đã xác minh hoặc được tính thiếu. Freeze kiểm ảnh ở chế độ strict, gồm JPEG bị cắt cụt. V1 và V2 cùng dùng các byte đã qua freeze và loader hiện có, với giới hạn trang PDF như nhau. V1 lịch sử có thể đã chấp nhận media khác.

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

## 3. Đặt lượt, chạy và nhận checkpoint

Dùng một bản môi trường Kaggle đã pin cho cả hai arm. Chọn **Pin to original environment** nếu giao diện có tùy chọn, lưu Python/Torch/CUDA, package và loại T4 từ `attempt.json`. Hai arm cần cùng môi trường và đều chỉ dùng CUDA 0 cho Qwen. Runtime dùng các pin C05 trong `production_worker.PACKAGES` và PyTorch CUDA từ image Kaggle. Internet cần truy cập nguồn package, Hugging Face cho Qwen/CLIP/YuNet và ModelScope cho ba ONNX RapidOCR. Nếu nguồn pin thiếu hoặc môi trường đã đổi, dừng và kiểm tra trước khi tiếp tục arm còn lại.

Giữ duy nhất một ledger local cạnh `bundle.json`. Lệnh đầu cố định ngân sách mỗi lượt cho **cả hai arm**. Dùng 600 để chạy trọn arm, hoặc 150 để có checkpoint đều. Với mỗi lượt đặt một ticket và dùng ticket đúng một lần.

```powershell
$arm = "v1"  # Sau đó dùng "v2" trong lượt độc lập
$ledgerBundle = "$bundle/bundle.json"
python -X utf8 -m verification.c08.attempt_ledger --bundle $ledgerBundle reserve $arm --max-rows 150
```

Copy JSON ticket nguyên dòng vào cell. Dùng đường dẫn archive private đã mount. Nếu ticket có parent SHA, mount thư mục kết quả của lượt được ledger chấp nhận gần nhất và điền `resume_dir`.

```python
import hashlib
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

mounted = Path("/kaggle/input/REPLACE_WITH_PRIVATE_MOUNT/c08-bundle.tar")
ticket = json.loads(r'''PASTE_RESERVED_TICKET_JSON''')
digest = ticket["bundle_sha256"]
resume_dir = None

with tempfile.TemporaryDirectory(prefix="c08-input-") as temporary:
    root = Path(temporary).resolve()
    with tarfile.open(mounted) as archive:
        archive.extractall(root, filter="data")
    manifest = (root / "bundle.json").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != digest:
        raise ValueError("C08 bundle manifest SHA-256 mismatch")
    for name, expected in json.loads(manifest)["files"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("C08 bundle member mismatch")
    command = [sys.executable, "-E", str(root / "run.py"), "--bundle", str(root), "--bundle-sha256", digest,
               "--ticket", json.dumps(ticket), "--out", "/kaggle/working/" + ticket["output"]]
    if resume_dir:
        command += ["--resume-dir", str(Path(resume_dir).resolve())]
    subprocess.run(command, cwd=root, check=True)
```

Tải thư mục output private về local. Dùng `attempt_sha256` từ log worker. Ledger kiểm đúng ticket, parent và checkpoint trước khi cho đặt lượt tiếp theo.

```powershell
$attempt = "$c08/attempts/REPLACE_WITH_TICKET_OUTPUT"
$attemptSha = "PASTE_ATTEMPT_SHA256_FROM_WORKER"
python -X utf8 -m verification.c08.attempt_ledger --bundle $ledgerBundle accept $arm --output $attempt --sha256 $attemptSha
if ($LASTEXITCODE -ne 0) { throw "C08 checkpoint was not accepted" }
# Chỉ khi còn PARTIAL
python -X utf8 -m verification.c08.attempt_ledger --bundle $ledgerBundle reserve $arm
```

Nếu lượt mất trước lúc công bố, xác nhận Kaggle đã dừng và không có artifact, rồi dùng `release $arm --reservation ID --confirmed-stopped` với cùng lệnh ledger. Giữ các output và SHA đã nhận. Ledger chặn đặt trùng và chọn checkpoint cũ qua quy trình local. Kaggle không chia sẻ khóa giữa hai session, nên giữ một ledger và một người điều phối, không dùng lại ticket.

V1 phục hồi image cache từ JSONL. V2 dùng SQLite backup và cache RAM khởi động rỗng ở mỗi resume. Báo riêng setup từng lượt, setup tổng, inference và processing. Dùng cùng ranh giới chunk ghi trong báo cáo để so sánh tốc độ. Kết quả chỉ công bố khi lượt dừng sạch.

## 4. Tải prediction hoàn tất và chấm local

Tải `predictions.json` từ mỗi arm hoàn tất. Lưu lần lượt vào `$c08/v1-gpu.json` và `$c08/v2-gpu.json`. Đối chiếu SHA-256 của mỗi file với `predictions_sha256` do lượt tương ứng in ra. Giữ cả bundle local, checkpoint và output trong vùng private được duyệt. Workbook và manifest nhãn ở local. Evaluator kiểm file prediction tham chiếu đúng bundle đã chuẩn bị.

```powershell
$v1Sha = "PASTE_V1_PREDICTIONS_SHA256_FROM_WORKER"
$v2Sha = "PASTE_V2_PREDICTIONS_SHA256_FROM_WORKER"
python -X utf8 -m verification.c08.benchmark evaluate --cohort $cohort --po-labels $labels --gpu-bundle $ledgerBundle --v1 "$c08/v1-gpu.json" --v1-sha256 $v1Sha --v2 "$c08/v2-gpu.json" --v2-sha256 $v2Sha --out "$c08/comparison-gpu.json"
```

`historical_v1_vs_v2` dùng V1 lịch sử, với trạng thái media lịch sử chưa biết. `label_sets` đối chiếu replay V1/V2 trên cùng snapshot. Mỗi phần giữ 600 dòng, tách thiết kế giải mã đầy đủ, degraded/thumbnail và thiếu media. Báo lỗi media riêng với lỗi suy luận/runtime và phân bố nhãn, số dòng, trọng số bị loại khỏi paired. Số liệu timing không gồm hàng đợi Kaggle hoặc upload. Stage V1 gồm helper và inference, còn V2 ghi riêng từng stage. Có thể dùng [lệnh chạy nội bộ](README.md#3-chạy-v1-rồi-v2-single-trên-cùng-một-máy-nội-bộ) cho cả hai arm với cùng snapshot.
