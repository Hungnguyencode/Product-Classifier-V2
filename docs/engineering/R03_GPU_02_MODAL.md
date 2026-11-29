# R03-GPU-02 · Nghiệm thu C05 trên Modal T4

**Offline PASS. Modal GPU, build image trên cloud và G5-A thật đều NOT TESTED.** G5-B vẫn cần host thử redirect và 403/404. G6 vẫn chờ quyết định pilot của PO. Kaggle giữ nguyên vai trò tùy chọn và job cũ mặc định thuộc Kaggle.

## Chuẩn bị sau khi được duyệt

Tại mục **Usage & Billing**, xác minh đúng workspace, credit còn lại, workspace usage limit và spend limit. Theo cấu hình PO báo, Starter có credit $30 và usage limit $28. Usage limit áp dụng cho tổng sử dụng trước credit. Spend limit giới hạn tiền túi sau credit. Kiểm tra cả hai giá trị thực tế và phần còn lại trước khi deploy. Runbook này dùng mục tiêu ngân sách compute **tối đa $1** cho đúng một preflight và hai lượt đánh giá vận hành. [Modal Pricing](https://modal.com/pricing) · [Modal Budgets](https://modal.com/docs/guide/budgets)

| Resource | Cấu hình pilot |
|---|---|
| GPU | 1 T4, `cuda:0`, một GPU container tối đa cho deployment này, zero min/buffer, scaledown 10 giây. Một deployment pilot duy nhất chạy tại một thời điểm. |
| Deadline | Startup 120 giây, mỗi lần thực thi 720 giây, budget xử lý không quá 300 giây. Dùng 120 giây cho G5-A. Timeout thực thi không giới hạn thời gian chờ GPU. |
| Runtime | Python 3.13.16, CUDA wheel PyTorch 2.11.0+cu130, torchvision 0.26.0+cu130 và `PACKAGES` C05. Preflight thử phép toán CUDA và khởi tạo cả bốn model. |
| Ước tính compute | Với T4 $0,000164/s, 2 lõi $0,0000131/lõi/s và 8 GiB $0,00000222/GiB/s, ba lượt chạy sát deadline gồm startup và scaledown khoảng **$0,53**. Đây là dự toán, chưa gồm build image, storage, egress, mức sử dụng CPU/RAM vượt request hoặc hạ tầng chạy lại sau lỗi container. Kiểm lại sau build và sau mỗi lượt. Dừng trước lượt kế nếu vượt phần ngân sách được duyệt. |

Trên Windows, cài SDK chính thức đã pin vào môi trường local dùng để chạy UI. Dùng profile Modal của đúng workspace, kiểm chỉ đọc trước. Các lệnh deploy, secret và preflight dưới đây chỉ dành cho operator đã được duyệt.

```powershell
Set-Location 'C:/Users/Admin/Product-Classifier-V2-Codex'
$env:PYTHONPATH = "$PWD/src"
python -m pip install "modal==1.6.4" "openpyxl==3.1.5"
python -m modal --version
python -m modal profile current
$env:MODAL_ENVIRONMENT = 'main'
python -m modal app list --env $env:MODAL_ENVIRONMENT
if ($LASTEXITCODE) { throw 'Modal authentication or environment check failed' }
```

Nếu chưa có profile hợp lệ, operator thực hiện `python -m modal setup` và chạy lại kiểm tra chỉ đọc. SDK dùng thông tin đăng nhập bên ngoài Git. Không đưa token vào JSON hoặc console app. [Gọi Function đã deploy](https://modal.com/docs/guide/trigger-deployed-functions) · [SDK 1.6.4](https://pypi.org/project/modal/1.6.4/)

Tạo `C:/private/r03/modal/admin.json` theo cấu hình dưới đây. Trước khi chạy dữ liệu, điền hai tham chiếu thật, đúng allowlist và chỉ đặt `provider_permitted=true` sau xác nhận cho Modal. `kaggle_owner` là field slug cũ trong schema C05; giá trị dưới đây làm định danh local của pilot Modal. Quyền Kaggle cũ không cấp quyền cho Modal. Khi chọn Modal, các biến môi trường phê duyệt riêng của Kaggle không được đọc.

```json
{
  "provider": "modal",
  "modal_app": "pc-c05-r03-v1",
  "modal_environment": "main",
  "kaggle_owner": "modal-pilot",
  "written_approval": "",
  "data_approval": "",
  "provider_permitted": false,
  "media_hosts": [],
  "qwen_devices": [0],
  "max_seconds": 120
}
```

Thư mục và các tệp dưới đây lưu riêng bên ngoài Git. Tên app là định danh một phiên bản triển khai. Không cập nhật đè app trong khi còn attempt đang chờ hoặc còn cần resume. Trước khi đổi version, kết thúc và đối chiếu các job cũ. Để quay lại Kaggle, khởi động với admin và work-dir Kaggle cũ. Job đang có được giữ nguyên provider.

```powershell
$p = 'C:/private/r03/modal'
$env:PC_MODAL_APP = 'pc-c05-r03-v1'
$admin = "$p/admin.json"
```

Chỉ khi tạo môi trường mới chưa có scope secret, tạo bằng SDK. `json.dumps(config)` truyền giá trị chuỗi cho `C05_MODAL_ADMIN_JSON`. SDK từ chối nếu tên secret đã tồn tại. Với lượt retry HF01, bỏ qua khối này và dùng secret đã tạo thành công.

```powershell
@'
import json, os, sys
from pathlib import Path
import modal

config = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
if not isinstance(config, dict):
    raise SystemExit("Expected an admin configuration object")
modal.Secret.objects.create(
    f"{os.environ['PC_MODAL_APP']}-scope",
    {"C05_MODAL_ADMIN_JSON": json.dumps(config)},
    allow_existing=False,
    environment_name=os.environ["MODAL_ENVIRONMENT"],
)
'@ | python -X utf8 - $admin
if ($LASTEXITCODE) { throw 'Modal scope secret creation failed' }
```

Để thử lại build HF02 từ PowerShell tại repo root, dùng Modal SDK 1.6.4, cùng app, environment, profile và scope secret đã tạo. Bỏ qua bước tạo secret ở trên. Lệnh dùng cache build mặc định. Không bật tùy chọn ép rebuild hoặc thay builder version trong lần retry.

```powershell
Set-Location 'C:/Users/Admin/Product-Classifier-V2-Codex'
$env:PYTHONPATH = "$PWD/src"
$env:PC_MODAL_APP = 'pc-c05-r03-v1'
$env:MODAL_ENVIRONMENT = 'main'
python -m modal deploy --env $env:MODAL_ENVIRONMENT verification/r03/modal_app.py
if ($LASTEXITCODE) { throw 'Modal deploy failed' }
```

**HF02 trên Windows.** Log đọc từ image `im-uQ82DbVVZzFQksZ5tW3Vq1` xác nhận lớp ngay sau `im-WwA7VKfygHs71osGuKnn4Z` (`pip check` đã đạt) bị lỗi giải mã escape. SDK 1.6.4 trên Windows sinh `ENV HF_HOME='\c05-models\hf'` cho đúng lớp kế tiếp. Chuỗi có escape `\c` không hợp lệ. Log dịch vụ chỉ ghi lỗi chung, còn lệnh cụ thể được tái tạo bằng SDK cục bộ. HF02 xuất `HF_HOME=/c05-models/hf` và chuẩn hóa hai mount Volume sang POSIX. Tám định nghĩa lớp đã được kiểm cục bộ. Các lớp từ Debian/Python đến `pip check` giữ nguyên; SDK sinh `COPY . /` với file nguồn dưới `/root/product_classifier/`. Dấu xuống dòng trong constraints vẫn do `printf` ghi khi chạy shell. Build cloud sau HF02 vẫn **NOT TESTED**. Sau khi deploy, kiểm log xác nhận cả lớp ENV và lớp COPY hoàn tất trước khi tiếp tục preflight. [Modal Image SDK](https://modal.com/docs/sdk/py/latest/Image)

## HF03 · Lỗi cache và lượt chẩn đoán đã hoàn tất

Lượt gốc ngày 29/11/2026 trả `{"status":"FAILED","error_type":"ValueError"}` dù Modal ghi FunctionCall `Succeeded`. Đọc lại kết quả khớp với bản local. Cả log FunctionCall và log Function trong khoảng chạy có 13 mục, hai nhóm tải đạt 100%, không có traceback hay nội dung ngoại lệ. Thứ tự trong mã và snapshot đúng revision trên Volume đối chiếu **11 tệp cho Qwen/Qwen3.5-4B** và **8 tệp cho openai/clip-vit-base-patch32**. Không có cache YuNet hoặc thư mục helper khi kiểm. Cảnh báo truy cập Hugging Face không xác thực không giải thích lỗi sau khi hai lượt tải đã xong.

Volume liệt kê shared blobs và manifest tham chiếu Xet cho cả hai repo, gồm ba blob Qwen và một blob CLIP. Verifier cũ dùng `resolve()` rồi yêu cầu tệp đích nằm trong `models--…/blobs/`. Layout này đưa tệp đích sang `hub/blobs/<prefix>/<xet_hash>`, làm guard cũ ném `ValueError("Unexpected model cache object")` tại bước verify Qwen, bước verify đầu tiên sau hai download. Đây là lỗi logic tái hiện được với cấu trúc cache đã ghi nhận. Log cũ chỉ có loại ngoại lệ nên không xác nhận trực tiếp exception frame hay tên tệp đầu tiên bị từ chối. Bản sửa kiểm đúng hai layout, giới hạn đích link dùng chung vào thư mục Xet có marker, và băm byte theo SHA-256 ETag gốc của repo. Không dùng hash Xet thay ETag, không xóa cache hay nới điều kiện hash. [Layout cache của Hugging Face Hub 1.33.0](https://huggingface.co/docs/huggingface_hub/v1.33.0/guides/manage-cache)

| Thứ tự | Nguồn lỗi đã rà soát |
|---|---|
| Reload Volume, claim | SDK có thể ném lỗi. Trong bản cũ reload nằm ngoài khối bắt lỗi nên reload lỗi sẽ không tạo kết quả ứng dụng đã quan sát. Claim phải hoàn tất để có log tải model. |
| Runtime, CUDA, chuẩn bị dependency | Kiểm Python/PyTorch/CUDA/T4, CUDA matmul và ràng buộc runtime đã qua đủ để bắt đầu download. Nhánh mismatch chủ động dùng `RuntimeError`; parse version, config và lời gọi thư viện vẫn có thể ném lỗi. |
| Hai download Hub | SDK có thể ném lỗi revision, transport hoặc cache. Cả hai thanh tiến độ đã đến 100% và hai snapshot đúng pin có trên Volume. |
| Verify Qwen, rồi CLIP | `ValueError` có thể do đường dẫn revision, thiếu weights, layout blob, thiếu ETag SHA-256 cho weights hoặc digest khác. Layout Xet đã quan sát khớp lỗi verifier cũ. |
| YuNet, RapidOCR | Download, đọc file, staging và checksum. Hai guard checksum chủ động dùng `ValueError`. Không có dấu vết cache của các bước này trong lượt gốc. |
| Khởi tạo Qwen NF4, RapidOCR, YuNet và CLIP | Thư viện có thể từ chối cấu hình, dữ liệu model hoặc thiết bị. Kiểm số helper, fallback và 4-bit có các guard `RuntimeError`. Chưa có bằng chứng các model đã khởi tạo. |
| Tạo kết quả, commit Volume | Kết quả cũ chỉ tạo dict từ runtime, tên GPU và pins; không có guard `ValueError` riêng. Commit chạy trong `finally` ngoài bộ lọc lỗi cũ nên nếu nó ném lỗi thì transport không thể trả đúng dict đã thấy. Dữ liệu snapshot đọc được từ Volume sau lượt gốc. |

Lượt HF03 dùng key riêng `preflight-hf03`. Kết quả đã được khôi phục ở HF04. Giữ hai ticket cũ và cả hai bản quan sát; không dùng lại `start-once` để kiểm kết quả HF03.

## HF04 · Kết quả GPU đã khôi phục

FunctionCall HF03 đã có trạng thái transport `Succeeded`. Đọc lại bằng SDK thường cho chuỗi đã lọc `DeserializationError → ModuleNotFoundError [missing module: torch]`. Log của đúng call có 64 mục, gồm tải weights và khởi tạo RapidOCR, không có traceback. Payload được khôi phục chứa đúng tham chiếu pickle `torch.torch_version.TorchVersion` ở `runtime.torch`. Trường này trước đây nhận trực tiếp `torch.__version__`, vốn có thể là lớp con của `str`. Các giá trị nested khác đã qua kiểm kiểu nguyên thủy sau khi khôi phục. [Modal FunctionCall](https://modal.com/docs/sdk/py/latest/FunctionCall)

Ứng dụng HF03 đã **PASS** sau khi đối chiếu Tesla T4, Python 3.13.16, PyTorch 2.11.0+cu130, CUDA 13.0, gói, revision/hash và 14 bước OK, gồm `model_initialize` và `cache_commit`. Lưu riêng `C:/private/r03/modal/preflight-hf03-observed.json`, SHA-256 `2cf4b288dd1d0d93e03c3b79fdca3f22260eae2effcddf20f0931907635ec050`. Khôi phục chỉ đọc ticket cũ qua SDK 1.6.4 bằng bộ giải mã giới hạn, từ chối mọi global ngoài alias trên và không giải mã ngoại lệ remote. Không cài PyTorch ở máy nhân viên và không gọi lại GPU để có bằng chứng này.

```powershell
Set-Location 'C:/Users/Admin/Product-Classifier-V2-Codex'
$env:PYTHONPATH = "$PWD/src"
$p = 'C:/private/r03/modal'
python -X utf8 -m verification.r03.modal_preflight verify-hf03 --root $p
if ($LASTEXITCODE) { throw 'Saved HF03 evidence did not verify' }
```

Trên máy chưa có observation, dùng `recover-hf03` thay cho `verify-hf03` để lấy đúng call đã tồn tại. Lệnh từ chối ghi đè observation. Nếu chưa tìm thấy kết quả từ call cũ, đối chiếu Dashboard và ticket trước khi quyết định tiếp.

HF04 trả chuỗi pin PyTorch sau khi đã đối chiếu chính xác với phiên bản ghi từ runtime. Validator kiểm đệ quy giá trị trả về, bước chẩn đoán và receipt của Modal; kiểu lạ bị từ chối. Production FunctionCall trả trạng thái bằng chuỗi. Receipt lưu ID, trạng thái và hash. ZIP dùng `summary.json`, `rows.json` và SQLite. Worker/client vẫn đối chiếu SHA-256, checkpoint cha, runtime và kết quả C05; không cần torch để đọc các artifact này. HF04 không thay đổi metadata trong ZIP hoặc đường Kaggle.

**Bước kế tiếp** là operator deploy HF04 bằng khối lệnh deploy phía trên với cùng app, environment, cache và secret. Bản HF04 chưa được nghiệm thu trên cloud. Không cần một preflight trả phí mới để xác nhận kết quả HF03 đã lưu. Nếu PO cần xác minh chính bản HF04 trên cloud trước G5-A, chỉ sau khi deploy và duyệt thêm một lần mới dùng lệnh sau. Key và tệp riêng mang tên `preflight-hf04`. Trước khi chạy, kiểm tra Usage & Billing và không có call đang chạy hoặc container bận.

```powershell
$p = 'C:/private/r03/modal'
python -X utf8 -m verification.r03.modal_preflight start-once --root $p
if ($LASTEXITCODE) { throw 'Inspect the HF03 ticket and observation before any further action' }
```

Nếu đã lưu ID nhưng chưa có quan sát, chỉ lấy lại kết quả với `python -X utf8 -m verification.r03.modal_preflight retrieve --root $p`. Nếu ticket rỗng, đối chiếu Calls trong Dashboard và phục hồi đúng ID theo bằng chứng trước khi dùng `retrieve`. Không xóa ticket để gọi lại. Script lưu `preflight-hf04-observed.json` trước kiểm tra, kể cả khi ứng dụng trả FAILED. Không tiếp tục G5-A sau lỗi runtime hoặc kiểm chứng artifact. Nội dung lỗi thô không được trả về.

Khôi phục hiện tại không gọi GPU. Nếu có lượt thêm, chi phí compute tham chiếu khoảng **$0,02** theo lượt trước hoặc khoảng **$0,18** nếu chạy đủ deadline, chưa tính build, storage, egress hoặc việc Modal cấp lại container. PO báo hai call, usage **$0,04**, credit còn **$29,95**, không có container còn chạy và không có call đang xử lý. Kiểm lại Usage & Billing trước và sau thao tác trả phí. [Modal Pricing](https://modal.com/pricing)

HF03 offline đạt **32 ca tập trung** trong 11,50 s và **265 ca toàn bộ** trong 70,42 s, không lỗi hay bỏ qua. Đã kiểm cú pháp runbook và import định nghĩa app với SDK 1.6.4. Lượt cloud do PO thực hiện sau bàn giao đã được xác minh ở trên.

HF04 offline đạt **42 ca tập trung** trong 10,32 s và **275 ca toàn bộ** trong 55,30 s, không lỗi hay bỏ qua. Bộ giải mã cuối đã đọc lại FunctionCall HF03 và cho kết quả khớp bản đã lưu. HF04 chưa deploy hoặc chạy GPU.

## G5-A · đúng một job mới, hai lượt

Chỉ dùng bộ bốn dòng G5-A sau khi phạm vi Modal cho phép truyền hai URL HTTPS, input, checkpoint và output. Bật cấu hình Modal trước khi deploy scope secret cho dữ liệu thật. Nếu secret dùng lúc preflight là cấu hình chưa cấp quyền, operator phải cập nhật secret theo quy trình workspace và triển khai lại app **trước khi có job dữ liệu đầu tiên**. Không tái sử dụng job ID hoặc checkpoint Kaggle.

```powershell
$fixtures = 'C:/private/r03/g5a'
$work = "$p/ui"
python -X utf8 -m product_classifier.local_ui --host 127.0.0.1 --port 8501 --work-dir $work --admin-config $admin
```

1. Mở `http://127.0.0.1:8501`. Nhập `$fixtures/smoke.xlsx`, xác nhận đủ 4 dòng, rồi nhập `smoke.csv`. Dùng đoạn one-shot Start trong [runbook R03](R03_OPERATIONAL_ACCEPTANCE.md) hoặc script private `$fixtures/start-budget.js` để gửi `max_rows: 2`. Bấm **Phân loại bằng AI thật** một lần.
2. Đợi **Tạm dừng 2/4** đã xác minh. Từ cửa sổ PowerShell khác, dùng các biến dưới đây để lưu receipt. Nếu mất kết nối hoặc nhận UNKNOWN, dùng **Theo dõi** đúng job đã lưu. Không bấm Start lại.

```powershell
Set-Location 'C:/Users/Admin/Product-Classifier-V2-Codex'
$env:PYTHONPATH = "$PWD/src"
$p = 'C:/private/r03/modal'
$fixtures = 'C:/private/r03/g5a'
$id = Read-Host 'Ma job C05 Modal'
$run = @('--root', "$p/ui", '--admin', "$p/admin.json", '--evidence', "$p/attempt-1.json",
         '--csv', "$fixtures/smoke.csv", '--xlsx', "$fixtures/smoke.xlsx", '--job-id', $id)
python -X utf8 -m verification.r03.modal_acceptance @run
```

3. Đóng UI bằng Ctrl+C. Khởi động lại với cùng work-dir, profile SDK và admin. Chọn đúng job đã lưu, bấm **Tiếp tục** đúng một lần. Đợi **Hoàn tất 4/4** và đối chiếu hai FunctionCall ID khác nhau. Đảm bảo lịch sử không có lượt Start/Resume thêm.
4. Tải cả năm file vào thư mục trống `C:/private/r03/modal/downloads`. Chạy verifier dưới đây trong cửa sổ đã đặt `$run`. Mở các file bằng Excel Windows sau khi kiểm hash. Nếu chỉ quan sát được một nhãn kinh doanh, ghi đúng phạm vi của lần nghiệm thu.

```powershell
python -X utf8 -m verification.r03.modal_acceptance @run --downloads "$p/downloads" |
    Tee-Object -FilePath "$p/verification.json"
if ($LASTEXITCODE) { throw 'Artifact or export reconciliation failed' }
```

## Bảo toàn trạng thái, chi phí và dọn dữ liệu

- App chỉ gọi SDK có xác thực. Worker không khai báo endpoint web. Approval, allowlist và GPU pin phải khớp ở cả client và server. HTTPS, DNS/IP công khai, TLS, redirect và các giới hạn media tiếp tục qua C05.
- Job lưu provider, app/environment, Function ID và FunctionCall ID khi nhận được. Lượt bắt đầu bằng claim atomic trên Dict, upload Volume không ghi đè rồi mới spawn. Worker có claim riêng và marker đã commit trước inference. Modal có thể phát lại input khi hạ tầng preempt dù `retries=0`. Marker chặn chạy lại inference cho cùng attempt. Nếu mất dấu giữa claim và chạy, trạng thái có thể cần operator đối chiếu ở Dashboard. Không giải phóng claim hoặc spawn lại dựa vào UNKNOWN. [Modal preemption](https://modal.com/docs/guide/preemption)
- Volume jobs chứa file đầu vào và ZIP theo thư mục job/attempt. Worker reload trước đọc, dùng SQLite local trong một workspace riêng, commit ZIP trước receipt. Client kiểm SHA-256 và validator C05 kiểm checkpoint/record trước công bố kết quả. Tải lại artifact sau lỗi bằng cách monitor cùng job. Cache riêng chứa blob Hugging Face theo revision, SHA-256 cho model weights và Git blob hash cho metadata. SHA-256 của YuNet và RapidOCR đối chiếu trực tiếp với pin trong repo. [Modal Volumes](https://modal.com/docs/guide/volumes)
- Ghi Usage & Billing sau build, preflight và hai lượt. Lưu GPU-seconds, CPU/RAM, storage, egress và chi phí thực nếu có. Khi dừng, ngừng nhận job, xác minh đủ ZIP/exports, chờ không còn call chạy, rồi dừng đúng App ID.
- Giữ job Volume theo thời hạn đã duyệt cho pilot. Sau khi dừng app và PO duyệt xóa, dọn đúng prefix job đã lưu xong. Giữ model cache nếu còn pilot được duyệt. Dict tự hết hạn từng mục sau 7 ngày không hoạt động. Giữ marker Volume trong thời gian app còn có thể nhận input cũ. [Modal Dict](https://modal.com/docs/sdk/py/latest/Dict)

```powershell
python -m modal app list --env $env:MODAL_ENVIRONMENT
$appId = Read-Host 'App ID cua deployment pilot da doi chieu'
if ($appId -notmatch '^ap-[A-Za-z0-9]+$') { throw 'Check the App ID' }
python -m modal app stop $appId --env $env:MODAL_ENVIRONMENT
if ($LASTEXITCODE) { throw 'Check App status before cleaning the Volume' }
# After app stop, local evidence backup and PO approval to delete this job only.
if ($id -notmatch '^[0-9a-f]{16}$') { throw 'Check the C05 job ID' }
python -m modal volume rm "$env:PC_MODAL_APP-jobs" "/$id" --recursive --env $env:MODAL_ENVIRONMENT
```

## Bàn giao

Base `5d0767a`, nhánh `feature/r03-operational-acceptance`. Lệnh `python -X utf8 -m pytest -q tests -ra --tb=short` trên Windows có quyền loopback đạt **256 passed, 0 failed, 0 errors, 0 skipped** trong 55,87 giây. Đã import module deploy với SDK 1.6.4 thật tại máy local, kiểm cú pháp PowerShell và chạy vòng job với SDK/Volume/GPU giả lập. Chưa xác thực workspace, deploy, dùng GPU, chuyển private media hay thay đổi job Kaggle. Trước khi có bằng chứng thật, không dùng kết quả offline để chốt G5-A.
