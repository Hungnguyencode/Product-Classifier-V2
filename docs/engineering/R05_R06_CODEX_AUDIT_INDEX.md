# R05–R06 · Chỉ mục Kiểm toán Độc lập cho Codex (Independent Final Audit Index)

Tài liệu tổng hợp duy nhất để Codex thực hiện kiểm toán độc lập toàn bộ giai đoạn đóng gói Windows (`R04`) và bàn giao vòng đời (`R05–R06`) khi quay lại.

---

## 1. Chuỗi Commit & Phạm vi Thay đổi

| Mốc | Nhánh | Commit SHA | Nội dung chính |
|---|---|---|---|
| **R03 Baseline đã xác minh** | `main` / R03 | `2c139bad55504e7add4f1d27a6e8b613a2a893ef` | Nền R03 đã xác minh (Modal G5-A, R03-UX-01, giao diện chuyên nghiệp Dark/Light, G5-B security spec). |
| **Codex R04 WIP** | `feature/r04-anti-takeover` | `807448574c76033a3a95fcf6da25c00d8b4bd05d` | 7 tệp WIP đóng gói Windows (`io.py`, `local_ui.py`, `desktop.py`, `icon.py`, `requirements-build.txt`, `setup.nsi`, `build.ps1`). |
| **Anti R04 Complete** | `feature/r04-anti-takeover` | `d35c288e453fbdd98f874f2cc35c5e53dc650e3f` | Sửa lỗi build/NSIS/desktop/recovery/Excel, thêm `test_r04_windows_packaging.py` & `R04_WINDOWS_PACKAGING.md`; build sạch `0.4.0-rc.1` (`source_dirty: false`). |
| **Anti R05–R06 Handover** | `feature/r05-r06-handover` | *HEAD của nhánh `feature/r05-r06-handover` (xem commit bàn giao cuối)* | Chỉ thêm script kiểm chứng tái lập `verification/r05/`, unit test R05 và 3 tài liệu R05/R06/Audit; **không sửa mã sản phẩm và không build đè `0.4.0-rc.1`**. |

### Danh sách tệp thay đổi chính xác từ `2c139bad` → `feature/r05-r06-handover`
- **Mã sản phẩm (chỉ sửa ở R04 `80744857` → `d35c288`, giữ nguyên 100% AI engine/policy/prompt/model/backend C05):**
  - `src/product_classifier/io.py` (định dạng `Combined.xlsx`, giữ nguyên giá trị ô và formula escaping)
  - `src/product_classifier/local_ui.py` (lưu bền vững `demo-result.json`, xác thực chặt khi phục hồi, `SO_EXCLUSIVEADDRUSE`)
- **Hạ tầng đóng gói Windows (`packaging/windows/`):**
  - `packaging/windows/build.ps1`
  - `packaging/windows/desktop.py`
  - `packaging/windows/icon.py`
  - `packaging/windows/requirements-build.txt`
  - `packaging/windows/setup.nsi`
- **Kiểm thử & kịch bản tái lập:**
  - `tests/ui/test_r04_windows_packaging.py`
  - `tests/ui/test_r05_lifecycle_qa.py`
  - `verification/r05/verify_r04_installed.py` (bản lưu tái lập của 12 điểm kiểm chứng R04)
  - `verification/r05/verify_r05_lifecycle_gaps.py` (6 điểm kiểm chứng khoảng trống vòng đời R05)
  - `verification/r05/clean_machine_check.ps1` (script PowerShell thuần không cần Python cho R05 máy sạch)
- **Tài liệu kỹ thuật & bàn giao:**
  - `docs/engineering/R04_WINDOWS_PACKAGING.md`
  - `docs/engineering/R05_LIFECYCLE_AND_CLEAN_MACHINE_QA.md`
  - `docs/R06_PRODUCT_HANDOVER_GUIDE_VI.md`
  - `docs/engineering/R05_R06_CODEX_AUDIT_INDEX.md`

---

## 2. Artifact Phân phối Hiện có (`0.4.0-rc.1`, không bị ghi đè)

- **Bảng kê nguồn:** `runtime/r04-dist/0.4.0-rc.1/SHA256.json`
- **Metadata manifest:** `version: "0.4.0-rc.1"`, `windows_version: "0.4.0.1"`, `architecture: "x64"`, `source_commit: "d35c288e453fbdd98f874f2cc35c5e53dc650e3f"`, `source_dirty: false`, `signed: false`

| Artifact | Đường dẫn cục bộ (ngoài Git) | Kích thước (bytes) | SHA-256 |
|---|---|---:|---|
| Installer Windows x64 | `runtime/r04-dist/0.4.0-rc.1/ProductClassifierV2-0.4.0-rc.1-x64-Setup.exe` | `22,926,687` | `147a7c7e78ffa5efa400bd764cd1148ebf1027fbb576c40274044f052365be3d` |
| Gói Portable ZIP | `runtime/r04-dist/0.4.0-rc.1/ProductClassifierV2-0.4.0-rc.1-x64-Portable.zip` | `29,799,097` | `28f4a336d39712c2ce9179509e6b1e139655e02d4ad12d6918c3cddbeb7d2b48` |
| Executable đóng băng | `runtime/r04-build/0.4.0-rc.1/dist/ProductClassifierV2/ProductClassifierV2.exe` | `10,469,671` | `ec84245341394a368b6377aac0b10e49ff4d49dfac558b2647767fd75a4b3937` |

*(Operator đã đối chiếu độc lập khớp SHA-256 của cả `Setup.exe` và `Portable.zip`; kiểm tra lại bằng `clean_machine_check.ps1 -Step VerifyHashes` trong R05 tiếp tục xác nhận khớp 100%.)*

---

## 3. Lệnh Kiểm thử Tái lập & Kết quả Thực tế (Python `3.12.6`, pytest `8.4.2`, Node.js)

| # | Lệnh thực thi | Kết quả thực tế | Ghi chú |
|---|---|---|---|
| 1 | `$env:PYTHONPATH = "src;."; python -X utf8 -m pytest -q tests/ui/test_r05_lifecycle_qa.py tests/ui/test_r04_windows_packaging.py tests/ui/test_r03_professional_ui.py tests/ui/test_local_ui.py tests/io -ra --tb=short` | **41 passed, 0 failed, 0 skipped** (`19.63s`) | Bao phủ đầy đủ R05 lifecycle edge cases, R04 packaging/Excel/port-conflict, R03-UI, Local UI và IO. |
| 2 | `node --test tests/ui/r03_browser_races.cjs` | **6 passed, 0 failed, 0 skipped** (`112.5ms`) | Toàn bộ ca race-condition trình duyệt JS đạt. |
| 3 | `$env:PYTHONPATH = "src;."; python -X utf8 -m pytest -q tests/ui tests/io tests/fixture_checks tests/parity/test_engine_v2.py tests/parity/test_production_backend.py tests/parity/test_final_verification.py tests/parity/test_g5b_https.py tests/parity/test_independent_holdout.py tests/parity/test_quality_b2.py tests/parity/test_quality_benchmark.py tests/parity/test_quality_v21.py tests/parity/test_performance_qa.py tests/parity/test_linux_worker.py tests/parity/test_modal_backend.py tests/parity/test_modal_image.py tests/parity/test_modal_serialization.py -ra --tb=short` | **195 passed, 1 failed, 0 skipped** (`65.82s`) | Duy nhất 1 lỗi có sẵn từ trước: `test_notebook_is_reproducible_and_standalone` (xem Mục 4). |
| 4 | `$env:PYTHONPATH = "src;."; python -X utf8 verification/r05/verify_r04_installed.py --dist-dir runtime/r04-dist/0.4.0-rc.1 --version 0.4.0-rc.1` | **12/12 PASS (`exit 0`)** *(thực thi ở cuối R04 trên đúng build `d35c288`)* | Xác minh toàn bộ cài đặt Unicode, `--self-check`, Mutex, Demo 5 export, Excel formatting, xung đột cổng, nâng cấp/backup, gỡ cài đặt, Portable ZIP. |
| 5 | `$env:PYTHONPATH = "src;."; python -X utf8 verification/r05/verify_r05_lifecycle_gaps.py --dist-dir runtime/r04-dist/0.4.0-rc.1 --version 0.4.0-rc.1` | **6/6 PASS (`exit 0`)** | Xác minh dọn `app-next` dở dang, từ chối gỡ thư mục thiếu `.pcv2-install`, `admin.json` hỏng lùi về Demo không lộ bí mật vào log, bỏ qua snapshot Demo hỏng, chặn Cross-Origin/Host/traversal `403` trên `.exe` đóng băng, bảo toàn `admin.json` khi cài lại & gỡ. |
| 6 | `powershell -ExecutionPolicy Bypass -File verification/r05/clean_machine_check.ps1 -DistDir runtime/r04-dist/0.4.0-rc.1 -Step VerifyHashes` | **PASS (`exit 0`)** | Khớp byte & SHA-256 của `Setup.exe` và `Portable.zip`, `source_dirty: False`. |

---

## 4. Fixture Riêng Thiếu & Chẩn đoán Lỗi CRLF/LF

### 103 ca kiểm thử chưa thực thi trên worktree sạch (`NOT TESTED`)
- `tests/audit/test_c01.py` (16 ca `ERROR` khi thiếu nguồn): yêu cầu 9 tệp riêng dưới `legacy/private/` đúng SHA-256 trong `evidence/SOURCE_MANIFEST.json`.
- 87 ca đối chiếu oracle notebook cũ trong `tests/parity/` (`test_adapters.py`, `test_checkpoint_engine.py`, `test_classification.py`, `test_dataset_media.py`, `test_kaggle_kit.py`, `test_remote_backend.py`): yêu cầu 2 notebook gốc dưới `legacy/private/` theo `tests/parity/oracle.py`.
- Các ca này **không được tính là đạt** trên worktree sạch `Product-Classifier-V2-Anti`; Codex kiểm toán cần chạy lại trên worktree có quyền đọc `legacy/private/`.

### Chẩn đoán lỗi `tests/parity/test_performance_qa.py::test_notebook_is_reproducible_and_standalone`
- **Triệu chứng:** `assert b'{\n "nbform...' == b'{\r\n "nbfo...'` (`At index 1 diff: b'\n' != b'\r'`).
- **Chẩn đoán chính xác:**
  - `.gitattributes` đã có luật `/verification/**/*.ipynb text eol=lf` và `git check-attr -a verification/c04/notebook.ipynb` xác nhận `text: set`, `eol: lf`.
  - Tuy nhiên, trên worktree Windows có `git config core.autocrlf = true`, tệp `verification/c04/notebook.ipynb` được checkout từ commit cũ trước khi `.gitattributes` xuất hiện nên bản trên đĩa vẫn giữ `\r\n`, còn generator `verification/c04/build_notebook.py` xuất `\n`.
  - Bằng chứng đối chiếu trong `docs/engineering/R03_OPERATIONAL_ACCEPTANCE.md` (Mục 5) xác nhận `git -c core.autocrlf=true checkout-index --all` trên thư mục mới cho ra LF chuẩn và pass `1/1`. Không cần sửa mã sản phẩm; Codex có thể tái chuẩn hóa working copy (`git add --renormalize` hoặc fresh checkout) khi kiểm toán.

---

## 5. Tóm tắt Bằng chứng An toàn Bộ cài & Vòng đời

- **Không cần quyền Admin:** `RequestExecutionLevel user`, ghi duy nhất dưới `HKCU` và `%LOCALAPPDATA%`.
- **Chống ghi đè / xóa nhầm:** Khóa sở hữu `.pcv2-install` (đã xác minh cả chiều cài đặt từ chối thư mục lạ `exit 1` lẫn chiều gỡ cài đặt từ chối thư mục thiếu marker `exit != 0`).
- **Chống chạy trùng & nâng cấp khi đang mở:** Windows Named Mutex `Local\ProductClassifierV2-Desktop-cfa521` dùng chung giữa `desktop.py` và `setup.nsi` (cả hai trả mã `2`).
- **An toàn cấu hình & mạng:** Bind duy nhất `127.0.0.1` với `SO_EXCLUSIVEADDRUSE`; từ chối `Origin` ngoài loopback (`403`), `Host` lạ (`403`), path traversal (`403`); `admin.json` hỏng tự lùi về Demo và không ghi lộ giá trị bí mật vào `desktop.log`.
- **An toàn dữ liệu:** Dữ liệu người dùng nằm ngoài thư mục cài đặt (`%LOCALAPPDATA%\ProductClassifierV2`), sống sót qua cả nâng cấp, phục hồi `app-backup`, và gỡ cài đặt.

---

## 6. Điểm Chặn Còn lại (G5-B, G6, G7) & Giả định Chưa Xác minh

### Điểm chặn phát hành còn mở
1. **G5-B (`BLOCKED`):** Chưa hoàn tất chạy probe HTTPS thật / đối chiếu log 302/403/404 và redirect bị chặn trên môi trường production (hoặc văn bản chấp nhận phạm vi của PO).
2. **G6 (`BLOCKED`):** PO chưa ký quyết định chấp nhận ngoại lệ G6 cho pilot có giám sát (về nguồn nhãn H03 `ai_generated_unreviewed` và mức Recall/F1/Coverage thực tế của V2 Baseline).
3. **G7 (`NOT TESTED` trên máy sạch):** Chưa thực thi checklist R05 trên máy Windows x64 sạch độc lập (gồm kiểm tra mở `Combined.xlsx` bằng Microsoft Excel native), và bộ cài chưa ký số Authenticode (`signed: false`).

### Giả định chưa được xác minh
- Ứng dụng đóng băng chưa được chạy thử trực tiếp với một lượt **Modal GPU thật** sau khi đóng gói PyInstaller (mới xác minh `import modal`, `version("modal") == "1.6.4"`, `certifi.where()`, `modal_proto` và `_worker_files()` offline qua `--self-check`).
- Chưa diễn tập rollback thực tế giữa **hai số phiên bản khác nhau** (ví dụ `0.4.0-rc.2 → 0.4.0-rc.1`) trên máy sạch.
- Chưa xác minh hành vi cảnh báo Windows Defender / SmartScreen trên máy doanh nghiệp có chính sách Endpoint Protection thực tế.

---

## 7. Phạm vi Kiểm toán Độc lập Khuyến nghị cho Codex

1. Soát diff `2c139bad..HEAD` trên `feature/r05-r06-handover`: xác nhận 0 thay đổi đối với AI models, prompts, inference, classification policy, hay hợp đồng checkpoint C05.
2. Chạy toàn bộ `pytest -q tests -ra --tb=short` trong worktree Codex có `legacy/private/` (kỳ vọng toàn bộ 241+ ca cũ + các ca R04/R05 mới đều đạt sau khi xác nhận LF trên `notebook.ipynb`).
3. Đối chiếu `runtime/r04-dist/0.4.0-rc.1/SHA256.json` khớp commit `d35c288` (`source_dirty: false`), chạy lại `verify_r04_installed.py` và `verify_r05_lifecycle_gaps.py` nếu muốn kiểm chứng độc lập, và kiểm soát không có tệp riêng tư nào lọt vào `Setup.exe`, `Portable.zip` hay lịch sử Git.
4. Rà soát tài liệu bàn giao `docs/R06_PRODUCT_HANDOVER_GUIDE_VI.md` và `docs/engineering/R05_LIFECYCLE_AND_CLEAN_MACHINE_QA.md` trước khi bàn giao operator thực thi R05 máy sạch.

---

## 8. Checklist Retention & Dọn dẹp cho Job `bdb23ab6521a41f4`

> **QUAN TRỌNG:** Hạn dọn dẹp theo phê duyệt là **`2026-12-07 23:59:59 UTC+7`**. **KHÔNG XÓA bất kỳ bằng chứng nào trong nhiệm vụ R05–R06 này.** Checklist dưới đây chỉ dùng để Admin thực thi đúng thời điểm đến hạn.

- **Phạm vi mục tiêu duy nhất:** Job Modal tích hợp `bdb23ab6521a41f4` (từ đợt nghiệm thu `qa/r03-integration`, `smoke.xlsx`, sheet `Sheet`, dòng `2–4`, lượt 1 PARTIAL 2/3 → lượt 2 COMPLETED 3/3).
- **Tuyệt đối GIỮ NGUYÊN (không được xóa):**
  - Job G5-A `81b0f968f81348ac` và toàn bộ bằng chứng cũ.
  - Modal Volume model cache và deployment ứng dụng.
  - Hồ sơ phê duyệt PO, biên bản đóng quyền, `verification.json` / báo cáo tổng hợp không chứa dữ liệu thô nhạy cảm theo thỏa thuận lưu giữ.

### Danh mục thực thi của Admin trước `2026-12-07 23:59:59 UTC+7`
- [ ] **1. Khóa trạng thái runtime:** Xác nhận ứng dụng Modal không còn task/container đang chạy và cấu hình admin của đợt nghiệm thu đã khóa.
- [ ] **2. Lập danh sách kiểm kê cục bộ (chỉ đọc trước khi xóa):** Xác định đúng thư mục job cục bộ có `job.json` khớp `"job_id": "bdb23ab6521a41f4"`, gồm `input.json`, `result-a1.zip`, `result-a2.zip`, checkpoint SQLite, log kỹ thuật và bản tải xuất thuộc đúng lần nghiệm thu này.
- [ ] **3. Dọn dẹp trên Modal Volume jobs:** Giới hạn chính xác đúng 2 prefix `bdb23ab6521a41f4/a1` và `bdb23ab6521a41f4/a2` (không đụng prefix của `81b0f968f81348ac` hay model cache).
- [ ] **4. Xác minh metadata & log phía nhà cung cấp:** Kiểm tra mục lưu giữ trên Modal Dict (`submit:bdb23ab6521a41f4/*`, `run:bdb23ab6521a41f4/*`) và liên hệ quản trị viên về chính sách retention riêng đối với log/metadata của Modal.
- [ ] **5. Dọn dẹp tệp dữ liệu cục bộ thuộc phạm vi job:** Xóa các tệp đầu vào/snapshot/archive/export cục bộ đã kiểm kê ở bước 2; giữ nguyên hồ sơ PO và biên bản tổng hợp đã duyệt.
- [ ] **6. Ghi biên bản hoàn tất retention:** Ghi rõ tên người thực hiện, thời điểm hoàn tất (trước `2026-12-07 23:59:59 UTC+7`), danh sách đường dẫn/prefix đã xử lý và xác nhận `81b0f968f81348ac` còn nguyên vẹn.
