# C03 · Bàn giao tại cổng thực thi G2

Ngày 2026-11-25. Nhánh `feature/remote-backend`, base `0f9a4e1`. Đã xác nhận `main` chứa G1b kit `c9cf605` và A02 `b08b085`. Lấy hash commit bằng `git log -1 --format=%H -- docs/engineering/C03_REPORT.md`.

## Bằng chứng có trước C03

PO báo cáo Kaggle synthetic G1b khởi tạo đủ bốn model, khớp 24/24 dòng, 9 PER, 12 FIX, 3 failed, 0 khác biệt và 0 lỗi model ghi nhận. Engine chạy 154,20 giây, 6,42 giây/dòng, đỉnh PyTorch allocated 3,41 GiB. Đây là kết quả G1b do PO cung cấp. Real customer-media parity còn chờ.

## Thay đổi

- `src/product_classifier/remote.py` và `remote_artifacts.py` cung cấp API/CLI tạo job, gửi private kernel, poll, tải và kiểm tra ZIP, giữ trạng thái local và resume.
- `verification/c03/` có builder, worker và hướng dẫn PoC 24 dòng. Worker dùng engine V1 và các pin runtime/model của G1b, phân loại theo thứ tự snapshot bằng một T4. PoC synthetic gói byte đã đóng băng vào private script để dùng một lần push mỗi attempt. Chế độ xác minh được cấp quyền tham chiếu dataset riêng tư đã có.
- `tests/parity/test_remote_backend.py` kiểm thử transport giả lập, quản lý trạng thái, vòng đời artifact, clean stop/resume và đính kèm snapshot. [Hợp đồng cho Antigravity](C03_CONTRACT.md) và `HANDOFF.md` ghi các điểm tích hợp.

## Kết quả offline

| Kiểm tra | Kết quả |
|---|---|
| `python -X utf8 -m product_classifier.remote prepare …`, `status …` | Đạt. Job local có 24 dòng, `PREPARED`, chưa có remote ref. |
| `python -X utf8 -m pytest -q tests/parity/test_remote_backend.py -ra` | 5 đạt. Dừng sau 10 dòng, giữ 14 pending, resume đúng 14. Kết quả cuối đủ 24 index và giữ byte checkpoint cũ. |
| `python -X utf8 -m pytest -q tests/audit tests/parity tests/fixture_checks -ra` | 123 đạt, 0 lỗi, 1 skip do PyMuPDF thiếu trên host này. |
| `python -X utf8 -m compileall -q src/product_classifier verification/c03 tests/parity/test_remote_backend.py` | Đạt. |

Kiểm thử còn xác nhận lỗi mạng khi push giữ attempt cũ, poll chậm không lùi trạng thái và ZIP sai attempt hoặc có member lạ không được công bố. Các số liệu C03 dùng stub cho inference và CLI. Không có phép đo GPU mới.

## Điều kiện còn mở

**Dừng trước thực thi G2.** Chưa upload, chạy Kaggle hay dùng credential. Cần xác nhận quyền provider và phê duyệt PoC trước khi chạy [hai lượt synthetic](../../verification/c03/README.md), kiểm tra private visibility, khả năng tải checkpoint sau clean stop, đối soát 24 dòng và ghi thời gian/quota thực tế. Khả năng lấy output sau hard kill chưa được chứng minh. Media khách hàng cần quyền riêng cho Kaggle trước khi dùng chế độ verification. G2 và G1b đầy đủ chưa được duyệt.
