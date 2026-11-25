# C02 · Báo cáo G1b ngoại tuyến

Ngày 2026-11-25. Nhánh `feature/legacy-engine`, base `cdeb756084fd8d4e229741475fd56e2b6e31a6d5`. Xác nhận base chứa C01 `5c3cacb` và A01 `ff9ac39`. Lấy hash commit C02 chứa báo cáo bằng `git log -1 --format=%H -- docs/engineering/C02_REPORT.md`.

## Bàn giao

- `src/product_classifier/` chứa engine V1, loader/signature, media, bốn adapter, prompt/parser, cache/aggregation, checkpoint/export và orchestration Main/Resume.
- `tests/parity/` chứa oracle notebook đã khóa SHA-256, chốt mạng ở harness và các ca đối chiếu synthetic.
- `pyproject.toml` khai báo package và nhóm dependency tối thiểu.
- [V1_ENGINE.md](V1_ENGINE.md) mô tả interface, cấu hình và lệnh chạy. [C02_COVERAGE.md](C02_COVERAGE.md) ánh xạ ca kiểm thử. [C02_PARITY_SUMMARY.json](C02_PARITY_SUMMARY.json) chứa kết quả theo suite và phần còn thiếu.

Không sửa nguồn private, test C01/A01, policy hoặc tài liệu nền. Không tải model, chạy GPU, fetch artwork hay upload dữ liệu.

## Kiểm thử C02

**80 đạt, 0 lỗi, 1 skip.** Lệnh `python -X utf8 -m pytest -q tests/parity tests/audit tests/fixture_checks -ra --junitxml=<local-temp-file>`. Tổng ba suite **109 đạt, 0 lỗi, 1 skip**. Python 3.12.6, pytest 8.4.2, Pillow 12.0.0, NumPy 2.3.4, openpyxl 3.1.5.

Ca skip là raster trực tiếp bằng PyMuPDF. Host thiếu `fitz` và bước chuẩn bị wheel qua pip không tìm thấy distribution. Nhóm PDF dùng stub đã so page cap, thứ tự trang, ma trận render và lỗi empty/encrypted. Đọc lại báo cáo C02 sau khi chạy ca trực tiếp trong môi trường có wheel tương thích.

## Kiểm thử gốc

- **C01** `python -X utf8 -m unittest discover -s tests/audit -p 'test_*.py' -q` đạt 16/16. Integrity thỏa cả chín nguồn. C01 cũng đạt đủ trong lệnh tổng hợp.
- **A01** `python -X utf8 -m pytest -q tests/fixture_checks` đạt 13/13 ở base và trong lệnh tổng hợp. A01 xác minh generator và oracle cấu trúc. Các dự đoán C02 dựa vào code notebook đã khóa hash.
- **Kiểm tra package và diff** `python -X utf8 -m compileall -q src tests/parity` và kiểm tra import khi tắt site-packages đạt. `git diff --cached --check` dùng khi chốt commit.

## Khác biệt ở biên tích hợp

1. Caller cung cấp đường dẫn, classifier và tùy chọn seed. CSV nhúng được đọc vào bộ nhớ. Khởi tạo model là lời gọi rõ ràng. Trình bày notebook được thay bằng summary, callback Resume và ZIP gọi riêng.
2. Qwen mặc định vẫn CUDA 0. `device_index` và adapter injection mở đường cho backend sau. C02 chỉ có một vòng inference trong caller thread.
3. Engine giữ nhãn và schema V1. Cache context-blind, mixed invalid/valid, fingerprint thiếu thành phần và thứ tự restore giữ nguyên. Fixture xác nhận append ngay sau dòng JSONL bị truncate có thể mất khi restore lần kế. Mọi sửa lỗi hành vi cần diff riêng.
4. Summary khi so giữa hai thư mục loại đúng `updated_at_utc` và `output_folder`. CSV và JSONL được đối chiếu byte-for-byte. Thông điệp exception chứa địa chỉ bộ nhớ từ Pillow được đối chiếu phần ổn định. ZIP được so theo tên và dữ liệu entry.

## Phần còn chờ và trạng thái gate

**Dừng tại G1b offline review.** PO cần duyệt kết quả synthetic và snapshot media được phép trước khi chạy real-media parity. Cần khóa phiên bản runtime, revision/checksum của bốn model, cùng byte media và cấu hình, rồi đối chiếu theo dòng các kết quả, checkpoint, khả năng tái lập và khác biệt model. Chưa có bằng chứng về parity suy luận thật, độ chính xác AI hay hiệu năng GPU. Các rủi ro V1 về dữ liệu nhạy cảm trong artifacts, PDF/decode và checkpoint giữ nguyên. C03, C04 và merge chưa bắt đầu.
