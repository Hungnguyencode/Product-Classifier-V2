# HANDOFF — Product Classifier V2, bản ứng viên bàn giao RC.25 (Desktop Edition)

Cập nhật 04/12/2026. **RC.25 là phiên bản chính thức cần bảo toàn.** RC.25 = RC.23 (T4, Recovery theo V1) + giao diện mở trong cửa sổ Windows (WebView2). Không đổi gì trong `src/`: model, prompt, policy, Recovery, worker Modal và UI giữ nguyên RC.23. RC.24 (L4) chỉ là nghiên cứu, không bàn giao.

## 1. Bàn giao gì
| Mục | Giá trị |
|---|---|
| Commit đã build | `236f2596a6673a33953da2283249618754efd110` (`feat(desktop): RC.25 Desktop Edition`) |
| Manifest | `SHA256.json`: `source_commit=236f259…`, `source_dirty=false`, `signed=false` (chưa ký số) |
| `ProductClassifierV2-0.4.0-rc.25-x64-Setup.exe` | 25.705.255 byte, sha256 `7c6d2d77c14ef08a46c21828d62e646a888cd382bd1909d7b16f7e09a2231a22` |
| `ProductClassifierV2-0.4.0-rc.25-x64-Portable.zip` | 32.874.250 byte, sha256 `e99667a4ee312b43224a13c2d3cd795e1e6f21d788afb6d5b95b0e8915426b75` |
| `ProductClassifierV2.exe` (trong gói) | sha256 `302caced2c3db146c080817e6cc39990af1f69af750f901c8f003b7590278db9` |
| Nơi phát hành | GitHub Releases, **pre-release** `v0.4.0-rc.25` (Setup, Portable, `SHA256.json`). Bộ cài không nằm trong Git; bản gốc ở `runtime/r04-dist/0.4.0-rc.25/` |
| Fingerprint worker (compatibility) | `39f90a4ee65a732ce7bb487b6d9b3f47b0013f30a2fb6157d691533f3c73f4bd` (= RC.23, chuyển RC.23 ↔ RC.25 không cần Cập nhật AI) |
| Fingerprint bundle job | `f0393884a4070175c335d97229ef5748865faefd6a507f75529db4bcebaf32d8` |
| GPU | **T4, một GPU (`CUDA:0`)**, không có lựa chọn GPU trong giao diện |
| Model/policy | 4 model đã ghim (Qwen3.5-4B NF4, CLIP, YuNet, RapidOCR), chỉ `PER`/`FIX` nghiệp vụ, `FAILED` là trạng thái kỹ thuật |

## 2. Đã xác minh
- Hai artifact khớp `SHA256.json` về sha256 (tính lại ngày 04/12/2026, chỉ đọc).
- Gói Portable: 1.178 mục, `testzip` sạch, không có `admin.json`, `kaggle.json`, `.env`, `.sqlite*`, `.csv`, `.xlsx`, `.key`, notebook, `verification/`; không có khóa/token thật trong nội dung (chỉ chuỗi ví dụ trong docstring của Modal SDK). Setup.exe (NSIS) không giải nén được trong môi trường kiểm tra nên chưa quét nội dung; nó đóng cùng payload với Portable theo `build.ps1`.
- Kết quả QA khi build RC.25: xem [RC25_DESKTOP_EDITION_VI.md](docs/engineering/RC25_DESKTOP_EDITION_VI.md) và `evidence/RC25_DESKTOP_EDITION_QA.json`.
- Dọn dẹp repo (04/12/2026): kết quả test sau khi dọn ghi ở mục 7.

## 3. Chưa xác minh (NOT TESTED)
- Chạy RC.25 trên máy sạch của công ty; đăng nhập Modal, deploy và inference end-to-end từ bản cài đóng gói.
- Ký số Authenticode; mở `Combined.xlsx` bằng Excel gốc; G5-B/G6/G7 trong [R06](docs/R06_PRODUCT_HANDOVER_GUIDE_VI.md) mục 14.
- Quay Modal từ worker RC.24 (v10) về RC.23/RC.25 trên workspace thật (chỉ phân tích và mô phỏng offline, mục 5).
- Chất lượng phân loại ngoài mẫu đã đo. **Nhân viên phải rà soát 100% PER/FIX/FAILED.**

## 4. Hạn chế đã biết
- Máy không có Microsoft Edge WebView2 Runtime: ứng dụng quay về launcher cũ + trình duyệt mặc định (xem tài liệu RC.25).
- Tải media lớn (>30 MiB) phụ thuộc nguồn ảnh và mạng; có thể `PARTIAL` do `FETCH_TIMEOUT`, bấm Tiếp tục để hoàn tất.
- Dòng media lỗi hoặc Qwen trả kết quả không hợp lệ vẫn là `FAILED` có chủ đích.
- Bản sửa Recovery (RC.23) chỉ có hiệu lực sau khi worker trên Modal được **Cập nhật AI**; worker v6/v7 chỉ theo dõi và tải kết quả phiên cũ.
- Bộ cài chưa ký số: Windows SmartScreen sẽ cảnh báo.

## 5. Quay Modal v10 (RC.24) về RC.23/RC.25
Chi tiết và checklist: [RC23_HANDOFF_ROLLBACK_VI.md](docs/engineering/RC23_HANDOFF_ROLLBACK_VI.md). Tóm tắt: cài gói RC.25 (hoặc RC.23) đè lên RC.24, kết nối → báo "Worker Modal cũ" → **Cập nhật AI**. Điều kiện: không có phiên đang chạy hoặc `PARTIAL`. **Không Resume phiên L4 bằng RC.23/RC.25.** Workspace chưa từng chạy RC.24 chỉ cần **Thiết lập AI**.

## 6. Cấu trúc repo và lưu trữ
Xem [README.md](README.md). Báo cáo C0x–R07, bàn giao RC.6–RC.22, holdout/benchmark, prompt agent và `TASK_BOARD.md` đã được gỡ khỏi nhánh chính để gọn; không xóa vĩnh viễn: còn trong lịch sử Git (tag `archive/pre-cleanup-rc25`, commit `9f015e0`) và bản sao ngoài repo. Chính sách ở `CLASSIFICATION_POLICY.md`, tiêu chí ở `ACCEPTANCE_CRITERIA.md`.

## 7. Kiểm thử từ mã nguồn
Python 3.12.6, `pytest 8.4.2`, `python -m pytest -q tests` sau dọn dẹp: **333 passed, 1 failed**. Lỗi duy nhất `tests/ui/test_r04_windows_packaging.py::test_r04_desktop_port_conflict_fallback_and_self_check` do máy kiểm thử thiếu `clr_loader` (thuộc `requirements-build.txt`), cũng fail y hệt trước khi dọn (baseline 395 passed, 2 failed; số test giảm do gỡ bộ test nghiên cứu). `local_ui` khởi động từ mã nguồn và trả HTTP 200 cho trang chính. Chưa chạy test Desktop/WebView2 đầy đủ trong môi trường có `requirements-build.txt`.

## 8. Bước tiếp theo
1. PO duyệt và merge `claude/rc25-desktop-edition` vào `main` (lệnh gợi ý trong báo cáo dọn dẹp).
2. Push repo GitHub Private, tạo tag `v0.4.0-rc.25` và pre-release kèm hai bộ cài và `SHA256.json`.
3. IT công ty đối chiếu sha256 ở mục 1 và chạy [checklist nghiệm thu RC.25](docs/HUONG_DAN_NGHIEM_THU_RC25_DESKTOP_VI.md).

Tham chiếu: [hướng dẫn sử dụng cho công ty](docs/HUONG_DAN_SU_DUNG_CONG_TY_RC23_VI.md), [Onboarding Modal](docs/engineering/MODAL_ACCOUNT_ONBOARDING_GUIDE_VI.md), [RC.23 Recovery](docs/engineering/RC23_RECOVERY_DECODE_PARITY_VI.md).
