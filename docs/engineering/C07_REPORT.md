# C07 · Bàn giao xác minh synthetic

Nhánh `feature/final-verification` bắt đầu từ main local `27d94dfa859fadb9542b2ae29d096f255c14889a`. PO xác nhận C06 đạt 731,68 / 768,36 / 724,85 dòng/giờ lần lượt cho Single, Dual, Hybrid và khớp 72/72 bản ghi. Single vẫn là mặc định. Demo UI do PO xác nhận đủ 6 dòng, 3 PER, 2 FIX, 1 failed và năm export nhất quán. Các mốc này đã có trước C07.

## Bằng chứng offline

| Kiểm tra | Kết quả |
| --- | --- |
| `python -X utf8 -m pytest -q tests/parity/test_final_verification.py tests/parity/test_production_backend.py tests/parity/test_remote_backend.py tests/parity/test_performance_qa.py tests/io -ra` | **38 đạt, 0 lỗi, 0 bỏ qua**, Python 3.12.6. |
| CLI Windows `verification.c07.smoke prepare` và `status` | `PREPARED`, 6 dòng, chưa có remote ref. |
| Tái sinh bằng `verification.c07.freeze_fixture` | SHA-256 khớp manifest đã đóng băng `8ff4245ba58e24441617f746f94b72ea9f08cf312a5849ec5cc46a6053730edd`. |

Test offline chạy worker C05, SQLite và exporter thật với runtime model và Kaggle CLI giả lập. Các ca xác minh 2/6 → 6/6, giữ nguyên bản ghi đã commit, đọc lại năm export, từ chối input, bundle và checkpoint bị sửa, và chặn provider khi thiếu quyền. Kit GPU gọi C05 với runtime mặc định và dùng Single. Mã triển khai nằm trong `verification/c07/` và ca kiểm thử nằm trong `tests/parity/test_final_verification.py`. Luồng HTTPS, xác thực và UI production giữ nguyên.

## Bước còn lại

PO duyệt quyền provider và dữ liệu synthetic, sau đó chạy hai lượt theo [runbook Windows](../../verification/c07/README.md). Máy Windows kiểm thử có RTX 2050 4 GiB và chưa cài PyTorch CUDA. C07 chưa có kết quả suy luận GPU. Chưa chạy cloud job, upload dữ liệu hoặc merge.

Cần xác minh riêng media HTTPS thật theo allowlist và thao tác UI đến remote. [Kế hoạch chất lượng cục bộ](C07_QUALITY_PLAN.md) dùng nguyên bộ 600, trọng số thiết kế, nhãn người gốc, V1 frozen và một holdout độc lập đã khóa. Chưa chạy hai cohort. Bàn giao này dành cho review C07.
