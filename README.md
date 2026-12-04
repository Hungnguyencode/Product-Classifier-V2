# Product Classifier V2

Ứng dụng Windows phân loại sản phẩm thành **PER** (cá nhân hóa) hoặc **FIX** (cố định) từ bảng sản phẩm và ảnh/PDF đi kèm. `FAILED` chỉ là trạng thái kỹ thuật, không phải nhóm nghiệp vụ. Nhân viên phải rà soát 100% kết quả.

- **Bản phát hành:** `0.4.0-rc.25` (Desktop Edition, Windows x64, **chưa ký số**, ứng viên bàn giao) — tải Setup/Portable và `SHA256.json` ở trang **Releases**.
- **Giao diện:** cửa sổ Windows (WebView2); không cần cài Python khi dùng bộ cài.
- **AI Engine:** 4 mô hình cố định (Qwen3.5-4B NF4, CLIP, YuNet, RapidOCR), chạy trên **Modal, một GPU T4**. Dữ liệu và model không nằm trong repo.

## Cấu trúc

```text
src/product_classifier/   engine V1/V2, policy, Modal worker + backend, UI local (ui_assets/)
packaging/windows/        build.ps1, desktop.py (cửa sổ WebView2), setup.nsi, requirements-build.txt
verification/             công cụ kiểm chứng còn dùng: c03 bundle, c04 benchmark V1↔V2, c07 smoke,
                          g1b corpus synthetic, r03 Modal (modal_app.py, acceptance), r05 vòng đời cài đặt
tests/                    parity, io, ui, audit, fixture_checks (dữ liệu synthetic)
scripts/                  launch_local_ui.bat
docs/                     hướng dẫn vận hành và tài liệu kỹ thuật (xem docs/README.md)
evidence/                 manifest nguồn và bằng chứng QA RC.25 (đã khử nhạy cảm)
```
Tài liệu chính sách ở thư mục gốc: `PROJECT_SPEC.md`, `CLASSIFICATION_POLICY.md`, `ACCEPTANCE_CRITERIA.md`, `ARCHITECTURE.md`, `DECISION_LOG.md`, `BENCHMARK_BASELINE.md`, `HANDOFF.md`, `AGENTS.md`.

## Chạy từ mã nguồn (Windows, Python 3.12)

```powershell
python -m pip install -e ".[parity,modal]"      # test + SDK Modal; thêm ".[media]" để xử lý ảnh/PDF
scripts\launch_local_ui.bat                      # UI tại http://127.0.0.1:8501 (có chế độ Demo synthetic)
python -m pytest -q tests                        # cần thêm requirements-build.txt để chạy test Desktop/WebView2
```
Mô hình AI chỉ chạy trên Modal; chạy local không tải model và không dùng GPU.

## Build bộ cài (không cần cho người dùng cuối)

Cần CPython 3.12.6 AMD64 với `packaging/windows/requirements-build.txt` và NSIS 3.12:
```powershell
packaging\windows\build.ps1 -Python <python.exe> -MakeNsis <makensis.exe> -Version 0.4.0-rc.25 -DesktopSmoke
```
Kết quả nằm ở `runtime/r04-dist/<version>/` (ngoài Git): Setup.exe, Portable.zip, `SHA256.json`.

## Modal

Công ty dùng workspace Modal riêng. Thiết lập AI, Cập nhật AI và quay lui worker được thực hiện trong ứng dụng (**Cài đặt & Kết nối**); không cần lệnh Modal thủ công. Fingerprint worker RC.25 giống RC.23 nên chuyển giữa hai bản không cần Cập nhật AI.
Xem [MODAL_ACCOUNT_ONBOARDING_GUIDE_VI](docs/engineering/MODAL_ACCOUNT_ONBOARDING_GUIDE_VI.md), [FINAL_CLOUD_PORTABILITY_RUNBOOK](docs/engineering/FINAL_CLOUD_PORTABILITY_RUNBOOK.md), [RC23_HANDOFF_ROLLBACK_VI](docs/engineering/RC23_HANDOFF_ROLLBACK_VI.md).

## Tài liệu

- [HANDOFF.md](HANDOFF.md): trạng thái bàn giao, hash, điều chưa kiểm chứng.
- [Hướng dẫn nghiệm thu RC.25](docs/HUONG_DAN_NGHIEM_THU_RC25_DESKTOP_VI.md), [Hướng dẫn sử dụng cho công ty](docs/HUONG_DAN_SU_DUNG_CONG_TY_RC23_VI.md).
- Đối chiếu bộ cài: `SHA256.json` đi kèm Release; hash Setup/Portable ghi trong `HANDOFF.md`.

## Không đưa lên Git

Notebook gốc, dữ liệu/workbook khách hàng, checkpoint, thông tin đăng nhập Modal/Kaggle/Hugging Face, `runtime/`, `legacy/` và bộ cài. Lịch sử nghiên cứu cũ (báo cáo C0x–R07, RC.6–RC.22, holdout/benchmark, prompt agent) nằm ngoài repo và ở tag `archive/pre-cleanup-rc25`.
