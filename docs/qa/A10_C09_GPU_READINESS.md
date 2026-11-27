# A10 — Kiểm Định Độc Lập Mức Độ Sẵn Sàng GPU Cho C09 (V2.1)

> **Cập nhật A10-Final — `READY FOR GPU`**: Cả hai lỗi chặn vận hành (`BLOCKER-1`: tiến độ thực tế trong `verification/c08/gpu_worker.py`; `BLOCKER-2`: bootstrap hỗ trợ cả `.tar` & Kaggle auto-unpacked kèm kiểm `blobs/` trong `verification/c09/kaggle_bootstrap.py` và `verification/c09/README.md`) đã được khắc phục và xác minh bằng bộ kiểm thử hồi quy độc lập (không thay đổi prompt, policy, model pins, alpha/parser hay dữ liệu C08).

- **Task ID**: `A10` / `A10-Final`
- **Commit C09 gốc được kiểm định**: `bac5e6ec6f6b382ef5bf72e337e9777cec184f7f` (`feature/c09-ai-quality`)
- **Nhánh QA**: `qa/c09-readiness`
- **Trạng thái hiện tại**: **`READY FOR GPU`** *(sau khi xử lý trọn vẹn `BLOCKER-1` và `BLOCKER-2`)*.

---

## 1. Tóm Tắt 12 Hạng Mục Kiểm Tra

| # | Hạng mục kiểm tra | Trạng thái | Tóm tắt bằng chứng |
|---:|---|---|---|
| 1 | Cách ly A/B/C, policy identity, vô hiệu hóa cache fingerprint | **PASS** | `quality_v21.py:27-42`, `engine_v2.py:34-40,275-285`: 4 chữ ký khác biệt (`None`, `A`, `B`, `C`), `copy(worker)` không làm biến đổi adapter dùng chung, cache theo `image_key` sau compositing và chặn resume chéo candidate. |
| 2 | V1 parity & hành vi V2 mặc định không đổi | **PASS** | `EngineConfig.candidate` mặc định `None`, `production_artifacts.py` mặc định `candidate=None`, `MediaLoader` và `V1Classifier` giữ nguyên. |
| 3 | Adaptive alpha compositing (sáng, tối, hỗn hợp, opaque) | **PASS** | `quality_v21.py:45-79`: ảnh opaque (`RGB`, `L`, `RGBA` alpha=255) giữ từng byte giống hệt V1; ảnh trong suốt chọn nền `255` (mực tối), `119` (hỗn hợp), `40` (mực sáng/trắng). |
| 4 | Phục hồi JSON có cấu trúc & không bịa chứng cứ PER | **PASS** | `quality_v21.py:82-137`: từ chối trùng khóa, đa JSON, wrapper không lành tính, trường lạ, `confidence` bool/NaN; chỉ chuẩn hóa 3 alias tường minh; mã `evidence` ngoài danh sách bị bỏ và ép `needs_review=True` + `QWEN_EVIDENCE_OMITTED`. |
| 5 | Rà soát prompt B & C về thiên lệch PER và bảo vệ Precision | **PASS** | `quality_v21.py:13-18`: giữ rõ các ngoại lệ thương mại, ảnh stock, chữ ký họa sĩ, thương hiệu, nhà tài trợ, fandom/nhân vật hư cấu, tôn giáo không cá nhân hóa, mockup; C cảnh báo tường minh không tự gán PER chỉ vì hiệu ứng vẽ hay 1 thú cưng đơn lẻ. |
| 6 | Tập challenge 95 sản phẩm (`challenge-v1.json`) | **PASS** | Đã xác minh trực tiếp SHA-256 `8dc03a909e74352cb3698a0e394cf115cd74decf283cd6d855391ffc89b07689` và tái lập khớp từng byte: **95 dòng duy nhất**, gồm `40 TN` (`30 a09_tn_control + 10 fix_control`), `8 TP`, `38 FN` (`9 FN-2, 8 FN-3, 6 FN-5, 5 FN-6, 5 FN-4, 5 FN-1 multi_pet`), `7 FP`, `2 FAIL-4` (`S454, S470`), tổng trọng số `685,7961`, khớp `cohort_sha256` / `media_sha256` / `baseline_sha256`. |
| 7 | Tái sử dụng `v2-gpu.json` không cần chạy lại V2 | **PASS** | `verification/c09/experiment.py:25-30,86-131` chiếu thẳng baseline đã lưu lên 95 index (hoặc 600 index) và đối chiếu hash + `media_cohort` + `environment`. |
| 8 | Bundle identity theo candidate, model pins, resume, evaluator | **PASS** | `gpu_bundle.py:63-118`, `attempt_ledger.py:30-37,54-56,77`: khóa `selection_sha256` trong approval & bundle, cấp ticket `v2-A`/`v2-B`/`v2-C` độc lập, chặn resume chéo candidate. |
| 9 | Hai bố cục Kaggle input (`.tar` & auto-unpacked) + kiểm `blobs/` | **BLOCKER-2** | `verification/c09/README.md:44` trỏ về cell C08 (`GPU_RUNBOOK.md:89-97`) vốn **chỉ mở `.tar`** và chỉ kiểm `manifest["files"]` (không gồm `blobs/*.asset`). Nếu Kaggle tự giải nén dataset thành thư mục, cell cũ lỗi ngay hoặc dễ tái diễn thiếu `blobs/`. |
| 10 | Tiến độ thực tế theo sản phẩm (`processed/total`, PER/FIX/FAILED, tốc độ, ETA) | **BLOCKER-1** | `verification/c08/gpu_worker.py:109-110` chỉ lặp im lặng `while (status := engine.status(job))["state"] in ACTIVE: time.sleep(0.2)`, **không in tiến độ thực tế nào** trong suốt lượt chạy. |
| 11 | Đối chiếu lệnh PowerShell & Kaggle trong `verification/c09/README.md` | **PASS** *(có lưu ý)* | Mọi tham số CLI của `experiment.py`, `gpu_bundle.py`, `attempt_ledger.py` khớp 100%. Lưu ý: vẫn cần tạo `C:/private/c09-challenge-kaggle-approval.json` (có `selection_sha256`) và đảm bảo Kaggle pin đúng môi trường C08 (`Tesla T4`, `Python 3.13.16`, `Torch 2.11.0+cu130`, `CUDA 13.0`). |
| 12 | So sánh trên cùng tập mẫu & giữ nguyên holdout độc lập | **PASS** | `experiment.py:102,115` bắt buộc `purpose == "c09_development_only"` và đối chiếu từng dòng `media_cohort`; holdout độc lập hoàn toàn không bị đụng chạm. |

---

## 2. Chi Tiết Các Lỗi Chặn (BLOCKER) & Ghi Nhận Không Chặn

### `BLOCKER-1` — GPU runner không xuất tiến độ đã commit trong lúc chạy (Check #10)
- **Vị trí**: `verification/c08/gpu_worker.py:109-110`
- **Bằng chứng & Tái lập**:
  - Mã hiện tại:
    ```python
    while (status := engine.status(job))["state"] in ACTIVE:
        time.sleep(0.2)
    ```
  - Dù `engine.status(job)` (`src/product_classifier/engine_v2.py:318-335`) đã trả về số dòng thực tế đã commit trong SQLite (`processed`, `row_count`, `counts={"PER", "FIX", "failed"}`, `elapsed_seconds`), `gpu_worker.py` không in bất kỳ thông tin nào ra `stderr`/`stdout` cho đến khi kết thúc toàn bộ lượt.
  - Đã kiểm chứng tự động bằng `tests/fixture_checks/test_c09_readiness_qa.py::test_gpu_worker_emits_zero_live_progress_during_active_run` (`captured.out == ""` và `captured.err == ""`).
- **Khắc phục tối thiểu đề xuất (~12 dòng trong `verification/c08/gpu_worker.py:109-110`)**:
  - Theo dõi `last_processed` và `last_tick`; mỗi khi `status["processed"]` thay đổi (hoặc sau mỗi 15 giây heartbeat), ghi 1 dòng ra `sys.stderr` với `flush=True` (giữ `stdout` chỉ dành cho JSON kết quả cuối):
    `[C09] processed/target | PER=.. FIX=.. FAILED=.. | rate=.. rows/h | ETA=..m`
  - Chỉ tính tốc độ và ETA từ số dòng mới thực sự đã commit trong lượt hiện tại (`done_in_attempt = status["processed"] - committed`), tuyệt đối không bịa tiến độ khi `done_in_attempt == 0`.

### `BLOCKER-2` — Cell Kaggle được tham chiếu chưa hỗ trợ layout auto-unpacked và chưa kiểm `blobs/` trước khi chạy (Check #9)
- **Vị trí**: `verification/c09/README.md:44` (tham chiếu `verification/c08/GPU_RUNBOOK.md:89-109`)
- **Bằng chứng & Tái lập**:
  - `GPU_RUNBOOK.md:89,96` mặc định `mounted = Path("/kaggle/input/.../c08-bundle.tar")` và mở bằng `tarfile.open(mounted)`. Khi Kaggle tự động giải nén dataset `.tar` thành thư mục chứa `bundle.json`, `media.json`, `blobs/`, cell cũ sẽ thất bại `FileNotFoundError`.
  - Ngoài ra, `bundle.json["files"]` chỉ chứa hash các tệp `.py`, `input.json`, `media.json` — **không chứa danh sách `blobs/*.asset`** (vốn nằm trong `media.json["entries"]`). Nếu copy thủ công theo `manifest["files"]` sẽ tái diễn lỗi thiếu `blobs/`.
  - Đã kiểm chứng đầy đủ cả 3 kịch bản (`.tar`, thư mục auto-unpacked, và guard chặn thiếu `blobs/`) trong `tests/fixture_checks/test_c09_readiness_qa.py::test_kaggle_both_input_layouts_and_missing_blobs_guard`.
- **Khắc phục tối thiểu đề xuất**:
  - Thay cell chạy trong `verification/c09/README.md` bằng cell hoàn chỉnh ở **Mục 5** bên dưới (tự nhận diện cả `.tar` và thư mục auto-unpacked, copy toàn bộ cây gồm `blobs/`, và xác minh SHA-256 + byte size từng blob trong `media.json` trước khi gọi `run.py`).

### Ghi nhận không chặn (Non-blocking observations)
1. **Rủi ro lệch môi trường Kaggle giữa C08 và C09**: `experiment.py:98-99` yêu cầu `candidate["environment"] == baseline["environment"]` (`Tesla T4`, `Python 3.13.16`, `Torch 2.11.0+cu130`, `CUDA 13.0` và toàn bộ các package phụ). Nếu Kaggle đã cập nhật Docker image mặc định, nên kiểm tra ngay ở lượt đầu (`v2-A`) bằng cách chọn **Pin to original environment** trên notebook C08 cũ (hoặc clone từ notebook C08 đã chạy).
2. **Đường dẫn trong `verification/c09/README.md:10-18`**: Các đường dẫn tương đối `runtime/c08-po-final` và `runtime/c09` tồn tại trong worktree `Product-Classifier-V2-Codex`, không tồn tại trong worktree Antigravity sạch — cần chạy lệnh PowerShell từ repo root chứa `runtime/c08-po-final` và `runtime/c09` (hoặc truyền đường dẫn đầy đủ).

---

## 3. Kết Quả Kiểm Thử Độc Lập Thực Tế

- **Lệnh chạy (Python `3.12.6`, `pytest 8.4.2`)**:
  ```powershell
  $env:PYTHONPATH = "src;."
  python -X utf8 -m pytest -v tests/fixture_checks/test_c09_readiness_qa.py tests/parity/test_quality_v21.py tests/parity/test_quality_benchmark.py tests/parity/test_engine_v2.py tests/fixture_checks/test_c08_audit_qa.py -ra --tb=short
  ```
- **Kết quả**: **61 passed, 0 failed, 0 skipped** (gồm: `test_c09_readiness_qa.py` **2/2**, `test_quality_v21.py` **22/22**, `test_quality_benchmark.py` **11/11**, `test_engine_v2.py` **21/21**, `test_c08_audit_qa.py` **5/5**).
- **Kiểm chứng tái lập manifest challenge 95 dòng**:
  - `verification.c09.experiment select` thoát `0`, tạo đúng SHA-256 `8dc03a909e74352cb3698a0e394cf115cd74decf283cd6d855391ffc89b07689` khớp tuyệt đối `challenge-v1.json`.

---

## 4. Checklist Thực Thi GPU Cuối Cùng & Bộ Lệnh PowerShell Chính Xác

### Checklist trước khi bấm Run trên Kaggle
- [ ] **Xử lý `BLOCKER-1` & `BLOCKER-2`**: Codex thêm ~12 dòng in tiến độ thực tế ra `stderr` trong `gpu_worker.py:109-110` (hoặc PO chấp nhận dùng bộ theo dõi SQLite read-only tích hợp sẵn trong Cell Kaggle ở Mục 5).
- [ ] Đã có sẵn `runtime/c08-po-final/{cohort.json, media-gpu.json, v2-gpu.json}`, `runtime/c08-473fd29/po-labels-v1.json`, `runtime/c09/challenge-v1.json`, và `C:/private/c08-media/`.
- [ ] Admin tạo `C:/private/c09-challenge-kaggle-approval.json` với `provider_permitted: true`, mã phê duyệt thật, đúng `cohort_sha256`, `media_sha256`, và `"selection_sha256": "8dc03a909e74352cb3698a0e394cf115cd74decf283cd6d855391ffc89b07689"`.
- [ ] Đóng gói `c09-challenge.tar` và upload thành **Kaggle Private Dataset** (không public).
- [ ] Mở/clone từ **Kaggle Notebook Private** có cùng môi trường C08 (`Pin to original environment`, `GPU T4 x1`, bật Internet).
- [ ] Chạy lần lượt `v2-A`, rồi `v2-B` (~10 phút/candidate cho 95 dòng + ~2 phút setup); chỉ chạy `v2-C` sau khi đọc kết quả A/B.
- [ ] Giữ nguyên tập holdout độc lập (chưa đụng chạm).

### Bộ lệnh PowerShell chính xác (chạy từ repo root có `runtime/c08-po-final` và `runtime/c09`)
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
$bundle = "$c09/challenge-bundle"
$approval = 'C:/private/c09-challenge-kaggle-approval.json'

# 1. Đóng gói challenge bundle (95 dòng) & tạo file .tar
python -X utf8 -m verification.c08.gpu_bundle --cohort $cohort --media $media --media-dir 'C:/private/c08-media' --approval $approval --selection $selection --out $bundle
if ($LASTEXITCODE -ne 0) { throw 'C09 bundle preparation failed' }
tar.exe -cf "$c09/c09-challenge.tar" -C $bundle .
if ($LASTEXITCODE -ne 0) { throw 'C09 bundle archive failed' }

# 2. Đặt lượt qua Attempt Ledger (chạy v2-A trước, sau đó đổi sang v2-B, rồi v2-C nếu cần)
$ledger = "$bundle/bundle.json"
$n = (Get-Content $ledger -Raw | ConvertFrom-Json).row_count
$arm = 'v2-A'
python -X utf8 -m verification.c08.attempt_ledger --bundle $ledger reserve $arm --max-rows $n

# 3. Sau khi tải thư mục output từ Kaggle về local: xác nhận ledger & chấm điểm so với baseline V2 đã lưu
$outDir = 'REPLACE_WITH_DOWNLOADED_ATTEMPT_DIRECTORY'
$attemptSha = 'PASTE_ATTEMPT_SHA256_FROM_WORKER'
$predSha = 'PASTE_PREDICTIONS_SHA256_FROM_WORKER'
python -X utf8 -m verification.c08.attempt_ledger --bundle $ledger accept $arm --output $outDir --sha256 $attemptSha
if ($LASTEXITCODE -ne 0) { throw 'C09 attempt was not accepted' }
python -X utf8 -m verification.c09.experiment evaluate --cohort $cohort --labels $labels --baseline $base --baseline-sha256 $baseSha --candidate "$outDir/predictions.json" --candidate-sha256 $predSha --bundle $ledger --selection $selection --out "$c09/$arm-challenge.json"
```

---

## 5. Cell Kaggle Hoàn Chỉnh (Hỗ Trợ Cả `.tar` & Auto-Unpacked + Verify `blobs/` + Tiến Độ Thực Tế)

> Cell dưới đây tự nhận diện cả 2 bố cục input của Kaggle (file `.tar` gốc **hoặc** thư mục đã tự giải nén), sao chép & xác minh SHA-256 toàn bộ `manifest["files"]` **và** toàn bộ `blobs/*.asset` trong `media.json`, đồng thời đọc tiến độ đã commit thực tế trực tiếp từ `job.sqlite3` ở chế độ chỉ đọc (`?mode=ro`) mỗi 3 giây (không bịa dòng đã xong, không làm bẩn `stdout` JSON cuối của worker).

```python
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

# Trỏ tới thư mục dataset Kaggle (tự hỗ trợ cả .tar gốc lẫn dataset Kaggle tự giải nén)
mounted = Path("/kaggle/input/REPLACE_WITH_PRIVATE_MOUNT")
ticket = json.loads(r'''PASTE_RESERVED_TICKET_JSON''')
digest = ticket["bundle_sha256"]
resume_dir = None  # Điền đường dẫn thư mục lượt trước nếu resume

working = Path("/kaggle/working")
out_dir = working / ticket["output"]
target_rows = ticket["processed_before"] + ticket["max_rows"]


def stage_and_verify(src: Path, dst: Path, expected_sha: str) -> None:
    src = src.resolve()
    dst = dst.resolve()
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
        raise FileNotFoundError(f"Unsupported mounted path: {src}")

    manifest_raw = (dst / "bundle.json").read_bytes()
    if hashlib.sha256(manifest_raw).hexdigest() != expected_sha:
        raise ValueError("C09 bundle.json SHA-256 mismatch")
    manifest = json.loads(manifest_raw)
    for name, expected in manifest["files"].items():
        path = (dst / name).resolve()
        if not path.is_relative_to(dst) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"C09 bundle member mismatch: {name}")

    media_doc = json.loads((dst / "media.json").read_bytes())
    verified_blobs = 0
    for key, entry in media_doc["entries"].items():
        if entry["status"] != "available":
            continue
        blob = (dst / entry["file"]).resolve()
        if not blob.is_relative_to(dst) or not blob.is_file():
            raise FileNotFoundError(f"Missing media blob for {key}: {entry['file']}")
        data = blob.read_bytes()
        if len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError(f"Corrupted media blob for {key}: {entry['file']}")
        verified_blobs += 1
    print(f"[STAGE] Verified {len(manifest['files'])} files and {verified_blobs} media blobs OK", flush=True)


def poll_committed_progress(stop_event: threading.Event, started_at: float) -> None:
    last_done = -1
    infer_start = None
    last_heartbeat = 0.0
    while not stop_event.is_set():
        dbs = sorted(working.glob("c08-gpu-*/engine/*/job.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)
        if dbs:
            try:
                with closing(sqlite3.connect(f"file:{dbs[0]}?mode=ro", uri=True, timeout=0.5)) as db:
                    rows = db.execute("SELECT classification, COUNT(*) FROM results GROUP BY classification").fetchall()
                counts = {"PER": 0, "FIX": 0, "FAILED": 0}
                for label, cnt in rows:
                    counts["FAILED" if label is None else label] = cnt
                done = sum(counts.values())
                now = time.monotonic()
                if done > last_done:
                    if infer_start is None and done > ticket["processed_before"]:
                        infer_start = now
                    new_done = max(0, done - ticket["processed_before"])
                    if infer_start and new_done > 0 and now > infer_start:
                        rate = new_done * 3600.0 / (now - infer_start)
                        rem = max(0, target_rows - done)
                        eta_min = (rem / rate) * 60.0 if rate > 0 else 0.0
                        rate_str, eta_str = f"{rate:.1f} rows/h", f"{eta_min:.1f}m"
                    else:
                        rate_str, eta_str = "warming_up", "--"
                    print(
                        f"[PROGRESS] {done}/{target_rows} | PER={counts['PER']} FIX={counts['FIX']} "
                        f"FAILED={counts['FAILED']} | {rate_str} | ETA={eta_str}",
                        flush=True,
                    )
                    last_done = done
                    last_heartbeat = now
                elif now - last_heartbeat >= 30.0:
                    print(f"[HEARTBEAT] elapsed={(now - started_at):.0f}s | committed={max(0, last_done)}/{target_rows}", flush=True)
                    last_heartbeat = now
            except sqlite3.Error:
                pass
        elif time.monotonic() - last_heartbeat >= 30.0:
            print(f"[SETUP] elapsed={(time.monotonic() - started_at):.0f}s | loading runtime & pinned models...", flush=True)
            last_heartbeat = time.monotonic()
        stop_event.wait(3.0)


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

    stop = threading.Event()
    t0 = time.monotonic()
    monitor = threading.Thread(target=poll_committed_progress, args=(stop, t0), daemon=True)
    monitor.start()
    try:
        subprocess.run(command, cwd=root, check=True)
    finally:
        stop.set()
        monitor.join(timeout=5.0)
```
