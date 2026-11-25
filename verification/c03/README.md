# C03 · PoC Kaggle 24 dòng

## Chuẩn bị local

Tại thư mục gốc repo, dùng Python 3.11+ và Pillow để tạo corpus. Chỉ cần CLI Kaggle khi thực hiện các thao tác với provider. Auth do CLI quản lý bên ngoài repo, ví dụ OAuth hoặc `KAGGLE_API_TOKEN` do môi trường cung cấp. Không nhập token vào lệnh C03, notebook hoặc thư mục job. [CLI và xác thực](https://github.com/Kaggle/kaggle-cli/blob/main/docs/README.md).

```powershell
$env:PYTHONPATH = "src"
$job = "runtime/jobs/c03-synthetic"
python -X utf8 -m product_classifier.remote prepare $job --owner YOUR_KAGGLE_USERNAME
python -X utf8 -m product_classifier.remote status $job
```

`prepare` tạo snapshot 24 dòng từ corpus synthetic G1b, gói source tham chiếu và ghi SHA-256. Bước này chạy hoàn toàn local. Dùng một thư mục rỗng cho mỗi job mới.

## Chạy G2 sau khi được phép

Chỉ chạy các lệnh bên dưới sau khi có phê duyệt bằng văn bản và xác nhận provider cho phép mục đích, tài khoản, dữ liệu và thiết bị đã chọn. Dùng mã tham chiếu phê duyệt có thật, dạng không bí mật. [Điều khoản Kaggle](https://www.kaggle.com/terms), [quyền riêng tư](https://www.kaggle.com/privacy).

```powershell
kaggle --version
python -X utf8 -m product_classifier.remote submit $job --approval YOUR_APPROVAL_REF --provider-permitted --max-rows 10
python -X utf8 -m product_classifier.remote poll $job
```

Lặp `poll` cách 30–60 giây. Khi thấy `OUTPUT_READY`, tải artifact và kiểm tra `PARTIAL`, `processed=10`, `pending=14`. Lệnh resume dùng lại byte input và checkpoint đã kiểm tra, chạy thêm 14 dòng trên private kernel mới. Thứ tự dòng theo snapshot. [Kaggle kernel push, status và output](https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md).

```powershell
python -X utf8 -m product_classifier.remote fetch $job
python -X utf8 -m product_classifier.remote resume $job --approval YOUR_APPROVAL_REF --provider-permitted
python -X utf8 -m product_classifier.remote poll $job
# Sau khi poll trả OUTPUT_READY
python -X utf8 -m product_classifier.remote fetch $job
```

Kết quả nằm trong `result-a1.zip` và `result-a2.zip` dưới thư mục job. Tải `summary.json`, `rows.json` và `checkpoint.jsonl` từ ZIP để kiểm tra số liệu. Lượt 2 cần `COMPLETED`, 24 dòng duy nhất, 0 dòng pending và giữ nguyên phần checkpoint cũ. `rows.json` chỉ có trường kết quả phục vụ UI. Checkpoint nội bộ chứa evidence V1 của corpus synthetic.

Mỗi lần gửi tạo một private script với `NvidiaTeslaT4`, dùng `cuda:0`. GPU shape có thể hiển thị hai T4. Các pin package/model lấy từ kit G1b đã chạy thành công theo thông tin PO. Kaggle giữ bản PyTorch CUDA sẵn có. Khi resume, runtime so phiên bản Python, Torch, CUDA, loại GPU và package đã đo, trước khi tải trọng số. [Metadata CLI](https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels_metadata.md), [lock đã dùng trong G1b](../g1b/locks.py).

`--max-seconds` mặc định 1.800 giây sau model setup. Worker dừng tại ranh giới dòng sau khi đã ghi checkpoint. Timeout provider có thêm 1.800 giây cho setup và công bố kết quả. Hard kill và mất quota có thể làm artifact không tải được. Nếu submit lỗi mơ hồ, trạng thái local giữ `SUBMITTING`. Poll ref đã lưu và xác minh trên Kaggle trước khi cân nhắc một job mới. C03 không tự gửi lại. UI contract nằm trong [C03_CONTRACT.md](../../docs/engineering/C03_CONTRACT.md).

## Xác minh media được cấp quyền sau đó

Dùng snapshot 20–30 dòng theo [schema G1b](../g1b/README.md) và một dataset Kaggle đã được phê duyệt, xác nhận riêng tư. C03 chỉ đính kèm tham chiếu trong metadata. Mã tham chiếu quyền dữ liệu phải khớp `authorization_id` trong manifest. Tính SHA-256 trên byte file manifest đã gắn.

```powershell
$verifyJob = "runtime/jobs/c03-verification"
python -X utf8 -m product_classifier.remote prepare-verification $verifyJob --owner YOUR_KAGGLE_USERNAME --dataset YOUR_KAGGLE_USERNAME/PRIVATE_DATASET --manifest-path snapshot.json --snapshot-sha256 YOUR_MANIFEST_SHA256 --row-count 24 --data-approval YOUR_DATA_APPROVAL_REF
python -X utf8 -m product_classifier.remote submit $verifyJob --approval YOUR_RUN_APPROVAL_REF --provider-permitted
```

Poll và fetch như trên. Chế độ này chạy hai lượt đối chiếu đầy đủ bằng kit G1b và xuất `verification.json`. Chế độ clean stop/resume áp dụng cho job synthetic. Thu thập báo cáo để PO xét G1b. Việc chạy PoC, khả năng tải output sau clean stop và quyền provider vẫn cần chứng cứ thực tế trước khi duyệt G2.
