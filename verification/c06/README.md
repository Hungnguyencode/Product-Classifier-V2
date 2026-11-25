# C06 · Benchmark GPU và smoke test C05

## Benchmark synthetic trên Kaggle

1. Sau khi có phê duyệt của PO và quyền sử dụng từ provider, nhập `C06_GPU_Benchmark.ipynb` vào Kaggle ở chế độ private. Mở session mới với **GPU T4 ×2**, bật Internet để tải package và model công khai theo pin.
2. Đặt `RUN_GPU = True`, giữ `ROWS = 72` cho lượt đầu rồi chọn **Run All**. Notebook kiểm tra hai T4 trước khi tải model. Nó sinh duy nhất một snapshot synthetic và chạy Single, Dual Qwen và Hybrid tuần tự trong ba tiến trình riêng.
3. Tải `C06_gpu_report.zip` ở mục Output, kể cả khi một arm báo lỗi. `comparison.json` ghi môi trường, trạng thái từng arm và khác biệt theo index ở mọi trường public. Mỗi arm có `arm.json` cho kết quả và tổng hợp, `trace.json` cho mốc thời gian, mẫu GPU và lỗi phát sinh.

| Arm | Qwen NF4 | RapidOCR | YuNet | CLIP |
| --- | --- | --- | --- | --- |
| Single | GPU0 | CPU | CPU | CPU |
| Dual Qwen | GPU0 và GPU1 | CPU | CPU | CPU |
| Hybrid | GPU0 | CPU | CPU | GPU1 |

Các arm dùng chung byte và SHA-256 của snapshot, policy và prompt V2, bốn model đã pin, runtime đã khóa, 4 CPU workers và giới hạn 8 dòng đang xử lý. Hai cache của engine đều tắt. Corpus mặc định có 72 dòng, gồm PNG/JPEG khác nhau, PDF hai trang, nhiều artwork, thumbnail fallback, ảnh hỏng và dòng thiếu media. Notebook có thể sinh 72–144 dòng. Số nhãn ghi theo kết quả thực tế.

### Đọc số đo

- `setup_seconds` đo khởi tạo CUDA và nạp model. `processing_seconds` gồm xử lý từ lúc tạo job đến khi xác nhận hoàn tất. `wall_seconds` bao gồm cả hai. Throughput dùng `processing_seconds`. Thời gian tải package/model được tách khỏi cả ba arm. Cache file của hệ điều hành có thể ấm dần theo thứ tự chạy.
- `helper_lock_wait` đo chờ khóa trước RapidOCR, YuNet và CLIP. `media_queue`, `media`, `qwen_resize` và `qwen_template` cho thấy thời gian chờ và tiền xử lý. Đối chiếu CPU time, số lõi CPU trung bình, cấu hình thread và context switch để xem dấu hiệu tranh chấp. CPU time từng span đo thread gọi hàm. CPU time cả tiến trình gồm các thread native.
- `ready_wait`, `worker_queue` và `checkpoint` theo dõi thời gian chờ sau decode, chờ worker và ghi SQLite. `qwen_generate` gồm cả chuẩn bị đầu vào, gọi model và giải mã. `qwen_model` đo khoảng gọi model từ phía host. Các span lồng hoặc chạy song song nên tổng thời gian stage có thể lớn hơn wall time.
- `qwen_worker_activity` và độ chồng lấn cho thấy khi nào worker chạy, chờ hoặc cùng gọi Qwen. Đối chiếu với mẫu `nvidia-smi` khoảng mỗi giây để xem mức dùng GPU. Trace và mẫu GPU có chung gốc thời gian. Khoảng gọi Qwen là số đo phía host. Giá trị utilization rỗng nghĩa là thiếu mẫu. RSS là đỉnh của tiến trình arm trên Linux. VRAM ghi đỉnh PyTorch allocated/reserved theo GPU và bộ nhớ thiết bị lấy mẫu. [Tài liệu NVIDIA SMI](https://docs.nvidia.com/deploy/nvidia-smi/index.html).
- Kiểm tra đủ 72 kết quả, tổng PER/FIX/failed, lỗi model và parity trước khi dùng số đo để thay đổi cấu hình. Giữ Single làm mặc định tạm thời. Nếu kết quả sát nhau và ảnh hưởng quyết định, lặp có kiểm soát với cùng corpus để kiểm tra dao động.

Để dựng lại notebook sau khi sửa mã nguồn, chạy `python -X utf8 -m verification.c06.build_notebook` tại repo root.

## Smoke test GPU trên luồng C05

Chỉ chạy sau khi admin đã xác nhận quyền provider và phê duyệt job synthetic theo [runbook C05](../../docs/engineering/C05_RUNBOOK.md). Cấu hình `qwen_devices: [0]`, credential Kaggle bên ngoài repo, URL HTTPS thuộc hostname đã duyệt. Script sinh CSV và sáu ảnh PNG cục bộ. Hãy đặt các PNG ở đúng thư mục HTTPS đã được duyệt để worker truy cập.

```powershell
$env:PYTHONPATH = "src"
$admin = "C:/private/product-classifier-admin.json"
$job = "runtime/jobs/c06-smoke"
$mediaBase = "https://approved-host.example.com/c06-smoke"
python -X utf8 -m verification.c06.benchmark make-smoke runtime/c06-smoke $mediaBase
```

Sau khi media synthetic sẵn sàng, dùng các lệnh sau. Lặp `poll` mỗi 30–60 giây và chỉ gọi `fetch` khi thấy `OUTPUT_READY`.

```powershell
python -X utf8 -m product_classifier.production --admin $admin prepare $job runtime/c06-smoke/products.csv
python -X utf8 -m product_classifier.production --admin $admin submit $job --max-rows 2
python -X utf8 -m product_classifier.production --admin $admin poll $job
python -X utf8 -m product_classifier.production --admin $admin fetch $job
python -X utf8 -m product_classifier.production --admin $admin resume $job
python -X utf8 -m product_classifier.production --admin $admin poll $job
python -X utf8 -m product_classifier.production --admin $admin fetch $job
python -X utf8 -m product_classifier.production --admin $admin results $job
python -X utf8 -m product_classifier.production --admin $admin export $job runtime/c06-smoke/exports
```

Điều kiện đạt gồm `PARTIAL` với 2 đã xử lý và 4 pending, rồi `COMPLETED` với 6 đã xử lý và 0 pending. Giữ hai JSON `fetch` để đối chiếu `engine_job_id`, `parent_checkpoint_sha256` của lượt hai và `checkpoint_sha256` của lượt một. Xác nhận `devices: [0]`, đầy đủ index 0–5, file export đủ dòng, dòng index 4 dùng thumbnail và index 5 failed kỹ thuật do thiếu media. Rà lỗi helper/Qwen trên năm dòng có ảnh. Smoke test không gán trước số PER hay FIX.
