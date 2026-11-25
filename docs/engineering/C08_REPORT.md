# C08 · Bàn giao benchmark chất lượng offline

Nhánh `feature/quality-benchmark` từ main `473fd296ba8f61e447a8ab656304c83d8b6feb1e`. PO xác nhận trước C08 rằng A06 qua 49 test regression và C07 GPU synthetic đạt. C08 giữ Single, bốn model, pin, prompt, policy và UI hiện tại.

## Baseline tái lập từ file thật

| Bộ nhãn người | TP / FP / FN / TN | Accuracy | Precision | Recall | F1 |
| --- | --- | ---: | ---: | ---: | ---: |
| Gốc | 190 / 10 / 78 / 322 | 82,6059% | 95,8922% | 42,9713% | 59,3477% |
| Đề xuất | 190 / 10 / 76 / 324 | 83,0415% | 95,8922% | 43,6143% | 59,9581% |

Confusion là raw. Phần trăm là weighted theo V1/provider. Đã xác minh hash hai workbook, 600 Sample ID và index duy nhất, 200 dự đoán V1 PER, 400 V1 FIX, tổng weight 3.882 trong sai số số thực. Hai đề xuất PER → FIX là S023 (2388) và S113 (4388). 598 nhãn giữ nguyên, gồm S567 (3207) vẫn PER chờ phân xử. Hai ô MATCH stale được bỏ qua. Có 69 danh sách thiết kế dạng tập con và workbook thiếu size. Mapping lấy cả sáu trường từ CSV gốc.

Nguồn root, workbook gốc và ba V1 final CSV ở `legacy/private/`. Workbook reviewed ở `C:/Users/Admin/Downloads/Product_Classifier_Benchmark_600_Reviewed_2_labels.xlsx`. Kết quả chuẩn bị local trong `runtime/c08-473fd29/` gồm `cohort.json`, `baseline.json` và `media-draft.json` với 1.089 tham chiếu duy nhất. Thư mục này được Git bỏ qua.

## Kiểm thử và nghiệm thu còn mở

| Lệnh | Kết quả |
| --- | --- |
| `python -X utf8 -m pytest -q tests/parity/test_quality_benchmark.py tests/parity/test_engine_v2.py tests/parity/test_final_verification.py tests/io -ra` | **41 đạt, 0 lỗi, 0 bỏ qua**, Python 3.12.6. |
| CLI `prepare` và `media-template` trên nguồn private thật | Thành công. Baseline và bộ template tái lập được. |

Các ca cục bộ kiểm mapping, hash media, xác nhận adjudication, lỗi kỹ thuật, coverage, ghép cặp và hai engine với adapter giả lập. Chưa chạy V1/V2 trên media khách hàng. Cần snapshot media được cấp quyền và môi trường CUDA có đủ artifact pin, sau đó chạy hai lượt cục bộ theo [runbook Windows](../../verification/c08/README.md). Máy hiện tại chưa cài PyTorch CUDA. Xác nhận PO cho hai đề xuất và adjudication S567 còn chờ. Holdout mới ở bước [kế hoạch](C08_HOLDOUT_PLAN.md). Chưa upload, chạy cloud hoặc merge.
