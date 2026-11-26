# C08 · Bàn giao kit GPU

Nhánh `feature/quality-benchmark`, base `3df3255537c91700dcddf5b541d5a627acf15e9d`. Baseline V1 theo nhãn PO tái lập từ cohort 600 và manifest local. SHA-256 báo cáo vẫn là `161cfb4c8bd0345a6486e7ed6e88f33aa3eafaf3d813e656342184ad0e1a682a`. Weighted accuracy / precision / recall / F1 lần lượt đạt 83,042024% / 95,892158% / 43,615114% / 59,958845%.

## Quyết định kỹ thuật

- C08 cung cấp mapping, snapshot local, adapter inference và evaluator. C06 cung cấp mô hình chạy độc lập theo arm với cùng byte và cùng runtime. C07 cung cấp mẫu đóng gói worker/bundle và kiểm checkpoint từng lượt. Kit dùng bộ nạp package/model và kiểm SQLite của C05. Kaggle nhận một bundle private và PO điều khiển hai lượt độc lập. Điều này cho phép media lớn dùng gói file thay vì nhúng vào payload script của C07.
- Batch freeze kiểm cache trước, chỉ tải URL còn thiếu nếu scope cho phép và khớp HTTPS allowlist. Dùng transport C05 để kiểm redirect và địa chỉ public. Mỗi tham chiếu vẫn có trạng thái, hash nếu có byte và lý do nếu thiếu. Bundle dedup thêm theo SHA-256 byte. Nội dung nguồn có thể đã đổi so với lần V1 lịch sử.
- Runner nhận bốn trường sản phẩm giữ nguyên, hai trường media thay bằng alias và mapping index. Nhãn người, trọng số, URL nguồn và V1 lịch sử ở local. Qwen chỉ chạy GPU0. Hai arm dùng checkpoint native độc lập. V1 phục hồi JSONL theo thứ tự cố định. V2 kiểm SQLite và giữ các bản ghi đã commit. Cache V2 khởi động lại khi resume. Chỉ các checkpoint đã công bố sau lượt dừng sạch có thể dùng để resume ở phiên khác.
- Evaluation local báo riêng V1 lịch sử so với V2 và V1 replay so với V2, kèm raw/weighted, coverage, failed, provider, chuyển lỗi và timing của hai lượt chạy thật. V1 lịch sử giữ riêng, dùng để tham chiếu khi media hoặc runtime lịch sử khác.

## Bằng chứng offline

| Kiểm tra | Kết quả |
| --- | --- |
| `python -X utf8 -m pytest -q tests/parity/test_quality_benchmark.py tests/parity/test_engine_v2.py tests/parity/test_final_verification.py tests/io -ra` | 45 đạt, 0 lỗi, 0 bỏ qua. |
| C08 `baseline` với file local thật | Khớp byte với báo cáo PO đã khóa. |
| Bundle và hai lượt offline | Import độc lập, không chứa nhãn/trọng số, hash sai bị từ chối, resume giữ index và kết quả, evaluator nhận đủ dòng. HTTP, GPU và model được giả lập. |

## Quy mô và bước tiếp theo

Ước tính khoảng 2 giờ xử lý cho cả 600 dòng mỗi arm dựa trên 514,42 dòng/giờ V1 C04 và 731,68 dòng/giờ V2 C06. Dự trù khoảng 2–3 giờ GPU cho cả hai arm với ít lượt setup. Kích thước artwork, số trang, cache, lỗi media và việc chia lượt có thể làm thời gian khác đáng kể. Chưa đo tải thật. Chọn T4 16 GiB như cấu hình đã xác minh. C04/C06 từng ghi khoảng 3,4 GiB PyTorch peak allocated cho Qwen hoạt động. Dự trù khoảng 10–15 GiB cho package, model cache và file tạm ngoài dung lượng archive, bản giải nén và checkpoint. Lệnh pack in chính xác số byte bundle sau dedup.

Cần quyền batch của nguồn nếu tải media còn thiếu và quyền provider/dữ liệu thật nếu lên Kaggle. Có thể chuẩn bị snapshot hoàn toàn local hoặc chạy trên CUDA nội bộ. Chưa tải media khách hàng, tạo bundle thật, upload, mở cloud job hoặc chạy prediction thật. Holdout và UI giữ nguyên. [Lệnh PowerShell và cell Kaggle](../../verification/c08/GPU_RUNBOOK.md).

## C08-Final · Kiểm tra từ commit 0529e79

- Đã kiểm tra bundle, runtime Single GPU, hai định dạng checkpoint và evaluator. Bundle rỗng bị từ chối. Import predictions GPU đối chiếu với `bundle.json` local. Worker in SHA-256 của file predictions ở lượt hoàn tất. Hai so sánh lịch sử → V2 và V1 replay → V2 tiếp tục tách riêng.
- Cohort có 600 dòng và 1.089 tham chiếu media. Trong đó 1.073 HTTPS và 16 HTTP. Trong các vị trí local đã kiểm tra, chưa có media nào có mapping xác minh. Một JPEG chỉ trùng basename và có 32.818.263 byte, vượt giới hạn 31.457.280 byte. Hai ZIP runtime chứa artifact kết quả và không chứa media benchmark. Chưa thấy snapshot đã duyệt hoặc file phạm vi.
- YuNet có bốn bản sao đúng SHA-256 ở Downloads và các thư mục kết quả bên dưới. Chưa tìm thấy ba ONNX RapidOCR hoặc cache model Qwen và CLIP ở các vị trí đã kiểm tra. Máy local có RTX 2050 4 GiB và thiếu PyTorch CUDA, PyMuPDF. Kaggle có thể nạp pin công khai khi được phép chạy và có Internet.
- `python -X utf8 -m pytest -q tests/parity/test_quality_benchmark.py tests/parity/test_engine_v2.py tests/parity/test_final_verification.py tests/parity/test_production_backend.py tests/parity/test_remote_backend.py tests/io -ra` đạt **57 ca trong 20,06 giây**, 0 lỗi, 0 skip. Hai nhánh resume chạy qua engine và checkpoint thật với model/GPU giả lập. Bộ 58 ca của PO dùng làm mốc riêng. Chưa thực thi GPU thật hoặc xác minh mount và tải artifact trên Kaggle.
