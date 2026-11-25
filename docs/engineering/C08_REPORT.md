# C08 · Bàn giao benchmark chất lượng offline

Nhánh `feature/quality-benchmark` từ main `473fd296ba8f61e447a8ab656304c83d8b6feb1e`. PO xác nhận trước C08 rằng A06 qua 49 test regression và C07 GPU synthetic đạt. C08 giữ Single, bốn model, pin, prompt, policy và UI hiện tại.

## Baseline tái lập từ file thật

| Bộ nhãn người | TP / FP / FN / TN | Accuracy | Precision | Recall | F1 |
| --- | --- | ---: | ---: | ---: | ---: |
| Gốc | 190 / 10 / 78 / 322 | 82,6059% | 95,8922% | 42,9713% | 59,3477% |
| Đề xuất | 190 / 10 / 76 / 324 | 83,0415% | 95,8922% | 43,6143% | 59,9581% |
| PO xác nhận (chuẩn chính) | 190 / 10 / 76 / 324 | 83,042024% | 95,892158% | 43,615114% | 59,958845% |

Confusion là raw. Phần trăm trong bảng là weighted theo V1/provider. Với bộ PO, raw accuracy, precision, recall và F1 lần lượt là 85,666667%, 95,000000%, 71,428571% và 81,545064%. PO giữ S023 (2388) là PER, đổi S113 (4388) và S567 (3207) thành FIX. Tổng cộng có hai thay đổi so với workbook gốc.

Đã xác minh hash hai workbook, 600 Sample ID và index duy nhất, 200 dự đoán V1 PER, 400 V1 FIX, tổng trọng số 3.882 trong sai số số thực. Harness bỏ qua MATCH. Mapping lấy đủ sáu trường từ root CSV, gồm danh sách thiết kế đầy đủ cho 69 dòng.

Nguồn root, workbook gốc và ba V1 final CSV ở `legacy/private/`. Workbook reviewed ở `C:/Users/Admin/Downloads/Product_Classifier_Benchmark_600_Reviewed_2_labels.xlsx`. Manifest PO phiên bản `c08-po-final-v1` nằm ở `runtime/c08-473fd29/po-labels-v1.json`, SHA-256 `d1f61e92c45a4cf7f1d226f91c86ae32c7ffdd38fe9017118b18f06986b56163`. `runtime/c08-po-final/` chứa cohort và báo cáo baseline mới. Manifest private và dữ liệu nằm ngoài Git.

## Kiểm thử và nghiệm thu còn mở

| Lệnh | Kết quả |
| --- | --- |
| `python -X utf8 -m pytest -q tests/parity/test_quality_benchmark.py tests/parity/test_engine_v2.py tests/parity/test_final_verification.py tests/io -ra` | **43 đạt, 0 lỗi, 0 bỏ qua**, Python 3.12.6. |
| CLI `prepare` và `media-inventory` trên nguồn private thật | Cohort 600 dòng giữ nguyên byte. Baseline PO khớp đến sáu số thập phân. Inventory có 1.089 tham chiếu duy nhất. |

Kiểm thử xác minh nhãn PO có thể giữ lại một nhãn gốc và đổi một nhãn ngoài đề xuất. Kiểm thử media xác minh phạm vi hàng loạt, ngoại lệ, hash, file thiếu/hỏng/không đọc được và từ chối byte ngoài phạm vi. Hai engine chạy offline với adapter giả lập.

Chưa có xác nhận quyền media khách hàng hoặc snapshot được duyệt. Máy hiện tại chưa cài PyTorch CUDA. Sau khi có hai điều kiện này, dùng [runbook Windows](../../verification/c08/README.md) để đóng băng snapshot và chạy V1/V2 cùng một máy nội bộ. Holdout mới ở bước [kế hoạch](C08_HOLDOUT_PLAN.md). Chưa upload, chạy cloud hoặc merge.
