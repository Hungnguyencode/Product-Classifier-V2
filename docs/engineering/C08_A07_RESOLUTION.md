# C08-Final · Xử lý phát hiện A07

Nhánh `feature/quality-benchmark` từ `16c3c24`. Đối chiếu báo cáo `A07_C08_BENCHMARK_AUDIT.md` tại `22f43ac` với triển khai trước khi sửa.

| Phát hiện | Tình trạng tại `16c3c24` | Bằng chứng sau sửa |
| --- | --- | --- |
| MAJOR-01 · Media và mẫu số | Đã tách hai so sánh V1, tính raw/weighted và giữ cohort. Chưa có tầng media, lý do failed hoặc mẫu số paired bị loại theo nhãn/trọng số. | Hai arm ghi tầng media từ kết quả decode trước khi suy luận. Evaluator đối chiếu tầng theo dòng và báo đầy đủ design, degraded/thumbnail và không media. Thêm lỗi media vs inference/runtime, cảnh báo trên dòng completed, và phân bố nhãn/trọng số bị loại theo arm và hợp hai arm. Tầng media lịch sử thể hiện snapshot hiện tại. Lịch sử tải từng artwork chưa được xác minh. |
| MAJOR-02 · Định danh thực thi | Bundle đã kiểm hash/model lúc load. Import GPU đã kiểm định danh bundle; SHA file chỉ đối chiếu thủ công. Evaluator thiếu pin/policy theo arm. SQLite V2 GPU gắn input alias. | Pinned `MODEL_REVISIONS` và policy V1/V2 được kiểm riêng; import GPU yêu cầu hash dự đoán từ log và bundle local. SQLite ký theo SHA-256 media; test từ chối fingerprint theo input alias. |
| MAJOR-03 · Resume và timing | Đã giữ prefix kể cả failed và kiểm parent hash trước resume. Chưa có ledger, không khóa ranh giới chunk, đọc bytes SQLite trực tiếp. | Backup SQLite, test WAL và fingerprint. Ledger giữ duy nhất một ticket chờ cho mỗi arm, nhận đúng artifact/checkpoint mới nhất rồi mới đặt lượt tiếp. Hai arm dùng cùng ngân sách và evaluator kiểm đúng chunk boundaries. Timing ghi setup từng lượt và khác biệt cache. Ledger điều phối local trong một worktree. Kaggle session độc lập không chia sẻ khóa. |
| MINOR-01 · Đường dẫn | Worker đã resolve khi kiểm hash. Snippet dùng root chưa chuẩn hóa và kế thừa PYTHONPATH. | Cell chuẩn hóa root và resume path, dùng `cwd=root` và `python -E`. |
| MINOR-02 · Runtime | C05 đã dùng package/model pin và kiểm runtime. Hướng dẫn thiếu chi tiết cách giữ cùng môi trường và phụ thuộc RapidOCR. | Runbook ghi điều kiện pin môi trường, T4 Single, các nguồn model, phiên bản ghi nhận và xử lý khi setup lệch. |
| MINOR-03 · Media | Chặn host/redirect không duyệt, freeze JPEG strict. Tải gộp nhiều lỗi và có thể để file đích ghi dở. | Mã riêng cho 401/403, 404/410, quá cỡ, timeout, redirect, rate limit và decode hỏng. File được ghi tạm, flush, rồi replace nguyên tử dưới khóa. Hai arm dùng cùng snapshot strict; V1 lịch sử có thể từng nhận JPEG cắt cụt. |

Các mục A07 đã PASS về 600 dòng, baseline, bảo mật bundle và công thức metric vẫn giữ. Nhãn, trọng số, policy, prompt, model revisions, UI và holdout không bị sửa.

## Kiểm thử

- Lượt cuối đạt **91 pass trong 31,85 giây, 0 fail, 0 skip**. Gồm 86 ca regression và 5 ca từ commit A07 trên bản sao fixture local theo contract mới, với ngân sách chunk cố định và trường media cohort. Worktree Antigravity và mã test gốc tại commit A07 giữ nguyên. Lượt đầu bị WinError 10013 ở tám test loopback UI, đã chạy lại với quyền localhost.
- Chấm lại baseline PO từ file local cho SHA-256 giống hệt báo cáo đã đóng băng `161cfb4c8bd0345a6486e7ed6e88f33aa3eafaf3d813e656342184ad0e1a682a`.

```powershell
$env:PYTHONPATH = "src;."
python -X utf8 -m pytest -q tests/fixture_checks tests/parity/test_quality_benchmark.py tests/parity/test_engine_v2.py tests/parity/test_final_verification.py tests/parity/test_production_backend.py tests/parity/test_remote_backend.py tests/ui tests/io runtime/c08-final-qa/test_a07_updated_contract.py -ra --tb=short
```

[Runbook Windows/Kaggle](../../verification/c08/GPU_RUNBOOK.md) dùng `freeze-media → gpu_bundle → reserve → chạy cell → accept` rồi `evaluate` local. Cần đóng gói lại theo mã mới trước lượt thật vì artifact cũ thiếu trường media/chunk/ticket và chữ ký SQLite cũ. Chưa chạy GPU, tải media khách hàng, upload hay merge.
