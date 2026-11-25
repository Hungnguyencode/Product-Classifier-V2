# C08 · Benchmark chất lượng 600 dòng trên Windows

Chạy từ repo root bằng PowerShell. Cần Python có `openpyxl`. Bước chuẩn bị và tính lại baseline đọc file local, không cần GPU. Giữ input, file adjudication, snapshot và kết quả trong vùng nội bộ có kiểm soát. `cohort.json` chứa toàn bộ trường nguồn, kể cả URL.

## 1. Chuẩn bị cohort và tính hai baseline

```powershell
$env:PYTHONPATH = "src"
$c08 = "runtime/c08-quality"
$reviewed = "C:/Users/Admin/Downloads/Product_Classifier_Benchmark_600_Reviewed_2_labels.xlsx"
python -X utf8 -m verification.c08.benchmark prepare --source-dir legacy/private --reviewed $reviewed --out-dir $c08
python -X utf8 -m verification.c08.benchmark media-template --cohort "$c08/cohort.json" --out "$c08/media-draft.json"
```

Dùng thư mục output mới. Nếu dùng artefact C08 đã chuẩn bị, đặt `$c08 = "runtime/c08-473fd29"` và bắt đầu ở bước 2. Đổi `$reviewed` nếu workbook được lưu ở vị trí khác. Thư mục `--source-dir` chứa root CSV, workbook gốc và ba CSV V1 final. Giữ nguyên tệp nguồn. Tool kiểm SHA-256 workbook, nối theo zero-based `row_index`, đối chiếu các trường nguồn với V1 final và kiểm trọng số theo tầng V1/provider. Tất cả sáu trường lấy từ root CSV. Cả quyền truy cập và mẫu số của phép đo media theo danh sách đầy đủ trong cohort, gồm 69 dòng có danh sách workbook dạng tập con.

`baseline.json` ghi hai phép tái tính từ nhãn dự đoán V1, nhãn người và trọng số. `original` là bộ chính trong khi chờ PO. `proposed_sensitivity` chứa kết quả giả định áp dụng hai đề xuất. Cột `MATCH` không được đọc để chấm.

## 2. Đóng băng byte media đã được phê duyệt

1. Đặt media được cấp quyền vào một thư mục nội bộ riêng, ví dụ `C:/private/c08-media`. Harness chỉ đọc file có sẵn. Điền `approval_ref` bằng mã phê duyệt thực tế.
2. Dùng `references` trong `media-draft.json` tìm `job_row_index`, trường và vị trí của từng ID. Vị trí `designs` đếm từ 0 sau khi tách `|`, trim và bỏ URL lặp trong dòng. URL dùng ở nhiều vị trí chung một ID. Đọc URL tương ứng trong `cohort.json` ở vùng được cấp quyền.
3. Thay mỗi `pending` bằng `{"status":"available","file":"assets/a.png","content_type":"image/png"}` hoặc `{"status":"unavailable","reason":"not_collected"}`. Dùng đường dẫn tương đối dưới thư mục media. Lý do hợp lệ gồm `not_authorized`, `not_found`, `access_denied`, `download_failed`, `not_collected`, `too_large`. Không bỏ ID. Các dòng thiếu byte vẫn được chạy theo quy tắc design/thumbnail và giữ trong mẫu số.

```powershell
$media = "C:/private/c08-media"
python -X utf8 -m verification.c08.benchmark freeze-media --cohort "$c08/cohort.json" --draft "$c08/media-draft.json" --media-dir $media --out "$c08/media-frozen.json"
```

Giữ cùng byte `cohort.json`, `media-frozen.json` và thư mục media cho cả hai lượt. Manifest pin kích thước, loại nội dung và SHA-256 của từng file, cùng lý do thiếu đã khai báo. Mỗi lượt kiểm tra toàn bộ snapshot trước khi nạp model và kiểm lại hash khi đọc. Để đo tập khác hoặc thay media, dùng bộ output mới và chạy lại cả hai engine.

## 3. Chạy V1 rồi V2 Single trên cùng một máy nội bộ

Dùng cùng môi trường CUDA PyTorch và bộ package pin trực tiếp của C05. Cache Hugging Face local phải có sẵn revision Qwen và CLIP đã pin. Thư mục `--models` chứa ba ONNX RapidOCR và file YuNet đã xác minh trong `runtime_v2.py`. Admin chuẩn bị các artifact công khai này trước, tách khỏi thư mục dữ liệu. Harness đặt Hugging Face ở chế độ offline và không tải artwork từ URL.

```powershell
$models = "C:/private/c08-models"
python -X utf8 -m verification.c08.benchmark run --engine v1 --cohort "$c08/cohort.json" --media "$c08/media-frozen.json" --media-dir $media --models $models --out "$c08/v1.json"
python -X utf8 -m verification.c08.benchmark run --engine v2 --cohort "$c08/cohort.json" --media "$c08/media-frozen.json" --media-dir $media --models $models --out "$c08/v2.json"
python -X utf8 -m verification.c08.benchmark evaluate --cohort "$c08/cohort.json" --v1 "$c08/v1.json" --v2 "$c08/v2.json" --out "$c08/comparison.json"
```

Hai lượt là tiến trình riêng, GPU0 chạy Qwen, ba helper trên CPU. V1 dùng thứ tự index ổn định và hành vi cache V1 đã khóa. V2 dùng cấu hình cache mặc định của engine. Thời gian setup và xử lý ghi riêng, số dòng/giờ tính trên toàn lượt xử lý kể cả lỗi, không gồm chuẩn bị snapshot. Tổng thời gian các worker có thể lớn hơn wall time. So sánh dùng cùng commit/source, GPU, môi trường, cohort và manifest. Thiếu output một dòng là lỗi kiểm tra. Dòng đã được engine xác nhận failed vẫn được tính.

## 4. Ghi adjudication khi PO đã quyết định

Tạo file JSON private với `po_reference` là mã phê duyệt thực tế, `workbook_sha256` bằng `source_sha256.workbooks` trong `baseline.json` và `decisions` chứa đúng hai mục từ `proposed_changes`. Mỗi mục giữ nguyên `sample_id`, `original_row_index`, `original`, `proposed` và thêm `decision` là `apply_proposal` hoặc `retain_original`, cùng `rationale`. Thêm `--adjudication C:/private/c08-adjudication.json` vào lệnh `evaluate` và chọn `--out` mới. Giữ lại cả hai bộ nhãn nguồn. S567 giữ PER và còn chờ phân xử.

Score báo raw và weighted theo trọng số V1 ban đầu, coverage, conditional/all-cohort, false positives và false negatives, failed theo nhãn người, nhóm provider và tập cả hai engine xử lý được. Accuracy toàn cohort tính failed là sai. Recall toàn cohort tính failed có nhãn người PER là bỏ sót. So sánh V1 lịch sử với V1 chạy lại và V1 với V2 được ghi riêng.

[Kế hoạch holdout độc lập](../../docs/engineering/C08_HOLDOUT_PLAN.md) và [bàn giao C08](../../docs/engineering/C08_REPORT.md).
