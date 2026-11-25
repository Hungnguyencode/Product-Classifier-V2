# C08 · Benchmark chất lượng 600 dòng trên Windows

Để chạy inference trên Kaggle sau khi được duyệt, dùng [runbook kit GPU C08](GPU_RUNBOOK.md). Các lệnh dưới đây vẫn hỗ trợ máy CUDA nội bộ.

Chạy từ repo root bằng PowerShell. Cần Python có `openpyxl`. Bước chuẩn bị và tính lại baseline đọc file local, không cần GPU. Giữ input, file adjudication, snapshot và kết quả trong vùng nội bộ có kiểm soát. `cohort.json` chứa toàn bộ trường nguồn, kể cả URL.

## 1. Chuẩn bị cohort và tính baseline PO

```powershell
$env:PYTHONPATH = "src"
$c08 = "runtime/c08-po-final"
$labels = "runtime/c08-473fd29/po-labels-v1.json"
$reviewed = "C:/Users/Admin/Downloads/Product_Classifier_Benchmark_600_Reviewed_2_labels.xlsx"
python -X utf8 -m verification.c08.benchmark prepare --source-dir legacy/private --reviewed $reviewed --po-labels $labels --out-dir $c08
```

Dùng thư mục output mới nếu chạy `prepare`. Nếu đã có `runtime/c08-po-final/cohort.json`, giữ ba biến ở trên và chuyển sang bước 2. Trên máy khác, chép manifest PO qua kênh nội bộ đã duyệt. Thư mục `--source-dir` chứa root CSV, workbook gốc và ba CSV V1 final. Harness xác minh SHA-256 workbook, nối theo `row_index` và lấy đủ sáu trường từ root, kể cả 69 dòng có danh sách thiết kế trong workbook ngắn hơn.

`baseline.json` dùng `po_confirmed` làm chuẩn chính. Hai kết quả `original` và `proposed_sensitivity` giữ để tái lập. Trọng số gốc giữ nguyên. Harness tính lại từ nhãn và dự đoán, bỏ qua `MATCH`. Nếu chỉ cần tính lại baseline từ cohort đã có, dùng `baseline --cohort "$c08/cohort.json" --po-labels $labels --out "$c08/baseline-replay.json"` với cùng module.

## 2. Đóng băng media theo phạm vi đã duyệt

Tạo inventory một lần để tổ chức cache nội bộ. Mỗi ID map tới một hoặc nhiều vị trí của URL trong `cohort.json`. Vị trí `designs` đếm từ 0 sau khi tách `|`, trim và bỏ URL lặp trong dòng. Cache có thể dùng tên `m00001.png`, `m00002.pdf`, v.v. Tên file khớp ID. Với file nằm trong thư mục con hoặc không thể đổi tên, ghi mapping riêng trong `file_overrides` của phạm vi.

```powershell
python -X utf8 -m verification.c08.benchmark media-inventory --cohort "$c08/cohort.json" --out "$c08/media-inventory.json"
$cohortSha = (Get-FileHash "$c08/cohort.json" -Algorithm SHA256).Hash.ToLowerInvariant()
$cohortSha
```

Admin lưu một JSON phạm vi ngoài Git, ví dụ `C:/private/c08-media-scope.json`. Điền SHA-256 ở trên, mã phê duyệt thật và điều kiện của phạm vi. Chỉ dùng `"all_cohort_refs"` khi văn bản duyệt bao phủ toàn bộ nhóm media, trừ ngoại lệ đã ghi. Khi quyền chỉ bao phủ một phần, `eligible` là mảng các ID được duyệt. Mẫu sau có giá trị rỗng để chưa thể cấp quyền.

```json
{
  "version": 1,
  "cohort_sha256": "",
  "approval_ref": "",
  "scope_note": "",
  "eligible": [],
  "exceptions": {},
  "file_overrides": {}
}
```

`exceptions` là map ID sang lý do loại, ví dụ `{"m00010":"not_authorized"}`. `file_overrides` là map ID đã được duyệt sang đường dẫn tương đối bên dưới thư mục media. Khi có nhiều file cùng ID, harness ghi `ambiguous_local_file` cho đến khi chỉ rõ một file. Harness kiểm byte, nhận dạng và giải mã file có sẵn, rồi tự ghi thiếu, hỏng, không đọc được hoặc vượt giới hạn. Với PDF cần cài PyMuPDF đã pin. Không cần điền 1.089 trạng thái bằng tay.

```powershell
$media = "C:/private/c08-media"
$scope = "C:/private/c08-media-scope.json"
python -X utf8 -m verification.c08.benchmark freeze-media --cohort "$c08/cohort.json" --scope $scope --media-dir $media --out "$c08/media-frozen.json"
```

Giữ cùng byte cohort, manifest và media cho cả hai lượt. Manifest lưu SHA-256 phạm vi, hash và kích thước từng file, cùng một trạng thái cho mọi tham chiếu. Mỗi lượt kiểm lại snapshot trước khi nạp model và khi đọc. Dòng thiếu media vẫn được xử lý theo thứ tự design/thumbnail và tính trong mẫu số. Để bổ sung file cache còn thiếu từ các nguồn HTTPS có quyền, xem tham số `--fetch-missing` trong [runbook GPU](GPU_RUNBOOK.md).

## 3. Chạy V1 rồi V2 Single trên cùng một máy nội bộ

Dùng cùng môi trường CUDA PyTorch và bộ package pin trực tiếp của C05. Cache Hugging Face local phải có sẵn revision Qwen và CLIP đã pin. Thư mục `--models` chứa ba ONNX RapidOCR và file YuNet đã xác minh trong `runtime_v2.py`. Admin chuẩn bị các artifact công khai này trước, tách khỏi thư mục dữ liệu. Harness đặt Hugging Face ở chế độ offline và không tải artwork từ URL.

```powershell
$models = "C:/private/c08-models"
python -X utf8 -m verification.c08.benchmark run --engine v1 --cohort "$c08/cohort.json" --media "$c08/media-frozen.json" --media-dir $media --models $models --out "$c08/v1.json"
python -X utf8 -m verification.c08.benchmark run --engine v2 --cohort "$c08/cohort.json" --media "$c08/media-frozen.json" --media-dir $media --models $models --out "$c08/v2.json"
python -X utf8 -m verification.c08.benchmark evaluate --cohort "$c08/cohort.json" --po-labels $labels --v1 "$c08/v1.json" --v2 "$c08/v2.json" --out "$c08/comparison.json"
```

Hai lượt là tiến trình riêng, GPU0 chạy Qwen, ba helper trên CPU. V1 dùng thứ tự index ổn định và hành vi cache V1 đã khóa. V2 dùng cấu hình cache mặc định của engine. Thời gian setup và xử lý ghi riêng, số dòng/giờ tính trên toàn lượt xử lý kể cả lỗi, không gồm chuẩn bị snapshot. Tổng thời gian các worker có thể lớn hơn wall time. So sánh dùng cùng commit/source, GPU, môi trường, cohort và manifest. Thiếu output một dòng là lỗi kiểm tra. Dòng đã được engine xác nhận failed vẫn được tính.

Score dùng bộ PO làm chuẩn, báo raw và weighted, coverage, conditional/all-cohort, lỗi dự đoán, failed theo nhãn người, provider và tập cả hai engine xử lý được. Accuracy toàn cohort tính failed là sai. Recall toàn cohort tính failed có nhãn người PER là bỏ sót.

[Kế hoạch holdout độc lập](../../docs/engineering/C08_HOLDOUT_PLAN.md) và [bàn giao C08](../../docs/engineering/C08_REPORT.md).
