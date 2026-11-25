# C04 · Benchmark V1, V2 single và V2 dual

Chạy trên cùng máy CUDA có hai GPU rảnh. Dùng environment G1b đã duyệt và một snapshot. Kit yêu cầu đúng phiên bản package trực tiếp đã khóa trong [G1b locks](../g1b/locks.py). Dùng PyTorch CUDA sẵn có của environment. Giữ nguyên Torch, CUDA, driver, thiết bị và dependency giữa các lượt.

Từ repo root, tạo snapshot synthetic 24 dòng. Bước này không cần CUDA. Lệnh `provision-models` tùy chọn chỉ tải artifact model công khai vào HF cache và thư mục model local. Chạy lệnh đó khi host được phép truy cập nguồn model. `run` dùng trọng số trong cache và các ONNX đã kiểm checksum.

```powershell
$env:PYTHONPATH = "src"
New-Item -ItemType Directory -Force runtime/c04
python -X utf8 -m verification.c04.benchmark freeze runtime/c04/synthetic.json
# Khi được phép tải model công khai và cache chưa có đủ model
python -X utf8 -m verification.c04.benchmark provision-models runtime/c04/models
# Khi được phép chạy benchmark trên máy CUDA đích
python -X utf8 -m verification.c04.benchmark run runtime/c04/synthetic.json runtime/c04/run-01 runtime/c04/models
```

Nếu dùng snapshot riêng đã được cấp quyền, truyền `--manifest <local-file>` và `--approval <non-secret-reference>` cho `freeze`. Manifest theo [schema G1b](../g1b/README.md). Snapshot đóng băng chứa byte media nên đặt trong vùng lưu trữ riêng tư được duyệt. Suite không dùng workbook benchmark 600 hay FN78.

## Đọc kết quả

`comparison.json` và các `arm.json` ghi runtime, model revisions, hash input, kết quả từng dòng, counts, elapsed, rows/hour, setup time, stage timings, memory PyTorch allocated/reserved và mẫu GPU utilization từ `nvidia-smi` mỗi giây nếu có. Mẫu `nvidia-smi` ghi GPU vật lý và UUID. PyTorch ghi thiết bị CUDA logic. Stage time cộng theo dòng và có thể chồng lấp giữa worker. Thời gian features bao gồm chờ helper dùng chung. Lượt V1 đo thời gian media và giữ export/checkpoint V1. [NVIDIA SMI](https://docs.nvidia.com/deploy/nvidia-smi/index.html).

- Mỗi arm là tiến trình mới, model nạp từ cùng cache đã chuẩn bị, không dùng checkpoint cũ. Cache phân loại và evidence bắt đầu rỗng. V1 giữ thuật toán cache cũ. V2 single và dual dùng cùng hai cache V2 với cùng giới hạn nhớ. Hai arm single và dual dùng cùng CPU helpers. Arm dual yêu cầu đủ hai GPU.
- So `v1-single_vs_v2-single` để thấy tác động của policy, chuẩn hóa và các sửa lỗi V2. So `v2-single_vs_v2-dual` để thấy throughput và sai lệch theo dòng khi thay số Qwen worker. Chênh lệch V1/V2 không tự chứng minh chất lượng tăng. Duyệt sai lệch V2 single/dual trước khi kết luận.
- `comparison_ready=false` khi có arm lỗi, thiếu kết quả hoặc thay đổi environment/input. Khi đo lặp, tạo thư mục report mới và dùng cùng snapshot. Đo CPU stage, GPU idle và memory trước khi gán helper sang GPU. Kit không cài fused kernels.
