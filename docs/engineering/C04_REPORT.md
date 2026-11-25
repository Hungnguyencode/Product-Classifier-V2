# C04 · Bàn giao V2 trước benchmark GPU

Ngày 2026-11-25. Nhánh `feature/engine-v2`, base `44168560b4240ccf46af5b96d7e4b58e0dd56d27`. Đã xác nhận `main` chứa C03 `3452738` và A03 `4416856`. Xem `git log 4416856..HEAD --oneline` để lấy các commit C04.

## Kết quả và quyết định triển khai

- `policy_v2.py` giữ V1 nguyên trạng và bổ sung prompt/schema V2. Bằng chứng độc lập về cá nhân hóa có thể gồm ảnh không thấy mặt hoặc tên in trong artwork. Pet, xe, nhà, tranh và tên mơ hồ được đánh giá theo ngữ cảnh. Lượt hợp lệ còn mơ hồ giữ PER/FIX từ model và bật review. Chưa hardcode tie-break hay ngưỡng mới cho ca PO chưa phân xử.
- `classifier_v2.py` tách cache đặc trưng RGB và cache phán đoán theo đúng context gửi Qwen. Lỗi model giữ trạng thái kỹ thuật và bị loại khỏi aggregation. Không lưu raw OCR, URL hay raw output vào kết quả public.
- `engine_v2.py` dùng SQLite commit mỗi dòng, claim writer bằng OS lock và kiểm tra input/config trước resume. Media qua adapter. Scheduler có CPU pool và tối đa hai Qwen worker độc lập. Default một GPU. Hai GPU là cấu hình riêng, tự xuống một GPU nếu thiếu thiết bị được chọn hoặc worker thứ hai OOM khi nạp và fallback được bật.
- `runtime_v2.py` giữ bốn model đã khóa, CPU helpers mặc định. Hỗ trợ cấu hình gán helper theo thiết bị khi có runtime tương ứng. Chưa chạy CUDA helper thật. [Hợp đồng cho Antigravity](C04_CONTRACT.md) và [kit benchmark](../../verification/c04/README.md) đã sẵn sàng.

## Kiểm thử đã chạy

| Lệnh hoặc kiểm tra | Kết quả |
|---|---|
| `python -X utf8 -m pytest -q tests/parity/test_engine_v2.py -ra` | 21 đạt. Bao gồm phân biệt lỗi và mơ hồ, cache theo context, OOM, hai worker chồng thời gian, giới hạn hàng đợi, restart và xuất qua A03. |
| `python -X utf8 -m pytest -q tests/parity tests/io tests/ui -ra` | 118 đạt, 1 skip do thiếu PyMuPDF, 1 lỗi do sandbox chặn loopback 127.0.0.1. |
| `python -X utf8 -m pytest -q tests/ui/test_local_ui.py`, chạy lại với quyền loopback local | 1 đạt. Tính theo test duy nhất, kết quả cuối gồm 119 đạt và 1 skip, không còn test lỗi. |
| `python -X utf8 -m compileall -q src/product_classifier verification/c04 tests/parity/test_engine_v2.py` | Đạt. |
| `python -X utf8 -m verification.c04.benchmark freeze <local-temp-snapshot>` | Đạt. Snapshot synthetic gồm 24 dòng, 19 asset. |

## Cổng nghiệm thu

Offline chứng minh hành vi giao diện, checkpoint và lập lịch bằng stub. Chưa đo chất lượng, throughput hay hiệu quả GPU thật. Cần thực hiện ba arm trên cùng host, review sai lệch và profil CPU trước khi chuyển helper. Provider authorization và real customer-media verification vẫn mở. Không tải model, upload, chạy benchmark remote hay merge trong C04.
