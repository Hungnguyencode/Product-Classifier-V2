# A08 — Nghiệm Thu Cuối C08 & Hướng Dẫn Chuẩn Bị Thực Thi Cho PO

- **Task ID**: `A08`
- **Commit được nghiệm thu**: `1e9e2a1a251e1598d99d5c34aa7b90026638528f` (*Resolve A07 findings for the C08 quality benchmark*)
- **Kiểm toán A07 trước đó**: `22f43ac`
- **Nhánh QA**: `qa/c08-final-readiness`
- **Kết luận nghiệm thu**: **`READY FOR BENCHMARK`** *(sẵn sàng thực thi benchmark sau khi hoàn tất phê duyệt media/Kaggle thực tế và các điều kiện môi trường local còn thiếu bên dưới)*.
- **Có cần Codex can thiệp thêm không?**: **KHÔNG.** Toàn bộ 6 phát hiện từ A07 (3 `MAJOR`, 3 `MINOR`) đã được xử lý triệt để, khớp hợp đồng CLI và vượt qua kiểm thử độc lập.

---

## 1. Ma Trận Nghiệm Thu 6 Phát Hiện A07

| Mã | Mức độ | Trạng thái | Bằng chứng xác minh độc lập tại `1e9e2a1` |
|---|---|---|---|
| **MAJOR-01** | MAJOR | **ĐẠT (RESOLVED)** | `media_snapshot.py:22,305-317` gán `media_cohort` (`full_designs_available`, `degraded_media_or_thumbnail`, `no_decodable_media`) trước suy luận; `predictions.py:25-28` khóa tính nhất quán; `scoring.py:106-148,168-201` tách `failed_by_cause` (`media_unavailable` vs `inference_or_runtime_error`), bổ sung trọng số & phân bố nhãn bị loại trong `paired_classified.excluded`, phân tầng `media_cohorts` cho cả hai so sánh và tách `technical_errors` theo `completed`/`failed`. |
| **MAJOR-02** | MAJOR | **ĐẠT (RESOLVED)** | `scoring.py:158-160` kiểm tra `MODEL_REVISIONS` và `POLICIES[arm]` (V1/V2); `benchmark.py:28-39,98-102` bắt buộc `--gpu-bundle`, `--v1-sha256`, `--v2-sha256` khi import kết quả GPU; `gpu_worker.py:90,164,172` gắn `media_revision` của SQLite theo `media_sha256` (đã xác minh độc lập bằng `inspect_checkpoint` chấp nhận `media_sha256` và từ chối `input_sha256`). |
| **MAJOR-03** | MAJOR | **ĐẠT (RESOLVED)** | `attempt_ledger.py:17-118` dùng khóa file (`_lease`), chỉ cho phép 1 `pending` ticket mỗi arm, cố định `max_rows` chung cho cả hai arm, yêu cầu `accept` đúng `attempt_sha256`/`checkpoint_sha256`/parent trước khi cấp lượt mới và `release --confirmed-stopped` khi mất phiên; `scoring.py:163-167` kiểm `chunk_boundaries` giống hệt nhau; `gpu_worker.py:112-114` xuất SQLite bằng `sqlite3.backup()` và ghi `setup_by_attempt` + `cache_on_resume`. |
| **MINOR-01** | MINOR | **ĐẠT (RESOLVED)** | `GPU_RUNBOOK.md:95,105,108-109` đã chuẩn hóa `Path(temporary).resolve()`, `Path(resume_dir).resolve()`, chạy `python -E` và `subprocess.run(command, cwd=root, check=True)`. |
| **MINOR-02** | MINOR | **ĐẠT (RESOLVED)** | `GPU_RUNBOOK.md:68` ghi rõ yêu cầu **Pin to original environment**, Single GPU T4 (`CUDA 0`), lưu thông số môi trường từ `attempt.json` và liệt kê đầy đủ nguồn tải (pip, Hugging Face, ModelScope cho RapidOCR). |
| **MINOR-03** | MINOR | **ĐẠT (RESOLVED)** | `production_media.py:9-17,74-92` & `media_snapshot.py:20-21,178-218` phân mã chi tiết (`access_denied`, `not_found`, `rate_limited`, `http_error`, `too_large`, `empty`, `invalid_redirect`, `timeout`, `corrupt`); `publish_download()` khóa file, ghi tạm, `flush` + `os.fsync` và `os.replace` nguyên tử. |

---

## 2. Kết Quả Kiểm Thử Hồi Quy Độc Lập

- **Bộ test thích ứng từ A07**: `tests/fixture_checks/test_c08_audit_qa.py` (5 test case cập nhật theo contract `1e9e2a1`, phủ trực tiếp `MAJOR-01..03`, `MINOR-03`, không rò rỉ bundle và toán học baseline V1).
- **Lệnh chạy chính thức (worktree sạch, không chứa `legacy/private/`)**:
  ```powershell
  $env:PYTHONPATH = "src;."
  python -X utf8 -m pytest -v tests/fixture_checks tests/parity/test_quality_benchmark.py tests/parity/test_engine_v2.py tests/parity/test_final_verification.py tests/parity/test_production_backend.py tests/ui tests/io -ra --tb=short
  ```
- **Kết quả**: **86 passed, 0 failed, 0 skipped**.
  - `tests/fixture_checks/test_c08_audit_qa.py`: **5/5 passed**
  - `tests/parity/test_quality_benchmark.py`: **11/11 passed**
  - Các bộ regression còn lại (`fixture_checks` khác, `engine_v2`, `final_verification`, `production_backend`, `ui`, `io`): **70/70 passed**
- **Ghi chú minh bạch về `tests/parity/test_remote_backend.py`**: 5 test trong file này yêu cầu notebook gốc trong `legacy/private/` (không có trong worktree Antigravity sạch nên fail `FileNotFoundError` khi chạy tại đây; không thuộc phạm vi C08 và đã pass trên worktree có `legacy/private/`).
- **Đối chiếu CLI `GPU_RUNBOOK.md`**: Đã chạy `--help` và đối chiếu 100% tham số với `benchmark.py`, `gpu_bundle.py`, `attempt_ledger.py`, `gpu_worker.py` — **tất cả các lệnh đều khớp hoàn toàn**. Lưu ý duy nhất: lệnh thống kê ở `GPU_RUNBOOK.md:32` dùng `ConvertFrom-Json -AsHashtable` đòi hỏi **PowerShell 7+** (máy hiện tại đang ở PowerShell `5.1`, bên dưới có cung cấp 1 dòng Python tương đương chạy được trên mọi phiên bản PowerShell).

---

## 3. Hiện Trạng Chuẩn Bị & Các Blocker Thực Sự Trước Khi Chạy

### A. Đã có sẵn
- Mã nguồn C08 hoàn chỉnh tại commit `1e9e2a1` (không cần sửa code thêm).
- Môi trường Windows đã kiểm tra thực tế: Python `3.12.6`, `openpyxl 3.1.5`, `Pillow 12.0.0`, `pytest 8.4.2`, `tar.exe` (`C:\Windows\system32\tar.exe`).
- Trên máy PO (ngoài worktree QA sạch này): `legacy/private/` (root CSV + 2 workbook + 3 file V1 final), `runtime/c08-po-final/cohort.json` (600 sản phẩm), `runtime/c08-473fd29/po-labels-v1.json` (nhãn PO đã xác nhận).

### B. Blocker / Điều kiện tiên quyết thực sự còn thiếu (hành động của PO / Admin)
1. **Cài `PyMuPDF` (`fitz`)** theo bản pin C05 nếu trong 1.089 media có tệp PDF *(kiểm tra máy hiện tại: `fitz` **chưa cài**)*.
2. **Tạo `C:/private/c08-media-scope.json`** có mã phê duyệt thật (`approval_ref`, `scope_note`, `eligible`, và chỉ thêm `fetch_approval_ref` + `fetch_hosts` khi có văn bản cho phép tải từ nguồn HTTPS; 16 tham chiếu HTTP bắt buộc phải có cache local xác minh hoặc chấp nhận thiếu).
3. **Tạo `C:/private/c08-kaggle-approval.json`** với `provider_permitted: true`, `run_approval_ref`, `data_approval_ref`, và đúng `cohort_sha256` + `media_sha256` của snapshot vừa freeze.
4. **Đóng gói lại bundle mới từ commit `1e9e2a1`** (không tái sử dụng bundle/checkpoint cũ tạo trước `1e9e2a1` vì thiếu `media_cohort`, `ticket`, `chunk_boundaries` và chữ ký SQLite mới).
5. **Tài khoản & phiên Kaggle Private GPU T4 (Single GPU)** còn quota, bật Internet để cài package/tải trọng số công khai (Hugging Face + ModelScope) và giữ nguyên môi trường đã pin cho cả hai arm `v1` và `v2`.

---

## 4. Checklist Thực Thi Tối Giản Cho PO (Windows PowerShell)

> Chạy từ thư mục gốc repo ở commit `1e9e2a1` (tương thích cả **PowerShell 5.1** và **PowerShell 7**).

### Bước 1 — Khai báo đường dẫn & kiểm tra inventory (1.089 media)
```powershell
$env:PYTHONPATH = "src"
$c08 = "runtime/c08-po-final"
$cohort = "$c08/cohort.json"
$labels = "runtime/c08-473fd29/po-labels-v1.json"
$media = "C:/private/c08-media"
$scope = "C:/private/c08-media-scope.json"
$snapshot = "$c08/media-gpu.json"
$bundle = "$c08/kaggle-bundle-final"
$dataset = "$c08/kaggle-dataset-final"
$approval = "C:/private/c08-kaggle-approval.json"

New-Item -ItemType Directory -Force $media | Out-Null
# Chỉ chạy nếu chưa có $cohort (trên máy có legacy/private và file reviewed):
# python -X utf8 -m verification.c08.benchmark prepare --source-dir legacy/private --reviewed "C:/Users/Admin/Downloads/Product_Classifier_Benchmark_600_Reviewed_2_labels.xlsx" --po-labels $labels --out-dir $c08

python -X utf8 -m verification.c08.benchmark media-inventory --cohort $cohort --out "$c08/media-inventory.json"
(Get-FileHash $cohort -Algorithm SHA256).Hash.ToLowerInvariant()
```
- **Kiểm tra**: Điền SHA-256 của `cohort.json` vừa in vào `C:/private/c08-media-scope.json`.

### Bước 2 — Đóng băng snapshot media & kiểm tra độ phủ
```powershell
# Bỏ --fetch-missing nếu chỉ dùng cache local offline
python -X utf8 -m verification.c08.benchmark freeze-media --cohort $cohort --scope $scope --media-dir $media --fetch-missing --out $snapshot
(Get-FileHash $snapshot -Algorithm SHA256).Hash.ToLowerInvariant()

# Thống kê coverage (chạy được cả PowerShell 5.1 và 7)
python -X utf8 -c "import json, collections; d=json.load(open(r'$snapshot', encoding='utf-8'))['entries']; print(collections.Counter('available' if v['status']=='available' else v['reason'] for v in d.values()))"
```
- **Kiểm tra**: Điền SHA-256 của `cohort.json` và `media-gpu.json` vào `C:/private/c08-kaggle-approval.json` (cùng mã phê duyệt thật và `"provider_permitted": true`).

### Bước 3 — Đóng gói bundle local & tạo file `.tar` để upload Kaggle Private Dataset
```powershell
python -X utf8 -m verification.c08.gpu_bundle --cohort $cohort --media $snapshot --media-dir $media --approval $approval --out $bundle
if ($LASTEXITCODE -ne 0) { throw "C08 pack failed" }
New-Item -ItemType Directory $dataset -ErrorAction Stop | Out-Null
tar.exe -cf "$dataset/c08-bundle.tar" -C $bundle .
if ($LASTEXITCODE -ne 0) { throw "C08 archive failed" }
```
- **Thao tác thủ công**: Upload duy nhất `$dataset/c08-bundle.tar` thành **Kaggle Dataset ở chế độ Private**.

### Bước 4 — Đặt lượt qua Attempt Ledger & chạy Kaggle (`v1` trước, `v2` sau)
```powershell
$ledgerBundle = "$bundle/bundle.json"
$arm = "v1"   # Sau khi xong v1, đổi thành "v2" và lặp lại quy trình y hệt

# Lượt đầu tiên (cố định ngân sách chunk cho CẢ HAI arm: 150 hoặc 600)
python -X utf8 -m verification.c08.attempt_ledger --bundle $ledgerBundle reserve $arm --max-rows 150
```
- Copy nguyên chuỗi JSON ticket in ra dán vào cell Kaggle trong `verification/c08/GPU_RUNBOOK.md` (dòng 80–110), gắn Kaggle Dataset private (và gắn output lượt trước vào `resume_dir` từ lượt 2 trở đi), chạy trên **GPU T4 Single**, bật **Pin to original environment**.
- Khi lượt kết thúc, tải thư mục output private về `$c08/attempts/<ten-output-cua-ticket>` và xác nhận vào ledger:
```powershell
$attempt = "$c08/attempts/REPLACE_WITH_TICKET_OUTPUT"
$attemptSha = "PASTE_ATTEMPT_SHA256_FROM_WORKER"
python -X utf8 -m verification.c08.attempt_ledger --bundle $ledgerBundle accept $arm --output $attempt --sha256 $attemptSha
if ($LASTEXITCODE -ne 0) { throw "C08 checkpoint was not accepted" }

# Nếu còn PARTIAL thì đặt lượt tiếp theo:
python -X utf8 -m verification.c08.attempt_ledger --bundle $ledgerBundle reserve $arm
```
- *(Nếu một phiên Kaggle bị ngắt trước lúc xuất kết quả, xác nhận phiên đã dừng hẳn rồi chạy `python -X utf8 -m verification.c08.attempt_ledger --bundle $ledgerBundle release $arm --reservation <ID> --confirmed-stopped` trước khi `reserve` lại.)*

### Bước 5 — Nhập kết quả hoàn tất & chấm điểm local
- Lưu `predictions.json` của lượt `COMPLETED` cho hai arm vào `$c08/v1-gpu.json` và `$c08/v2-gpu.json`, ghi lại `predictions_sha256` từ log worker của từng arm:
```powershell
$v1Sha = "PASTE_V1_PREDICTIONS_SHA256_FROM_WORKER"
$v2Sha = "PASTE_V2_PREDICTIONS_SHA256_FROM_WORKER"
python -X utf8 -m verification.c08.benchmark evaluate --cohort $cohort --po-labels $labels --gpu-bundle $ledgerBundle --v1 "$c08/v1-gpu.json" --v1-sha256 $v1Sha --v2 "$c08/v2-gpu.json" --v2-sha256 $v2Sha --out "$c08/comparison-gpu.json"
```
- Kết quả cuối cùng nằm tại `$c08/comparison-gpu.json` (gồm `label_sets.po_confirmed`, `historical_v1_vs_v2.po_confirmed`, phân tầng `media_cohorts`, `failed_by_cause`, `paired_classified.excluded` theo trọng số và `runs.timing`).
