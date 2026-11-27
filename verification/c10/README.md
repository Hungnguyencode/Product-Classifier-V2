# C10 · Một lượt B2 trên 600 sản phẩm

Dùng môi trường Tesla T4 đã pin như C08/C09. Worker dùng CUDA 0, các helper trên CPU. Giữ quyền Kaggle và phạm vi dữ liệu hiện có. Dùng file approval đã xác nhận cho toàn cohort với đúng SHA-256 cohort và media. Giữ artefact C08/C09 ngoài Git. Khoảng thời gian xử lý tham chiếu của B là 57,95 phút, cộng setup. B2 chưa có số đo.

## 1. Đóng gói và đặt một lượt

Từ repo root trong PowerShell 7. Chỉ chạy sau khi admin đã xác nhận quyền dữ liệu và Kaggle.

```powershell
$env:PYTHONPATH = 'src'
$c08 = 'runtime/c08-po-final'
$c09 = 'runtime/c09'
$c10 = 'runtime/c10'
$cohort = "$c08/cohort.json"
$media = "$c08/media-gpu.json"
$labels = 'runtime/c08-473fd29/po-labels-v1.json'
$bundle = "$c10/b2-bundle"
$ledger = "$bundle/bundle.json"

python -X utf8 -m verification.c08.gpu_bundle --cohort $cohort --media $media --media-dir 'C:/private/c08-media' --approval 'C:/private/c08-kaggle-approval.json' --candidate B2 --out $bundle
if ($LASTEXITCODE -ne 0) { throw 'C10 pack failed' }
tar.exe -cf "$c10/c10-b2.tar" -C $bundle .
if ($LASTEXITCODE -ne 0) { throw 'C10 archive failed' }
python -X utf8 -m verification.c08.attempt_ledger --bundle $ledger reserve v2-B2 --max-rows 600
```

Tạo dataset private từ `c10-b2.tar` và gắn vào notebook private. Giữ runtime C08/C09, bật Internet cho tải package/model công khai đã pin. Đổi đường dẫn `mounted` theo Kaggle và dán JSON ticket. Cell dùng bootstrap C09, hỗ trợ TAR hoặc thư mục Kaggle đã giải nén. Tiến độ native hiện trên stderr.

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
if ticket.get("candidate") != "B2" or ticket.get("max_rows") != 600:
    raise ValueError("Paste the C10 B2 ticket for 600 rows")
digest = ticket["bundle_sha256"]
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
    subprocess.run(command, cwd=root, check=True)
```

## 2. Nhận kết quả và chọn candidate

Download thư mục output hoàn tất vào `runtime/c10/attempt`. Dùng hai SHA-256 mà worker in ra.

```powershell
$out = "$c10/attempt"
$attemptSha = 'PASTE_ATTEMPT_SHA256'
$predSha = 'PASTE_PREDICTIONS_SHA256'
python -X utf8 -m verification.c08.attempt_ledger --bundle $ledger accept v2-B2 --output $out --sha256 $attemptSha
if ($LASTEXITCODE -ne 0) { throw 'C10 attempt was not accepted' }
python -X utf8 -m verification.c10.evaluate --cohort $cohort --labels $labels --v2 "$c08/v2-gpu.json" --b "$c09/attempts/c08-v2-B-a1-ad911d86ce66/predictions.json" --b-bundle "$c09/full-bundle/bundle.json" --b-report "$c09/v2-B-full.json" --b2 "$out/predictions.json" --b2-sha256 $predSha --b2-bundle $ledger --out "$c10/b2-vs-b-v2.json"
```

Evaluator tái lập báo cáo chính thức B trước khi chấm B2, đối chiếu digest và các ràng buộc runtime/media. Báo riêng conditional, all-cohort, paired-classified, lỗi suy luận và lỗi media. B2 chỉ được chọn nếu weighted conditional F1 vượt **70,922454%**, precision ít nhất **95%**, weighted all-cohort recall/accuracy và raw coverage giữ hoặc tăng, thời gian xử lý **5–7 giây/dòng**. Nếu trượt bất kỳ điều kiện nào, báo cáo chọn B. Đây là lượt tối ưu cuối trên dữ liệu phát triển C08. Sau khi có quyết định, chuyển candidate đã chọn sang holdout độc lập.

Nếu Kaggle dừng trước khi công bố output, xác minh lượt đã dừng rồi dùng `release v2-B2 --reservation ID --confirmed-stopped` theo ledger C08 trước khi thử lại. Lượt đo hợp lệ giữ một chunk 600 dòng để so với B và V2 đã lưu.
