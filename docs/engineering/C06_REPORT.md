# C06 · Bàn giao kiểm thử hiệu năng

Nhánh `feature/performance-qa` được kiểm tra từ base `62488ed7b2ccbacc17cbfcf63872a24180d2268a`. PO cung cấp mốc QA tích hợp độc lập 163 đạt, 0 lỗi, 0 bỏ qua. C06 chạy bộ kiểm thử offline tập trung bên dưới.

## Kết quả C04 do PO cung cấp

| Cấu hình | Thời gian | Dòng/giờ | PER / FIX / failed | GPU utilization trung bình |
| --- | ---: | ---: | --- | --- |
| V1 Single | 167,96 s | 514,42 | 9 / 12 / 3 | — |
| V2 Single | 97,63 s | 885,01 | 11 / 10 / 3 | 39,82% |
| V2 Dual | 99,21 s | 870,89 | 11 / 10 / 3 | GPU0 27,38%, GPU1 25,75% |

Hai arm V2 khớp đủ 24 bản ghi public. PyTorch allocated đạt đỉnh khoảng 3,4 GiB mỗi GPU hoạt động. Dual Qwen chưa cải thiện throughput trên bộ 24 dòng. Các số đo này chưa đủ để xác định nguyên nhân. Tạm giữ V2 Single.

## Bằng chứng C06 offline

- Sửa runner C04 để cấp phát CUDA trên từng thiết bị trước lần reset đầu tiên và lưu message cùng traceback. Bản notebook C04 đã chạy nằm ngoài Git của nhánh này. Bản sửa áp dụng hành vi đã mô tả vào runner có sẵn.
- Instrumentation opt-in ghi thời gian khóa helper, chuẩn bị CPU, các bước Qwen, hàng đợi và checkpoint. Chính sách, model, mặc định thiết bị và V1 baseline được giữ nguyên.
- Notebook tự chứa chạy ba arm riêng biệt trên cùng dữ liệu synthetic. Smoke C05 trình diễn luồng CSV, checkpoint, resume và export với runtime và Kaggle CLI giả lập. Hướng dẫn ở [C06 verification kit](../../verification/c06/README.md).

| Lệnh | Kết quả |
| --- | --- |
| `python -X utf8 -m verification.c06.build_notebook` | Dựng thành công. Kiểm thử xác nhận byte notebook tái lập và module trong bundle import độc lập. |
| `python -X utf8 -m pytest -q tests/parity/test_performance_qa.py tests/parity/test_engine_v2.py tests/parity/test_production_backend.py tests/parity/test_remote_backend.py -ra` | 44 đạt, 0 lỗi, 0 bỏ qua. |

Máy hiện tại thiếu PyMuPDF. C06 kiểm tra cấu trúc PDF synthetic hai trang và decode PNG/JPEG offline. Raster PDF thật và cả ba cấu hình GPU chờ lượt chạy đã duyệt. Gói đo chưa cung cấp số liệu Hybrid, nguyên nhân nghẽn đã xác nhận hay parity dữ liệu khách hàng. Bước tiếp theo là xác nhận quyền provider rồi chạy benchmark và smoke synthetic, giữ báo cáo thô cho PO review.
