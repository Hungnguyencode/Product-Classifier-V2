# R03-GPU-01 · Worker C05 trên Linux CUDA

Launcher `product_classifier.linux_worker` gọi `production_worker.run()` với đường dẫn tường minh. Kaggle vẫn dùng entry point cũ. Worker giữ V2 Baseline, Qwen NF4 trên `cuda:0`, RapidOCR, YuNet và CLIP trên CPU và hợp đồng PER/FIX. Lượt lỗi kỹ thuật vẫn xuất ZIP C05 `FAILED` chỉ có `summary.json` nếu attempt đã qua kiểm tra đầu vào. Dòng xử lý lỗi trong một lượt hoàn chỉnh giữ classification rỗng.

## 1. Chuẩn bị máy và runtime sau phê duyệt

- Linux x86-64, một GPU NVIDIA tương thích, **16 GB VRAM** là cấu hình khởi đầu đề xuất. Dùng driver phù hợp CUDA 13.0 và GPU cụ thể. NVIDIA đặt ngưỡng tương thích chung CUDA 13.x ở nhánh 580 trở lên, còn khởi tạo thực tế phải qua preflight. Dành RAM cho ba helper CPU, giải mã ảnh và bootstrap, cùng ổ bền vững đủ cho cache model, workspace và các ZIP. Chọn GPU vật lý bằng `CUDA_VISIBLE_DEVICES` nếu máy có nhiều GPU. Bên trong tiến trình, worker luôn dùng thiết bị logic 0. [Tương thích driver CUDA](https://docs.nvidia.com/deploy/cuda-compatibility/latest/minor-version-compatibility.html)
- Dùng checkout đúng commit và Python **3.13.16**, cùng phiên bản Python đã ghi ở H03. Cài PyTorch **2.11.0+cu130** và torchvision tương ứng, rồi nạp đúng gói C05 từ `PACKAGES`. Preflight sẽ báo thiếu GPU, import lỗi, sai package hoặc lỗi khởi tạo model. [Wheel PyTorch 2.11.0](https://pytorch.org/get-started/previous-versions/#v2110)
- Chỉ chạy dưới tài khoản dịch vụ có quyền đọc dữ liệu cần thiết. Cấu hình SSH key ngoài repo, xác minh fingerprint host key qua kênh quản trị độc lập và dùng `StrictHostKeyChecking=yes`. Dùng mạng nội bộ hoặc VPN và volume riêng. Giới hạn outbound theo phạm vi vận hành. Để lấy model ban đầu, cần kho gói đã được duyệt, Hugging Face và ModelScope hoặc cache đã xác minh.

Chạy Bash trên máy được phép, từ root của checkout. Tạo thư mục dữ liệu trên volume bền vững trước, rồi điều chỉnh đường dẫn nếu môi trường dùng vị trí khác.

```bash
set -euo pipefail
umask 077
export PC_GPU_ROOT="$HOME/c05-private"
export HF_HOME="$PC_GPU_ROOT/cache/huggingface"
export CUDA_VISIBLE_DEVICES=0
mkdir -p "$HF_HOME" "$PC_GPU_ROOT/cache/helpers" "$PC_GPU_ROOT/fixtures"
python3.13 -c 'import platform; assert platform.python_version() == "3.13.16"'
python3.13 -m venv "$PC_GPU_ROOT/venv"
source "$PC_GPU_ROOT/venv/bin/activate"
export PYTHONPATH="$PWD/src"
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv
python -m pip install --index-url https://download.pytorch.org/whl/cu130 \
  'torch==2.11.0+cu130' 'torchvision==0.26.0+cu130'
python - <<'PY' > "$PC_GPU_ROOT/c05-requirements.txt"
from product_classifier.production_worker import PACKAGES
for name, version in PACKAGES.items():
    print(f"{name}=={version}")
print("openpyxl==3.1.5")
PY
printf '%s\n' 'torch==2.11.0+cu130' 'torchvision==0.26.0+cu130' > "$PC_GPU_ROOT/torch-constraints.txt"
python -m pip install -c "$PC_GPU_ROOT/torch-constraints.txt" -r "$PC_GPU_ROOT/c05-requirements.txt"
python -m pip check
python -m pip freeze > "$PC_GPU_ROOT/runtime-installed.txt"
python - <<'PY'
import torch
assert torch.__version__ == "2.11.0+cu130" and torch.version.cuda == "13.0"
assert torch.cuda.is_available() and torch.cuda.device_count() == 1
torch.zeros(1, device="cuda:0").cpu()
PY
python -m verification.r03.linux_smoke preflight --helper-cache "$PC_GPU_ROOT/cache/helpers" \
  | tee "$PC_GPU_ROOT/preflight.log"
```

HF cache dùng revision Qwen/CLIP cố định và revision YuNet hiện hành. Worker và model loader kiểm SHA-256 cho YuNet và ba file RapidOCR so với pin trong repo. Tải RapidOCR mới chỉ vào cache sau khi hash khớp. Cache hỏng làm lượt lỗi. Không dùng file chưa được xác minh. Giữ cùng cache, package, GPU logic và checkout cho hai lượt. Hai lượt vẫn khởi tạo model riêng. Ghi `runtime-installed.txt`, commit và fingerprint artifact để tái lập đúng môi trường đã thử.

## 2. Một job G5-A mới · PARTIAL 2/4 → COMPLETED 4/4

Bộ nguồn có sẵn trên Windows tại `C:/private/r03/g5a/smoke.csv` và `smoke.xlsx`. Chỉ đặt hai tệp vào `$PC_GPU_ROOT/fixtures/` khi PO đã xác nhận quyền sử dụng hai URL HTTPS và chuyển input/kết quả tới **máy Linux cụ thể**. Dùng một tệp admin mới cho máy Linux, không mang job, checkpoint, ID hay phê duyệt riêng cho Kaggle sang. Hàm chuẩn bị dùng lại validator C05 để tạo job ID mới và không gọi provider.

Đặt `$PC_GPU_ROOT/admin-linux.json` với đúng trường `ProductionConfig`. Trường tên cũ `kaggle_owner` trong schema chỉ được dùng làm slug đối chiếu cấu hình cho lần chạy trực tiếp. Nhập slug vận hành hợp lệ, hai tham chiếu phê duyệt thực `written_approval` và `data_approval`, `provider_permitted=true` sau xác nhận, `media_hosts` là allowlist HTTPS thực, `qwen_devices=[0]`, `max_seconds=1800`. Dùng quyền file 600. Launcher không tự resume.

```bash
G5A="$PC_GPU_ROOT/g5a-01"
ADMIN="$PC_GPU_ROOT/admin-linux.json"
CACHE="$PC_GPU_ROOT/cache/helpers"
python -m verification.r03.linux_smoke prepare --root "$G5A" --admin "$ADMIN" \
  --csv "$PC_GPU_ROOT/fixtures/smoke.csv" --xlsx "$PC_GPU_ROOT/fixtures/smoke.xlsx"

python -m product_classifier.linux_worker --admin "$ADMIN" --job "$G5A/attempt-1.json" \
  --input "$G5A/input.json" --work-dir "$G5A/work-a1" --output "$G5A/result-a1.zip" --helper-cache "$CACHE"
python -m verification.r03.linux_smoke resume --root "$G5A" --admin "$ADMIN"

python -m product_classifier.linux_worker --admin "$ADMIN" --job "$G5A/attempt-2.json" \
  --input "$G5A/input.json" --checkpoint "$G5A/resume-a2.sqlite3" \
  --work-dir "$G5A/work-a2" --output "$G5A/result-a2.zip" --helper-cache "$CACHE"
python -m verification.r03.linux_smoke verify --root "$G5A" --admin "$ADMIN" \
  | tee "$G5A/verification.json"
```

`resume` xác minh ZIP và tạo đầu vào lượt 2 sau khi đủ đúng hai dòng đã commit. `verify` kiểm SHA-256 đầu vào, mã worker, SQLite, liên kết checkpoint cha, runtime, hai bản ghi cũ, đủ index 0–3, tuyến design/thumbnail và cả năm export. Ghi nhận PER/FIX thực tế; nếu một nhãn không xuất hiện, ghi phạm vi bằng chứng. Chỉ đóng kiểm tra mở tệp sau khi đã mở bản export trên Excel Windows. Lượt đã chạy không được ghi đè. Khi fail, lưu ZIP lỗi và workspace để chẩn đoán. Chỉ dùng artifact đã xác minh làm nguồn resume.

## 3. Vận hành và phần việc kế tiếp

- Giữ allowlist host HTTPS cổng 443, kiểm redirect, TLS, DNS công khai và giới hạn media C05. Log chỉ giữ tình trạng, thời điểm, mã lỗi và fingerprint. Không đưa URL ký, ảnh, tên sản phẩm hoặc credential vào báo cáo công khai.
- Ngừng nhận việc mới trước khi tắt máy. Đợi lượt hiện tại công bố ZIP, xác minh cả ZIP và checkpoint, rồi lưu artifact trên ổ bền vững. Theo dõi giờ GPU cấp phát, dung lượng ổ/snapshot và chi phí tiếp tục sau khi dừng compute. Nếu hard kill trước khi có ZIP, dùng lại checkpoint đã xác minh gần nhất.
- Adapter SSH/SFTP còn phải đóng gói và gửi attempt, cố định machine identity, giữ khóa gửi lặp theo job/attempt, theo dõi trạng thái, tải ZIP có thể thử lại và nối vào C05/UI. Launcher chạy tay ở đây chưa xác minh UI-to-remote trên Linux. G5-B và G6 vẫn mở.

## 4. Kết quả bàn giao

| Kiểm tra | Kết quả |
|---|---|
| `python -X utf8 -m pytest -q tests/parity/test_linux_worker.py tests/parity/test_production_backend.py tests/parity/test_final_verification.py tests/io -ra --tb=short` | **33 đạt, 0 lỗi, 0 bỏ qua** trong 15,70 s. |
| `python -X utf8 -m pytest -q tests -ra --tb=short`, Windows với quyền loopback cho test UI | **251 đạt, 0 lỗi, 0 bỏ qua** trong 86,75 s. |
| Hai đoạn lệnh Bash và bộ dữ liệu private G5-A | `bash -n` đạt. CSV và XLSX khớp đủ bốn dòng, gồm nhiều artwork và thumbnail. |
| Cài đặt và suy luận GPU trên máy Linux đích | **NOT TESTED**. Chờ máy và quyền dữ liệu do PO xác nhận. |

Kiểm thử worker dùng fixture offline để xác minh đường dẫn, partial/resume, seed và ZIP hỏng, SHA-256 cache, năm export và entry point Kaggle. Không tạo lượt Kaggle, không di chuyển checkpoint cũ và không chuyển dữ liệu private.
