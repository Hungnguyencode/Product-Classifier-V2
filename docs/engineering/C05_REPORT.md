# C05 · Tích hợp engine V2 và backend remote

Ngày 2026-11-25. Nhánh `feature/production-backend`, base `fcdd1ba03353b0618583a1ef986c86f1e4e10a32` chứa C04 và A03 Integration. QA độc lập của base do PO báo là 154 đạt, 0 lỗi, 0 skip. Xem `git log -1 --format=%H -- docs/engineering/C05_REPORT.md` để lấy commit C05.

## Bàn giao

- `production.py` cung cấp API/CLI nhận dòng A03 hoặc file CSV/XLSX. Dùng lifecycle private C03 và cấu hình quản trị một lần. Không cần notebook legacy để chuẩn bị hoặc chạy source bundle.
- `production_worker.py`, `production_media.py` và `production_artifacts.py` chạy C04 single/dual, giới hạn host HTTPS, backup SQLite, xác minh checksum, identity, kế thừa checkpoint và các dòng đã commit. Kết quả chuẩn hóa PER/FIX hoặc failed có nhãn null.
- `remote.py` hỗ trợ đóng gói checkpoint nhị phân cho C05. `engine_v2.py` thêm deadline mềm để ngừng cấp việc và commit công việc đang chạy. V1, policy và module UI/IO của A03 giữ nguyên.
- [Hợp đồng C05](C05_CONTRACT.md), [hướng dẫn](C05_RUNBOOK.md) và `HANDOFF.md` mô tả cách tích hợp. Smoke test ở `tests/parity/test_production_backend.py`.

## Bằng chứng offline

`python -X utf8 -m pytest -q tests/parity/test_production_backend.py tests/parity/test_remote_backend.py tests/parity/test_engine_v2.py tests/io -ra` đạt **40 pass, 0 lỗi, 0 skip**. Kiểm tra cú pháp bằng `compileall`, lệnh CLI `--help` và `git diff --check` đều đạt.

Luồng CSV/XLSX qua CLI giả lập đều dừng ở 2/4 dòng, mở lại client từ disk, resume 2 dòng còn lại và export đủ 4 index. Input có dòng trùng vẫn giữ nguyên vị trí. Ca khác kiểm tra đầu vào hỏng, gate admin, redirect bị từ chối, deadline mềm, artifact sai cấu trúc hoặc viết lại dòng đã commit, và resume từ checkpoint cũ sau lỗi provider giả lập. Model, tải media và provider đều dùng stub trong smoke này.

## Blocker và bước tiếp theo

Chưa có lượt chạy C05 trên Kaggle. Cần phê duyệt thực tế cho provider và dữ liệu, sau đó xác minh private visibility, kích thước payload, tải artifact và lifecycle với synthetic GPU trước khi đưa dữ liệu khách hàng vào. Hạn chế còn mở gồm URL thay đổi nội dung hoặc hết hạn và khả năng provider không công bố artifact sau hard kill. C04 GPU benchmark được chuẩn bị riêng. C05 chưa đo tốc độ, chưa upload và chưa merge.
