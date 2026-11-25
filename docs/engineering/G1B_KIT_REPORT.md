# G1b · Bàn giao kit xác minh suy luận

Ngày 2026-11-25. Nhánh `qa/real-media-parity`, base `3f2549742016e6cbfd9227e72ffaa00f4686ed73`. Base có C02 `5e3ec5c` và A01b `4db6bce`. PO đã xác nhận bộ offline tích hợp **113 đạt, 0 lỗi, 0 skip**, gồm PDF raster trực tiếp.

## Bàn giao

- [Notebook Kaggle](../../verification/g1b/G1b_Kaggle_Verification.ipynb) tự chứa mã C02 và hàm tham chiếu được chọn theo SHA-256. Có 24 dòng synthetic, đường chạy nhận snapshot được cấp quyền và báo cáo ZIP.
- [Hướng dẫn PO](../../verification/g1b/README.md), script tạo notebook, bộ sinh snapshot, runner và lock package/model thuộc `verification/g1b/`.
- `tests/parity/test_kaggle_kit.py` kiểm chứng gói, snapshot, so sánh và che dữ liệu trong report, lỗi startup và revision. `HANDOFF.md` ghi trạng thái hiện hành.

## Kiểm tra đã chạy

| Lệnh | Kết quả |
|---|---|
| `python -X utf8 verification/g1b/build_notebook.py` | PASS. Tạo notebook 4 cell có thể tái tạo bằng đúng byte. |
| `python -X utf8 -m pytest -q tests/parity/test_kaggle_kit.py` | 5 đạt. So sánh 24 dòng bằng stub inference, có báo lỗi Qwen và fallback. |
| `python -X utf8 -m pytest -q tests/audit tests/parity tests/fixture_checks -ra` | 117 đạt, 0 lỗi, 1 skip trên host local. Skip của C02 là PyMuPDF trực tiếp do host này thiếu thư viện. |

## Bằng chứng còn thiếu

Chưa chạy Kaggle, chưa tải model, chưa dùng media khách hàng và chưa xác minh runtime pin trên T4. Lock package cố định các dependency trực tiếp, giữ bản CUDA PyTorch Kaggle hiện có và ghi phiên bản thực tế mỗi lượt. V1 reference và C02 dùng chung model instance, cùng bộ byte và cùng thứ tự dòng, với cache riêng. Transport snapshot và thứ tự tuần tự được chọn để cô lập sai lệch xử lý media và inference. Chưa đo live downloads, thứ tự hoàn thành future hoặc hiệu năng sản xuất.

Sau khi PO chạy synthetic trên T4, rà bốn trạng thái model, các lỗi thực tế, hàng lệch và thời gian/bộ nhớ. Chỉ dùng snapshot khách hàng sau khi có quyền riêng cho Kaggle. **G1b đầy đủ chờ bằng chứng suy luận trên media được duyệt và quyết định PO.**
