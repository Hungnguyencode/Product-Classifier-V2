# C09 · Đo chất lượng V2.1 trên dữ liệu phát triển

V2 hiện tại là baseline mặc định. Các candidate chỉ được bật bằng ticket nghiên cứu. A đổi alpha và parser, giữ prompt V2. B bổ sung hướng dẫn về chữ cá nhân hóa, ảnh đời thường và ảnh thú cưng. C thêm giả thuyết chân dung chuyển tranh và chân dung nhiều thú cưng. C chờ đo thêm trước khi xem xét sử dụng. Bốn model, pin, CUDA 0, thông số Qwen và các helper giữ như C08.

## Chuẩn bị một lần trên Windows

Từ repo root chạy PowerShell 7. Các manifest, CSV phân tích, dự đoán và kết quả lưu ngoài Git.

```powershell
$env:PYTHONPATH = 'src'
$c08 = 'runtime/c08-po-final'
$c09 = 'runtime/c09'
$cohort = "$c08/cohort.json"
$media = "$c08/media-gpu.json"
$labels = 'runtime/c08-473fd29/po-labels-v1.json'
$base = "$c08/v2-gpu.json"
$baseSha = '97fab22ce9a11e5bb62ac3224f62b359f6e71201f773e5790755dc9390867fef'
$selection = "$c09/challenge-v1.json"
```

Manifest 95 dòng đã được tạo tại `$selection`. Để tái lập vào file mới từ A09 và danh sách TN private đã lưu, dùng lệnh sau. Kết quả SHA-256 phải là `8dc03a909e74352cb3698a0e394cf115cd74decf283cd6d855391ffc89b07689`. Giữ file gốc để pack.

```powershell
python -X utf8 -m verification.c09.experiment select --cohort $cohort --labels $labels --baseline $base --baseline-sha256 $baseSha --analysis 'C:/private/c08-error-analysis/a09_error_analysis_112.csv' --controls "$c09/a09-tn-controls-v1.json" --media $media --out "$c09/challenge-replay.json"
```

## Challenge GPU sau khi PO và provider xác nhận quyền

Admin dùng schema approval của [runbook GPU C08](../c08/GPU_RUNBOOK.md) với đúng cohort và frozen media. Phê duyệt challenge bổ sung `selection_sha256` bằng SHA-256 manifest ở trên. Phạm vi phải bao phủ các candidate và dữ liệu gửi lên. Giữ nguyên cache `C:/private/c08-media/` và mô hình pin của C08. Dùng cùng môi trường ghi trong `v2-gpu.json` để evaluator chấp nhận so sánh. Cấu hình C08 được ghi nhận là Tesla T4, Python 3.13.16, Torch 2.11.0+cu130 và CUDA 13.0. Các pin khác lấy từ cùng artifact.

```powershell
$bundle = "$c09/challenge-bundle"
$approval = 'C:/private/c09-challenge-kaggle-approval.json'
python -X utf8 -m verification.c08.gpu_bundle --cohort $cohort --media $media --media-dir 'C:/private/c08-media' --approval $approval --selection $selection --out $bundle
if ($LASTEXITCODE -ne 0) { throw 'C09 bundle preparation failed' }
tar.exe -cf "$c09/c09-challenge.tar" -C $bundle .
if ($LASTEXITCODE -ne 0) { throw 'C09 bundle archive failed' }
$ledger = "$bundle/bundle.json"
$n = (Get-Content $ledger -Raw | ConvertFrom-Json).row_count
$arm = 'v2-A'
python -X utf8 -m verification.c08.attempt_ledger --bundle $ledger reserve $arm --max-rows $n
```

Gắn cùng dataset private cho tất cả candidate. Dán **nguyên cell Kaggle bên dưới** (tự động hỗ trợ cả file `.tar` gốc lẫn thư mục Kaggle tự giải nén, kiểm tra đủ SHA-256 + kích thước mọi file và `blobs/*.asset`, đồng thời hiển thị tiến độ đã commit thực tế trên `stderr` và in JSON kết quả cuối trên `stdout`). Tải `attempt.json`, checkpoint và predictions của arm xong, rồi đối chiếu và nhận lượt. Đổi `$arm` thành `v2-B` để đặt lượt B. Chỉ chạy `v2-C` nếu còn cần kiểm tra lợi ích của policy chân dung sau khi đọc A/B. Mỗi candidate chạy một lượt trên cùng 95 dòng. Dùng chung media, không chạy lại V1 hay V2 baseline.

```python
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

# Trỏ tới thư mục dataset private đã mount (hỗ trợ cả .tar gốc lẫn dataset Kaggle tự giải nén)
mounted = Path("/kaggle/input/REPLACE_WITH_PRIVATE_MOUNT")
ticket = json.loads(r'''PASTE_RESERVED_TICKET_JSON''')
digest = ticket["bundle_sha256"]
resume_dir = None  # Điền đường dẫn thư mục output lượt trước nếu cần resume
out_dir = Path("/kaggle/working") / ticket["output"]


def stage_and_verify(src: Path, dst: Path, expected_sha: str) -> None:
    src, dst = src.resolve(), dst.resolve()
    if src.is_file() and tarfile.is_tarfile(src):
        with tarfile.open(src) as archive:
            archive.extractall(dst, filter="data")
    elif src.is_dir():
        tars = sorted(src.glob("*.tar"))
        if len(tars) == 1 and not (src / "bundle.json").is_file():
            with tarfile.open(tars[0]) as archive:
                archive.extractall(dst, filter="data")
        else:
            shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        raise FileNotFoundError(f"Unsupported Kaggle input path: {src}")

    manifest_raw = (dst / "bundle.json").read_bytes()
    if hashlib.sha256(manifest_raw).hexdigest() != expected_sha:
        raise ValueError("C09 bundle.json SHA-256 mismatch")
    manifest = json.loads(manifest_raw)
    for name, expected in manifest["files"].items():
        path = (dst / name).resolve()
        if not path.is_relative_to(dst) or not path.is_file():
            raise FileNotFoundError(f"Missing bundle member: {name}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"C09 bundle member SHA-256 mismatch: {name}")

    media_doc = json.loads((dst / "media.json").read_bytes())
    blobs = 0
    for key, entry in media_doc["entries"].items():
        if entry["status"] != "available":
            continue
        blob = (dst / entry["file"]).resolve()
        if not blob.is_relative_to(dst) or not blob.is_file():
            raise FileNotFoundError(f"Missing media blob for {key}: {entry['file']}")
        data = blob.read_bytes()
        if len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError(f"Corrupted media blob for {key}: {entry['file']}")
        blobs += 1
    print(f"[C09 STAGE] Verified {len(manifest['files'])} files and {blobs} media blobs OK", file=sys.stderr, flush=True)


with tempfile.TemporaryDirectory(prefix="c09-input-") as temporary:
    root = Path(temporary).resolve()
    stage_and_verify(mounted, root, digest)
    command = [
        sys.executable, "-E", str(root / "run.py"),
        "--bundle", str(root), "--bundle-sha256", digest,
        "--ticket", json.dumps(ticket), "--out", str(out_dir),
    ]
    if resume_dir:
        command += ["--resume-dir", str(Path(resume_dir).resolve())]
    subprocess.run(command, cwd=root, check=True)
```

```powershell
$outDir = 'REPLACE_WITH_DOWNLOADED_ATTEMPT_DIRECTORY'
$attemptSha = 'PASTE_ATTEMPT_SHA256_FROM_WORKER'
$predSha = 'PASTE_PREDICTIONS_SHA256_FROM_WORKER'
python -X utf8 -m verification.c08.attempt_ledger --bundle $ledger accept $arm --output $outDir --sha256 $attemptSha
if ($LASTEXITCODE -ne 0) { throw 'C09 attempt was not accepted' }
python -X utf8 -m verification.c09.experiment evaluate --cohort $cohort --labels $labels --baseline $base --baseline-sha256 $baseSha --candidate "$outDir/predictions.json" --candidate-sha256 $predSha --bundle $ledger --selection $selection --out "$c09/$arm-challenge.json"
```

Nếu cần resume, dùng ngân sách cố định, ledger và checkpoint riêng của candidate như C08. Không dùng checkpoint A/B/C thay nhau. Giữ một chunk hoàn chỉnh cho challenge nếu quota cho phép. Chi phí suy luận ước tính từ tốc độ C08 khoảng 10 phút mỗi candidate 95 dòng và 64 phút cho 600 dòng, cộng setup. Thời gian thực tế có thể thay đổi.

## Chọn và đo đúng một candidate trên 600 dòng

So sánh A/B/C với baseline đã lưu trên cùng các index. Xem raw và weighted conditional/all-cohort, dòng FN hồi phục, FP mới, nhóm TN, và số ca parser còn failed. Challenge lấy mẫu có chủ đích nên chỉ dùng để chọn. Xem riêng nhóm mực trắng, chữ trên nền generic, mockup, thương hiệu, fandom và chân dung thương mại. Tăng recall có thể làm giảm precision. Ưu tiên candidate đơn giản hơn nếu cải thiện tương đương. Nếu thử C, yêu cầu bằng chứng precision và recall trước khi đề xuất đưa vào cấu hình mặc định.

Sau khi PO chọn một candidate và xác nhận quyền 600 dòng, thực hiện các lệnh pack, reserve, chạy cell, accept và evaluate ở trên với bốn thay đổi:

1. Dùng `$bundle = "$c09/full-bundle"`, approval dành cho toàn cohort, và bỏ `--selection $selection` ở pack. Archive đặt tên khác và cập nhật `$ledger`.
2. Chỉ reserve lane được chọn với `--max-rows 600`, hoặc ngân sách cố định nhỏ hơn nếu cần resume.
3. Bỏ `--selection $selection` khi evaluate và dùng tên report dạng `"$c09/$arm-full.json"`.
4. So quality với V2 đã lưu. Khi so thời gian, ghi rõ nếu chunk khác C08 vì V2 mất cache RAM giữa lượt còn setup lặp. Sau khi có report, đánh giá các mục tiêu chất lượng riêng dưới conditional/all-cohort.

Cả challenge lẫn bộ C08 600 dòng đã được dùng để phát triển. Kết quả của chúng không phải bằng chứng holdout độc lập.
