# R02 · Kiểm toán Độc lập Trước Phát hành Cuối (Final Release Audit)

- **Mã tác vụ:** `R02` (Independent Final Release Audit — Antigravity QA)
- **Nhánh kiểm toán:** `qa/r02-final-release-audit`
- **Commit gốc được kiểm toán:** `3344fe4a014ae97e14bcba1b82a887e92ce0ba82` (R01)
- **Nhánh `main` tại thời điểm kiểm toán:** `4f90976810ddd695097bd1baeda5991055b4e42e`
- **Engine được chọn cho Phase 7:** V2 Baseline (`v2-po-direction-1`), 1 GPU logic (`CUDA:0`), `candidate=None`
- **Môi trường kiểm toán:** Windows, Python `3.12.6`, pytest `8.4.2`, worktree sạch `Product-Classifier-V2-Anti` (đọc chỉ-đọc các artifact nghiên cứu nội bộ tại `Product-Classifier-V2-Codex/runtime/`, không sửa đổi bất kỳ artifact nào).
- **Quy ước trạng thái:** `PASS` | `FAIL` | `BLOCKED` | `NOT TESTED`

---

## 1. Kết luận Tổng thể (Executive Verdict)

| Hạng mục kiểm toán | Trạng thái | Tóm tắt bằng chứng |
|---|---|---|
| Đóng gói nghiên cứu R01 & lựa chọn engine V2 Baseline | **PASS** | 6/6 SHA-256 báo cáo C08–C10, SHA-256 H03 report & lock, ledger receipts, SQLite `PRAGMA integrity_check`, và tái chạy `verification.holdout.evaluate` khớp 100%. Quyết định giữ V2 Baseline tuân thủ đúng cổng đã khóa. |
| Tính độc lập nhãn người của Holdout H03 (G6) | **BLOCKED** | Nhãn H03 có nguồn `ai_generated_unreviewed` (`independent_annotators=0`, `po_review_reference=null`, 0 khác biệt giữa `label-A.xlsx` và `label-B.xlsx`). Chưa có nhãn người độc lập; các mục tiêu nghiên cứu Recall ≥ 80%, F1 ≥ 84%, Coverage ≥ 88,05% chưa đạt. Cần PO ký chấp nhận ngoại lệ G6 bằng văn bản. |
| Hợp đồng phân loại nhị phân (`PER`/`FIX` + `FAILED` kỹ thuật) | **PASS** | Đã xác minh trên cả 6 lớp (Engine/Policy V2, API/Worker C05, Local UI, SQLite/Checkpoint, IO/Export, Tài liệu). `UNABLE_NO_MEDIA` chỉ tồn tại trong `verification/holdout/` (0 lần xuất hiện trong `src/`). |
| 2 ca lỗi A07 lưu trữ (`runtime/c08-final-qa`) | **PASS (Không chặn phát hành)** | Cả 2 ca thuộc bản snapshot A07 cũ trước commit `1e9e2a1` (lỗi do hợp đồng `chunk_rows` cố định và bắt buộc trường `media_cohort` được cố ý siết chặt sau A07). Bản cập nhật `test_a07_updated_contract.py` đạt 5/5. |
| Bộ kiểm thử offline chính thức (`tests/`) | **FAIL (1 lỗi CRLF Windows) / PARTIAL (thiếu `legacy/private/`)** | Trên worktree sạch: 132/133 ca không phụ thuộc `legacy/private/` đạt; **1 ca FAIL** (`test_performance_qa.py::test_notebook_is_reproducible_and_standalone` do `core.autocrlf=true` trên Windows, thiếu `.gitattributes`); 103 ca phụ thuộc `legacy/private/` chưa chạy được trong worktree sạch (`NOT TESTED` tại worktree này, không tính là đạt). |
| Luồng vận hành production đầu-cuối (G5) | **BLOCKED / NOT TESTED** | Đường synthetic GPU C07 (2/6 → 6/6) đã đạt; nhưng **`production_https_media`** (media HTTPS thật qua allowlist/redirect) và **`ui_to_remote`** (UI thật → Kaggle C05 → artifact → 5 export) là **`NOT TESTED`**. |
| Đóng gói và cài đặt Windows (G7) | **BLOCKED** | Hiện chỉ có `scripts/launch_local_ui.bat` phụ thuộc checkout developer + Python trên `PATH`, lưu cấu hình/job tương đối theo thư mục hiện hành (`runtime/local_ui`), thiếu `[project.dependencies]`, chưa có gói phát hành có phiên bản, chưa kiểm trên máy sạch và chưa có quy trình nâng cấp/rollback. |
| An toàn merge `main` → `3344fe4` | **PASS (có điều kiện)** | Quan hệ tổ tiên tuyến tính sạch (9 commit fast-forward), không rò rỉ dữ liệu riêng vào Git, `quality_v21` không thể kích hoạt từ đường production. Chỉ merge sau khi PO duyệt R02. |

> **Phán quyết phát hành:** **CHƯA ĐƯỢC PHÁT HÀNH (`BLOCKED` tại G5, G6, G7).** Giai đoạn nghiên cứu AI đã đóng sạch và trung thực (**R01 `PASS`**), lõi kỹ thuật offline và hợp đồng nhị phân đạt chuẩn (**`PASS`**), nhưng còn các chặn phát hành vận hành/đóng gói bắt buộc phải hoàn tất trong **R03** và **R04** trước khi ký G7.

---

## 2. Bằng chứng Kiểm chứng Độc lập (R01, V1, C08, C09, C10, H03)

Tất cả kiểm tra bên dưới được chạy cục bộ ở chế độ chỉ-đọc trên `C:/Users/Admin/Product-Classifier-V2-Codex/runtime/`, không sửa đổi artifact gốc.

### 2.1. Đối chiếu SHA-256 các báo cáo tổng hợp lịch sử (6/6 `PASS`)

| Báo cáo cục bộ | SHA-256 ghi trong R01 | Đối chiếu độc lập | Trạng thái |
|---|---|---|---|
| C08 paired GPU (`c08-po-final/comparison-gpu.json`) | `bad226a4e5a7bf2f5765a54495a5aeebce6420ef4314441a832b9170e5b5ecd8` | Khớp từng byte | **PASS** |
| C09 A challenge (`c09/v2-A-challenge.json`) | `2856e28a17495414de63919af85b859f6b0f7c92cf6f38c6fecbd10b22f68194` | Khớp từng byte | **PASS** |
| C09 B challenge (`c09/v2-B-challenge.json`) | `fc5bad021f7b856050e986802ff63a165a369c289cceb8401494878106a11ac7` | Khớp từng byte | **PASS** |
| C09 C challenge (`c09/v2-C-challenge.json`) | `544d2054fe2393585ea529edb1955a325badcf0237a70d421e430febfc06d980` | Khớp từng byte | **PASS** |
| C09 B 600 (`c09/v2-B-full.json`) | `67b4313a91c0df40f30b86a5187aced27f1ad5177368c5d00ad476f0aa2bd4d3` | Khớp từng byte | **PASS** |
| C10 B2 600 (`c10/b2-vs-b-v2.json`) | `11c3a9ef8b063ca1478566dbecd722761d04b5a8096ae02fd336f81066f5afca` | Khớp từng byte | **PASS** |

### 2.2. Đối chiếu số liệu gốc C08, C09, C10 (`PASS`)

- **C08 (600 dòng, nhãn PO xác nhận):**
  - V1 replay: weighted conditional Acc/Prec/Rec/F1 = `79.4976% / 99.0279% / 33.1803% / 49.7060%`, weighted all-cohort Acc = `73.6281%`, raw coverage = `93.50%` (39 failed: TP=138, FP=2, FN=120, TN=301), processing = `8,200.54s`, setup = `127.91s`. Khớp R01.
  - V2 Baseline: weighted conditional Acc/Prec/Rec/F1 = `84.5775% / 93.7084% / 53.4252% / 68.0523%`, weighted all-cohort Acc = `78.3422%`, raw coverage = `94.00%` (36 failed: TP=192, FP=7, FN=69, TN=296), processing = `3,842.53s` (`6.4042 s/dòng`), setup = `135.33s`. Khớp R01.
- **C09 Challenge (95 dòng):**
  - V2 tham chiếu: `50.78% / 40.18% / 8.42% / 13.93%` (`97.89%` coverage).
  - A: `61.70% / 73.07% / 26.87% / 39.29%` (`100%` coverage).
  - B: `70.83% / 97.88% / 37.57% / 54.30%` (`100%` coverage).
  - C: `67.98% / 97.47% / 31.39% / 47.49%` (`100%` coverage). Khớp R01.
- **C09 B full 600 & C10 B2 full 600:**
  - Candidate B (`v2.1-b-1`): weighted conditional `86.1797% / 99.5787% / 55.0736% / 70.9225%`, weighted all-cohort Acc/Rec = `80.1973% / 53.8782%`, raw coverage = `94.33%` (TP=181, FP=1, FN=80, TN=304, 34 failed), processing = `3,476.86s` (`5.7948 s/dòng`). Khớp R01.
  - Candidate B2 (`v2.1-b2-1`): đạt 2/6 cổng (`precision ≥ 95%`, `speed`), trượt 4/6 cổng (`raw_coverage_not_reduced`, `weighted_all_cohort_accuracy_not_reduced`, `weighted_all_cohort_recall_not_reduced`, `weighted_conditional_f1_exceeds_B`); `holdout_candidate = "B"`. Khớp R01.

### 2.3. Kiểm chứng Độc lập H03 (`PASS` về toàn vẹn kỹ thuật, `BLOCKED` về nguồn gốc nhãn)

| Kiểm tra H03 (`runtime/h01-private-final/`) | Kết quả độc lập | Trạng thái |
|---|---|---|
| `h03-report.json` SHA-256 | `55dd4c5d5259f74f684f6e2ef8172d438d87867f07541387509eda5ccd3f2520` (khớp R01) | **PASS** |
| `lock.json` SHA-256 (`verify_lock()`) | `09b283a3e53b12b7774bc17759cfe89c733cd41977a5b514f081933ef43e2741` (khớp R01) | **PASS** |
| Ledger `h03-gpu-bundle/attempt-ledger.json` | Đúng 1 lượt chấp nhận mỗi arm, `pending=null`, `released=[]`, `bundle_sha256=f3bb58b1...308038`, `row_count=200`, `max_rows=200`. | **PASS** |
| Arm `v2` (`v2-output/`) | Receipt `c08-v2-a1-3cd7f91286cf`, `checkpoint.sqlite3` SHA-256 `eeffbf2b...2f227d1` khớp `attempt.json` & ledger; `PRAGMA integrity_check=[["ok"]]`; `job=1, results=200`; phân bổ `64 PER / 102 FIX / 34 failed` khớp `predictions.json` (200 dòng). | **PASS** |
| Arm `v2-B` (`b-output/`) | Receipt `c08-v2-B-a1-e68d17567f95`, `checkpoint.sqlite3` SHA-256 `04c092f5...39b7bdf5` khớp `attempt.json` & ledger; `PRAGMA integrity_check=[["ok"]]`; `job=1, results=200`; phân bổ `54 PER / 113 FIX / 33 failed` khớp `predictions.json` (200 dòng). | **PASS** |
| Tái chạy `verification.holdout.evaluate()` | Tái tính độc lập toàn bộ số liệu, 2.000 bootstrap phân tầng, khoảng tin cậy 95%, nhóm leakage và cổng: **khớp 100% (`recomputed == h03_report`)**. | **PASS** |
| Cổng khóa H03 cho Candidate B | `precision=True` (`97.98%`), `inference_failure_rate=True` (`0/200`), `accuracy_not_below_v2=False` (`89.07%` vs `90.52%`), `f1_not_below_v2=False` (`73.95%` vs `78.55%`), `processing_speed=False` (`4.9027s` < cận dưới `5.0s`). Kết quả: **`operational_screen_pass=False`**. | **PASS** |
| Nguồn gốc nhãn `labels.json` & workbook | `mode="ai_assisted_reference"`, `status="ai_generated_unreviewed"`, `independent_annotators=0`, `po_review_reference=null`. Phân bổ: `75 PER / 92 FIX / 33 UNABLE_NO_MEDIA`. Đối chiếu theo `Holdout_ID` giữa `label-A.xlsx` và `label-B.xlsx`: **0/200 dòng khác biệt** (chỉ đảo thứ tự hàng). | **BLOCKED (G6)** |

---

## 3. Các Phát hiện và Điểm Cần Lưu ý Đối với R01

1. **Độ trung thực số liệu của R01 (`PASS`):** Không phát hiện sai lệch số học nào giữa `R01_RESEARCH_CLOSEOUT.md` và các tệp JSON/SQLite gốc. R01 đã trung thực báo cáo nguồn nhãn `ai_generated_unreviewed`, khoảng tin cậy 95% của chênh lệch `B − V2` chứa 0 (Accuracy `[-5.90, +2.70]`, F1 `[-17.14, +7.36]`), và việc giữ V2 Baseline tuân thủ đúng cổng đã khóa.
2. **Chưa có xác nhận holdout bằng nhãn người độc lập (`BLOCKED` tại G6):** Vì nhãn H03 là nhãn AI chưa qua PO duyệt và 2 workbook giống hệt nhau theo `Holdout_ID`, H03 **chưa cấu thành kiểm chứng chất lượng độc lập bằng nhãn người**. Ngoài ra, trên cả C08 (nhãn PO) và H03 (nhãn AI tham chiếu), V2 Baseline đều dưới các mục tiêu nghiên cứu `PROJECT_SPEC` về weighted recall (≥ 80%), weighted F1 (≥ 84%), và trên H03 có submitted coverage dưới 88,05% (`83.00%` raw / `76.96%` weighted do 33/200 sản phẩm không tải/giải mã được media). Do không chạy thêm nghiên cứu AI, PO phải ký văn bản chấp nhận ngoại lệ G6 rõ ràng trước G7.
3. **Lỗi tái sinh notebook theo line-ending trên Windows (`FAIL` — Minor, `P1`):** Khi chạy `pytest` trên Windows với `git config core.autocrlf=true` và repo không có tệp `.gitattributes`, `tests/parity/test_performance_qa.py::test_notebook_is_reproducible_and_standalone` thất bại (`b'\n' != b'\r'`) vì Git checkout `verification/c04/notebook.ipynb` thành CRLF còn generator xuất LF. R01 báo 240/240 pass trong worktree Codex (nơi tệp `.ipynb` đang có LF), nhưng kiểm tra tái sinh trên Windows checkout mới sẽ fail nếu không chuẩn hóa `.gitattributes` (`*.ipynb text eol=lf`).
4. **Phụ thuộc `legacy/private/` trong `tests/` (`NOT TESTED` trên worktree sạch):** 103/240 ca kiểm thử trong `tests/audit/test_c01.py` (16 ca) và một phần `tests/parity/` (87 ca: `test_adapters.py`, `test_checkpoint_engine.py`, `test_classification.py`, `test_dataset_media.py`, `test_kaggle_kit.py`, `test_remote_backend.py`) đọc trực tiếp notebook gốc tại `legacy/private/Product_Classifier_Kaggle_Qwen35_Multivision_FIXED.ipynb`. Trong worktree sạch không chứa dữ liệu riêng, 103 ca này báo `ERROR`/`FAILED` (`FileNotFoundError`) thay vì `SKIPPED` có điều kiện rõ ràng. Theo quy tắc QA, các ca này được ghi nhận là **`NOT TESTED` trên worktree sạch**, không được tính là đạt.
5. **Lỗi hiển thị tiếng Anh rò rỉ trên 2 nhánh lỗi UI (`P2` — Minor UX):** Trong `src/product_classifier/local_ui.py` (dòng 1400 cho nút bắt đầu `startEngineBtn` và dòng 1441 cho nút tiếp tục `resumeEngineBtn`), backend đã trả `user_message_vi` đã Việt hóa (`local_ui.py:1737,1776`), nhưng mã JavaScript lại hiển thị `data.error` / `err.error` (chuỗi tiếng Anh thô) thay vì `data.user_message_vi || data.error`.

---

## 4. Điều tra Nguyên nhân Gốc 2 Ca Lỗi A07 Lưu trữ (`PASS` — Không chặn phát hành)

- **Lệnh tái hiện:**
  ```powershell
  $env:PYTHONPATH = "src;."; python -X utf8 -m pytest -v "C:/Users/Admin/Product-Classifier-V2-Codex/runtime/c08-final-qa" --tb=short
  ```
- **Kết quả:** **8 passed, 2 failed, 0 skipped** (`6.51s`). Toàn bộ 5/5 ca trong `test_a07_updated_contract.py` đều **PASS**; 2 ca lỗi nằm hoàn toàn trong tệp lưu trữ cũ `test_a07_original.py` (ngoài Git, được chụp trước commit sửa lỗi A07 `1e9e2a1`):

| Ca kiểm thử (`test_a07_original.py`) | Dòng & assertion chính xác | Ngoại lệ thực tế | Phân loại | Chặn phát hành? |
|---|---|---|---|---|
| `test_v1_and_v2_resume_preserve_failed_rows_and_block_cross_arm_or_duplicate` | Dòng 372: gọi lượt 1 với `max_rows=1`, sau đó gọi lượt resume với `max_rows=2`. | `ValueError: Resume requires a matching partial checkpoint` tại `verification/c08/gpu_worker.py:66`. | **Ca kiểm thử lỗi thời (Obsolete test)** — Commit `1e9e2a1` (khắc phục A07 `MAJOR-03`) cố ý khóa `chunk_rows=max_rows` cố định trong `identity` để chống lệch ranh giới chunk khi resume. | **Không** |
| `test_prediction_rows_and_evaluate_enforce_strict_reconciliation` | Dòng 416: truyền mảng `valid_rows` tổng hợp thiếu khóa `media_cohort`. | `ValueError: Invalid or duplicate inference record` tại `verification/c08/predictions.py:31`. | **Ca kiểm thử lỗi thời (Obsolete test)** — Commit `1e9e2a1` (khắc phục A07 `MAJOR-01`) cố ý bắt buộc mọi bản ghi suy luận phải có `media_cohort in MEDIA_COHORTS`. | **Không** |

- **Kết luận:** Cả hai lỗi đều thuộc bộ test nghiên cứu C08 cũ đã bị thay thế bởi `tests/fixture_checks/test_c08_audit_qa.py` và `test_a07_updated_contract.py`, không chạm mã nguồn production `src/`, và **không chặn phát hành**.

---

## 5. Kiểm toán Hợp đồng Phân loại Nhị phân (`PASS`)

| Lớp hệ thống | Tệp nguồn đã kiểm tra | Hợp đồng xác minh | Trạng thái |
|---|---|---|---|
| **1. Policy & Engine V2** | `src/product_classifier/policy_v2.py`, `src/product_classifier/classifier_v2.py`, `src/product_classifier/engine_v2.py` | `parse_assessment()` chỉ nhận `classification in ("PER", "FIX")`; không có nhãn thứ 3; `needs_review` là cờ boolean độc lập; khi không có suy luận hợp lệ (`chosen is None`), `status="failed"`, `classification=None`, `confidence=None`, `needs_review=True`. Không biến lỗi thành `FIX`. | **PASS** |
| **2. API & Worker Production (C05)** | `src/product_classifier/production.py`, `src/product_classifier/production_artifacts.py`, `src/product_classifier/production_worker.py` | `_valid_result()` (`production_artifacts.py:30-42`) bắt buộc `(status=="failed" and label is None and conf is None)` hoặc `(status=="completed" and label in ("PER","FIX") and 0<=conf<=1)`. Trạng thái vòng đời `FAILED` nằm ở mức job/attempt, tách biệt hoàn toàn với nhãn sản phẩm. | **PASS** |
| **3. Giao diện Local UI** | `src/product_classifier/local_ui.py`, `src/product_classifier/ui_backend.py` | Hiển thị rõ: `Cá nhân hóa (PER)`, `Cố định (FIX)`, `Lỗi xử lý (FAILED)`. Chế độ thử nghiệm (giả lập) tách biệt khỏi nút `Phân loại bằng AI thật`. Bộ đếm chỉ cập nhật từ artifact đã xác minh (`null` → `—` khi chưa có artifact). | **PASS** |
| **4. SQLite & Checkpoints** | `src/product_classifier/engine_v2.py`, `src/product_classifier/production_artifacts.py` | `inspect_checkpoint()` mở read-only `immutable=1`, bật `PRAGMA trusted_schema=OFF`, kiểm `PRAGMA integrity_check == [("ok",)]`, đối chiếu `engine_signature`, `input_sha256`, độ bảo toàn dòng (`len(results)==len(rows)` khi `COMPLETED`), và xác minh `classification == record["classification"]`. | **PASS** |
| **5. Nhập & Xuất tệp (IO)** | `src/product_classifier/io.py` | `prepare_export_rows()` từ chối bất kỳ dòng `completed` nào ngoài `("PER", "FIX")` và từ chối dòng `failed` nếu `classification` khác `None`/`""`. Xuất 5 tệp nguyên tử: `Personalized.csv`, `Fixed.csv`, `Failed.csv` (cột `classification` rỗng), `Combined.csv`, `Combined.xlsx`, bảo toàn `PER + FIX + failed = total`, giữ 6 trường gốc theo `row_index` và `sanitize_cell()` chống formula injection. | **PASS** |
| **6. Tài liệu & Tách biệt `UNABLE_NO_MEDIA`** | `CLASSIFICATION_POLICY.md`, `docs/LOCAL_UI_GUIDE.md`, `docs/engineering/C05_CONTRACT.md`, `verification/holdout/blind.py` | Grep toàn bộ `src/` xác nhận **`UNABLE_NO_MEDIA` có 0 lần xuất hiện trong mã production**. Trạng thái này chỉ nằm trong `verification/holdout/blind.py:16` để đánh dấu mẫu không thể gán nhãn tham chiếu trong H03. Tài liệu nhân viên và hợp đồng C05 nhất quán 100%. | **PASS** |

---

## 6. Bảng Sẵn sàng Luồng Vận hành Production

| Bước luồng vận hành | Bằng chứng đã chạy thật | Bằng chứng offline / giả lập | Khoảng trống thực tế | Trạng thái |
|---|---|---|---|---|
| **1. Nhập CSV/XLSX & Validate** | PO đã kiểm thử Demo UI 6 dòng (A03/A05/A06). | `tests/io/test_io.py` + `tests/ui/test_local_ui.py` (CSV `;`/`,`, UTF-8 BOM, XLSX, lỗi thiếu cột, trùng nội dung, giới hạn 15 MiB). | Chưa kiểm nhập tệp CSV & XLSX production được duyệt trên máy Windows đích sạch. | **PASS (Offline) / NOT TESTED (Máy đích)** |
| **2. Bắt đầu phân loại từ UI (`Phân loại bằng AI thật`)** | Chưa có lượt chạy thật từ nút UI tới Kaggle C05. | `tests/ui/test_local_ui.py` kiểm nối UI → `C05ProductionEngineAdapter` → `ProductionBackend` với CLI giả lập; khóa chống gửi trùng (`_submission_lock`). | Đường **`ui_to_remote`** chưa từng chạy end-to-end với Kaggle thật. | **NOT TESTED (Live UI-to-Remote)** |
| **3. Xử lý GPU từ xa (Worker C05, 1 GPU `CUDA:0`)** | **C07 synthetic GPU thật đã PASS** (6 dòng: 2/6 → checkpoint → resume → 6/6; 1 PER, 4 FIX, 1 FAILED; khớp SHA-256 checkpoint cha). H03 chạy 200/200 trên Tesla T4 `CUDA:0`. | `tests/parity/test_production_backend.py`, `test_final_verification.py`. | Đã xác minh đường worker C05 trên GPU thật với dữ liệu synthetic đóng băng; cần xác minh với tải media HTTPS thật. | **PASS (Synthetic GPU) / NOT TESTED (Live HTTPS)** |
| **4. Tải Media HTTPS thật theo Allowlist (`ApprovedMedia`)** | Chưa chạy trên mạng HTTPS thật tới domain sản phẩm được duyệt. | `tests/parity/test_production_backend.py` kiểm từ chối HTTP, host lạ, redirect ngoài allowlist, IP nội bộ/private, userinfo, giới hạn byte bằng socket/HTTP mock. | **`production_https_media`** là `NOT TESTED` (gồm design nhiều ảnh `\|`, fallback thumbnail, redirect hợp lệ/không hợp lệ, lỗi 403/404/timeout thực tế). | **NOT TESTED (Blocker P0)** |
| **5. Theo dõi tiến độ & trạng thái `UNKNOWN`** | C07 xác minh qua CLI `poll`/`fetch`. | `tests/ui/test_local_ui.py` kiểm `STARTING/RUNNING/UNKNOWN/INTERRUPTED/COMPLETED`, không bịa tiến độ, không tự gửi lại khi `UNKNOWN`. | Chưa xác minh chu kỳ poll 30–60s thực tế trên trình duyệt khi Kaggle đang `QUEUED`/`RUNNING`/`OUTPUT_READY`/`UNKNOWN`. | **PASS (Offline) / NOT TESTED (Live)** |
| **6. Checkpoint, Resume & Khôi phục sau tắt ứng dụng** | C07 GPU thật chứng minh 2/6 → 6/6 và giữ nguyên prefix đã commit. | `tests/ui/test_local_ui.py` kiểm phục hồi từ đĩa sau restart, chống export stale qua `.export_manifest.json`, chống duplicate submit/resume. | Chưa diễn tập tắt/mở lại UI thật giữa phiên `PARTIAL` rồi bấm `Tiếp tục phiên` trên Kaggle thật. | **PASS (Offline + C07 CLI) / NOT TESTED (UI Live)** |
| **7. Xuất 5 tệp kết quả & đối chiếu** | C07 sinh đủ 5 tệp khớp 6/6 dòng. | `tests/io/test_io.py` kiểm conservation, partial export, formula escaping, UTF-8 BOM, XLSX round-trip. | Chưa mở kiểm tra 5 tệp sinh từ lượt **`ui_to_remote`** trên Excel Windows thực tế (tiếng Việt, cột rỗng của `Failed.csv`, 6 trường gốc). | **PASS (Offline + C07) / NOT TESTED (Live UI)** |
| **8. Cấu hình Quản trị viên 1 lần & Xác thực** | Không có token trong repo; `kaggle.json` quản lý ngoài ứng dụng. | `tests/ui/test_local_ui.py` kiểm thiếu config, `provider_permitted=false`, `humanize_error_vi()`. | Chưa kiểm xử lý lỗi thực tế khi token Kaggle hết hạn/401, hết quota GPU tuần, hoặc domain ảnh bị chặn trên môi trường đích. | **PASS (Offline) / NOT TESTED (Live)** |

---

## 7. Đánh giá Sẵn sàng Đóng gói Windows (G7 — `BLOCKED`)

Kiểm tra trực tiếp `pyproject.toml`, `scripts/launch_local_ui.bat`, `docs/LOCAL_UI_GUIDE.md`, và `src/product_classifier/local_ui.py` cho thấy ứng dụng **chưa sẵn sàng giao máy nhân viên Windows sạch**:

| Tiêu chí Windows Release | Hiện trạng trong repo | Mức độ rủi ro | Trạng thái |
|---|---|---|---|
| **Khai báo phụ thuộc runtime** | `pyproject.toml` **không có `[project.dependencies]`** (`openpyxl` chỉ nằm trong `[project.optional-dependencies].parity`; `kaggle` CLI không được khai báo/ghim phiên bản); không có lockfile cho máy Windows local UI; không có `[project.scripts]` entry point. | Cao — nhân viên cài gói chuẩn sẽ thiếu `openpyxl` (hỏng nhập/xuất `.xlsx`) và thiếu `kaggle` CLI. | **FAIL** |
| **Khởi chạy (`launch_local_ui.bat`)** | `scripts/launch_local_ui.bat` đặt `PYTHONPATH=%ROOT%\src`, gọi trực tiếp lệnh `python` trên `PATH` hệ thống và hardcode cổng `8501` không kiểm tra xung đột cổng hay trạng thái khởi động server (chỉ `timeout /t 2` rồi mở browser). | Cao — phụ thuộc môi trường developer (Python 3.12+ trên `PATH` + checkout mã nguồn). | **BLOCKED** |
| **Lưu trữ bền vững Job & Config** | `local_ui.py:1836-1847` mặc định `--work-dir runtime/local_ui` và `--admin-config runtime/local_ui/admin_config.json` theo đường dẫn **tương đối với thư mục hiện hành (CWD)**. | Cao — nếu cài vào `C:\Program Files\...` sẽ lỗi quyền ghi; nếu nâng cấp/ghi đè thư mục ứng dụng có nguy cơ mất toàn bộ lịch sử job, checkpoint và `admin_config.json`. Cần chuyển mặc định sang thư mục dữ liệu ngoài gói (vd. `%LOCALAPPDATA%\ProductClassifierV2\`). | **FAIL** |
| **Quản lý Credential & Phê duyệt** | Dùng `%USERPROFILE%\.kaggle\kaggle.json` ngoài repo và `admin_config.json` một lần. Không lộ bí mật ra UI/Git. | Trung bình — cần hướng dẫn ACL phân quyền đọc tệp Windows rõ ràng và quy trình luân chuyển token. | **PASS (Thiết kế) / NOT TESTED (ACL thực tế)** |
| **Cài đặt lần đầu, Nâng cấp & Rollback** | Chưa có gói phát hành có phiên bản (installer/portable ZIP + wheelhouse + manifest SHA-256), chưa có quy trình nâng cấp giữ nguyên dữ liệu job/config và rollback về phiên bản trước. | Cao — chặn trực tiếp cổng G7 (`ACCEPTANCE_CRITERIA.md`). | **BLOCKED** |
| **Kiểm thử trên máy Windows sạch** | Chưa có bằng chứng cài đặt và chạy trên máy Windows không có checkout developer/venv sẵn. | Cao — chặn trực tiếp cổng G7. | **NOT TESTED** |

---

## 8. Đánh giá An toàn Merge (`main` vs `3344fe4`)

- **Quan hệ nhánh (`git merge-base main HEAD`):**
  - `main`: `4f90976810ddd695097bd1baeda5991055b4e42e`
  - `HEAD` (`qa/r02-final-release-audit` / R01): `3344fe4a014ae97e14bcba1b82a887e92ce0ba82`
  - **Kết quả:** `main` là tổ tiên tuyến tính trực tiếp (**9 commit fast-forward sạch**, 38 tệp thay đổi, `+4,355 / -528` dòng).
- **Cách ly mã thử nghiệm (`quality_v21` / candidates A, B, C, B2) khỏi đường Production (`PASS`):**
  - Đã rà toàn bộ tham chiếu `candidate` và `quality_v21` trong `src/` (`git grep -n "candidate\|quality_v21" src/`):
  - `ProductionConfig`, `ProductionBackend`, `production_worker.py`, `ui_backend.py`, và `local_ui.py` **không nhận, không lưu, không cấu hình và không truyền `candidate`**.
  - `production_worker.py:59,100` gọi `engine_config(job, work / "models")` với mặc định `candidate=None`.
  - `production_artifacts.py:125` gọi `inspect_checkpoint(db_path, job, rows, outcome)` với mặc định `candidate=None`.
  - `engine_v2.py:178` xóa khóa `"candidate"` khỏi `settings` khi `candidate=None`, bảo toàn nguyên vẹn fingerprint checkpoint của V2 Baseline (`v2-po-direction-1`).
  - *Lưu ý minh bạch:* `"quality_v21"` có mặt trong `WORKER_MODULES` (`src/product_classifier/production.py:25`) chỉ vì `classifier_v2.py:11` và `engine_v2.py:21` import tĩnh `RECOVERY_CODES`, `parse_candidate`, `CANDIDATES` khi nạp module — không mở đường kích hoạt candidate trong production.
- **Kiểm tra rò rỉ dữ liệu riêng vào Git (`PASS`):**
  - `git ls-files` xác nhận **0 tệp** thuộc các nhóm cấm (`.csv`, `.xlsx`, `.sqlite*`, `.jsonl`, `.pem`, `.key`, `.env`, `kaggle.json`, `legacy/private/`, `runtime/`).
  - `.gitignore` chặn đầy đủ các đường dẫn và phần mở rộng dữ liệu riêng/bí mật/model.
- **Khuyến nghị chiến lược Merge (KHÔNG thực hiện merge trong R02):**
  1. Giữ nguyên `main` cho tới khi PO duyệt báo cáo R02.
  2. Khi PO cho phép merge, sử dụng **fast-forward merge** từ commit đã review (hoặc nhánh tích hợp mới nếu `main` đã tiến), và trong đợt kỹ thuật R03/R04 bổ sung tệp `.gitattributes` (`*.ipynb text eol=lf`) để loại bỏ lỗi CRLF trên Windows checkout.
  3. Integrator (Codex) cập nhật `HANDOFF.md` và `TASK_BOARD.md` trung tâm sau khi PO duyệt R02.

---

## 9. Danh sách Các Điểm Chặn Phát hành Theo Thứ tự Ưu tiên

| Mức ưu tiên | Mã | Mô tả điểm chặn | Cổng liên quan |
|---|---|---|---|
| **P0 (Bắt buộc trước phát hành)** | `BLK-01` | Chưa thực thi nghiệm thu **`production_https_media`**: tải media HTTPS thật qua allowlist, redirect hợp lệ/bị chặn, nhiều ảnh design, thumbnail fallback và lỗi media thực tế trên worker C05. | **G5** |
| **P0 (Bắt buộc trước phát hành)** | `BLK-02` | Chưa thực thi nghiệm thu **`ui_to_remote`** end-to-end: nhân viên thao tác từ Local UI (`Phân loại bằng AI thật`) → Kaggle private job C05 → poll thực tế → tạo partial có chủ đích → tắt/mở lại UI → resume → tải và đối chiếu 5 tệp export trên Excel Windows. | **G5** |
| **P0 (Bắt buộc trước phát hành)** | `BLK-03` | PO chưa ký biên bản chấp nhận ngoại lệ **G6**: xác nhận giới hạn bằng chứng H03 (`ai_generated_unreviewed`, chưa có nhãn người độc lập) và chấp nhận mức chất lượng thực tế của V2 Baseline (Recall/F1/Coverage dưới mục tiêu nghiên cứu ban đầu) cho phạm vi sử dụng nội bộ. | **G6** |
| **P0 (Bắt buộc trước phát hành)** | `BLK-04` | Chưa có gói cài đặt Windows có phiên bản, lưu trữ job/config ngoài thư mục cài đặt (`%LOCALAPPDATA%`), phụ thuộc đầy đủ (`openpyxl`, `kaggle`), hướng dẫn cài/nâng cấp/rollback và bằng chứng chạy thành công trên **máy Windows sạch**. | **G7** |
| **P1 (Nên sửa trong R03/R04)** | `ISS-01` | Thiếu `.gitattributes` (`*.ipynb text eol=lf`) khiến `test_notebook_is_reproducible_and_standalone` bị `FAIL` trên Windows checkout với `core.autocrlf=true`. | Chất lượng CI/QA |
| **P1 (Nên sửa trong R03/R04)** | `ISS-02` | Tách biệt rõ hoặc gắn marker skip có điều kiện cho 103 ca phụ thuộc `legacy/private/` để suite chính thức trên worktree sạch báo phân tách minh bạch giữa ca thực thi và ca cần nguồn riêng. | Chất lượng CI/QA |
| **P2 (Hoàn thiện trải nghiệm)** | `ISS-03` | Sửa `src/product_classifier/local_ui.py:1400,1441` ưu tiên hiển thị `data.user_message_vi || data.error` thay vì chuỗi lỗi tiếng Anh thô khi nút bắt đầu/tiếp tục gặp lỗi 409/503. | UX Tiếng Việt |

---

## 10. Kế hoạch Nghiệm thu Tối thiểu Cho R03 và R04

*Nguyên tắc: Tái sử dụng toàn bộ bằng chứng offline + C07 synthetic GPU + R01 đã có; **không chạy thêm bất kỳ thí nghiệm hay tối ưu AI nào**.*

### Giai đoạn R03 — Nghiệm thu Vận hành Production & Chốt G5/G6 (1 đợt chạy thật gọn)
1. **Chuẩn bị quyền & cấu hình thật (Admin):** Tạo `admin_config.json` ngoài repo với `kaggle_owner`, `written_approval`, `provider_permitted=true`, `data_approval`, `media_hosts` (chỉ các domain HTTPS được duyệt), `qwen_devices=[0]` (1 GPU mặc định). Xác nhận `%USERPROFILE%\.kaggle\kaggle.json` hoạt động.
2. **Sửa nhỏ kỹ thuật trước khi đóng gói (tuỳ chọn cùng nhánh R03):** Thêm `.gitattributes` (`*.ipynb text eol=lf`) và sửa `local_ui.py:1400,1441` dùng `user_message_vi`.
3. **1 bộ kiểm thử vận hành nhỏ được cấp quyền (10–20 sản phẩm thật/được duyệt, có đủ ca đại diện):**
   - Gồm: sản phẩm có nhiều URL `designs` cách nhau bằng `|`, sản phẩm chỉ có `thumbnail`, 1 URL lỗi 404/403 hoặc hỏng, và 1 ca kiểm thử âm (URL ngoài allowlist hoặc redirect ra ngoài allowlist để xác nhận bị từ chối sạch).
   - Nhập 1 tệp `.csv` và 1 tệp `.xlsx` qua Local UI để xác minh validation tiếng Việt.
4. **Đi hết vòng đời **`ui_to_remote`** với 1 lượt dừng có chủ đích:**
   - Bấm **Phân loại bằng AI thật** (lượt 1 với giới hạn `max_rows` hoặc `max_seconds` tạo `PARTIAL`), kiểm tra trạng thái UI (`STARTING` → `RUNNING` → `INTERRUPTED`) và xác nhận UI không bịa số dòng khi chưa có artifact.
   - Đóng hẳn server Local UI, khởi động lại, xác minh danh sách phiên khôi phục hiển thị đúng tiến độ đã xác minh, không cho gửi trùng phiên mới.
   - Bấm **Tiếp tục phiên**, đợi hoàn tất (`COMPLETED`), xác minh `parent_checkpoint_sha256` và bảo toàn bản ghi lượt 1.
5. **Đối chiếu 5 tệp xuất & lỗi xác thực:**
   - Tải và mở `Personalized.csv`, `Fixed.csv`, `Failed.csv`, `Combined.csv`, `Combined.xlsx` trên Excel Windows; xác minh `PER + FIX + failed = tổng input`, `Failed.csv` có `classification` rỗng, giữ nguyên 6 trường gốc và tiếng Việt có dấu.
   - Kiểm tra nhanh 1 ca lỗi xác thực/cấu hình thiếu (không gửi job thật) để xác nhận thông báo tiếng Việt rõ ràng và log không lộ token/URL nhạy cảm.
6. **Chốt G5 & Ngoại lệ G6:** PO rà biên bản R03 và ký chấp nhận ngoại lệ G6 (về nguồn nhãn H03 và mức Recall/F1/Coverage thực tế của V2 Baseline).

### Giai đoạn R04 — Đóng gói Windows & Nghiệm thu Máy Sạch (G7)
1. **Chuẩn hóa gói Windows có phiên bản:**
   - Khai báo đầy đủ `[project.dependencies]` (`openpyxl`, v.v.), entry point CLI/launcher, và ghim phiên bản `kaggle` CLI.
   - Chuyển mặc định `--work-dir` và `--admin-config` sang thư mục dữ liệu người dùng bền vững ngoài thư mục cài đặt (ví dụ `%LOCALAPPDATA%\ProductClassifierV2\`), giữ tương thích tham số CLI.
   - Đóng gói bản phát hành có số phiên bản (ví dụ `v2.0.0-win64`), kèm tệp ghi nhận commit Git, danh sách phụ thuộc và SHA-256 của gói.
2. **Kiểm thử trên máy Windows sạch (không có checkout developer):**
   - Cài đặt lần đầu theo đúng `docs/LOCAL_UI_GUIDE.md` đã rà soát lại.
   - Chạy thành công 1 lượt **Chế độ thử nghiệm** (không cần quyền remote) và 1 lượt **Phân loại bằng AI thật** sau khi admin nạp cấu hình một lần.
3. **Diễn tập Nâng cấp & Rollback:**
   - Nâng cấp tại chỗ lên bản giả lập `v2.0.1` → xác nhận `admin_config.json`, lịch sử job và `kaggle.json` được giữ nguyên.
   - Rollback về `v2.0.0` → xác nhận ứng dụng khởi động và mở lại được kết quả job cũ.
4. **Ký phát hành G7:** PO và đại diện vận hành ký biên bản G7 ghi rõ commit, SHA-256 gói phát hành, phạm vi sử dụng được phép và đầu mối hỗ trợ.

---

## 11. Lệnh Kiểm thử Chính xác và Kết quả Thực tế

Tất cả lệnh chạy trên Windows, Python `3.12.6`, pytest `8.4.2`, commit `3344fe4a014ae97e14bcba1b82a887e92ce0ba82`, worktree sạch `C:\Users\Admin\Product-Classifier-V2-Anti` (không chứa `legacy/private/`).

| # | Lệnh thực thi | Kết quả thực tế | Ghi chú trung thực |
|---|---|---|---|
| 1 | `$env:PYTHONPATH = "src;."; python -X utf8 -m pytest -q tests -ra --tb=short` | **136 passed, 88 failed, 16 errors, 0 skipped** (`69.43s`, tổng 240 ca) | 16 `ERROR` (`tests/audit/test_c01.py`) + 87 `FAILED` (`tests/parity/test_adapters.py`, `test_checkpoint_engine.py`, `test_classification.py`, `test_dataset_media.py`, `test_kaggle_kit.py`, `test_remote_backend.py`) đều do thiếu `legacy/private/` trong worktree sạch (**không tính là passed**). **1 `FAILED` thực tế trên Windows:** `tests/parity/test_performance_qa.py::test_notebook_is_reproducible_and_standalone` (lệch CRLF vs LF). |
| 2 | `$env:PYTHONPATH = "src;."; python -X utf8 -m pytest -q tests/fixture_checks tests/parity/test_engine_v2.py tests/parity/test_production_backend.py tests/parity/test_performance_qa.py -ra --tb=short` | **62 passed, 1 failed, 0 skipped** (`18.93s`) | Duy nhất `test_notebook_is_reproducible_and_standalone` thất bại do `b'\n' != b'\r'` (Windows `core.autocrlf=true`). |
| 3 | `$env:PYTHONPATH = "src;."; python -X utf8 -m pytest -q tests/io/test_io.py tests/ui/test_local_ui.py tests/parity/test_final_verification.py tests/parity/test_independent_holdout.py tests/parity/test_quality_b2.py tests/parity/test_quality_benchmark.py tests/parity/test_quality_v21.py -ra --tb=short` | **70 passed, 0 failed, 0 skipped** (`38.35s`) | Toàn bộ kiểm thử IO, Local UI (gồm loopback HTTP thật), C07 offline, H01/H03 holdout, C08/C09/C10 đều **PASS**. |
| 4 | `$env:PYTHONPATH = "src;."; python -X utf8 -m pytest -v "C:/Users/Admin/Product-Classifier-V2-Codex/runtime/c08-final-qa" --tb=short` | **8 passed, 2 failed, 0 skipped** (`6.51s`) | `test_a07_updated_contract.py`: 5/5 **PASS**. `test_a07_original.py`: 3/5 PASS, 2/5 FAIL (lỗi thời sau `1e9e2a1`, không chặn phát hành — xem Mục 4). |
| 5 | Script xác minh độc lập chỉ-đọc (SHA-256 C08–C10 + H03 report/lock + ledger + SQLite `PRAGMA integrity_check` + đối chiếu workbook `Holdout_ID` + tái chạy `verification.holdout.evaluate()`) | **PASS** (0 sai lệch số học; `recomputed == h03_report`) | Không sửa đổi bất kỳ tệp nào trong `Product-Classifier-V2-Codex/runtime/`. |

---

## 12. Trạng thái Bàn giao & Phạm vi R02

- **Nhánh:** `qa/r02-final-release-audit`
- **Commit gốc:** `3344fe4a014ae97e14bcba1b82a887e92ce0ba82`
- **Tệp thay đổi trong R02:** Chỉ tạo mới tài liệu QA an toàn riêng tư `docs/engineering/R02_FINAL_RELEASE_AUDIT.md`. Không sửa mã production (`src/`), không sửa policy/prompt/model, không chạy GPU/upload cloud, không sửa artifact Codex, không merge vào `main`, không phát hành.
- **Bước phụ thuộc kế tiếp:** Chờ PO rà soát báo cáo R02 và phê duyệt triển khai **R03** (nghiệm thu `production_https_media` + `ui_to_remote` + chốt ngoại lệ G6) trước khi chuyển sang **R04** (đóng gói Windows & nghiệm thu G7).
