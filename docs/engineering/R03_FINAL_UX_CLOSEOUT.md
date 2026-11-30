# R03-FINAL-UX-FIX — Đóng nghiệm thu Modal

## Nghiệm thu thực tế đã xác minh

Trên nhánh `qa/r03-integration`, baseline `76bfa5dbb1a7a8eeb296450310fda655399059dd`, PO dùng giao diện tích hợp cho job Modal `bdb23ab6521a41f4`. Input `smoke.xlsx`, sheet `Sheet`, dòng dữ liệu **2–4**. Lượt đầu PARTIAL **2/3**, gồm 1 PER, 1 FIX, 0 FAILED. Sau khi lưu receipt và khởi động lại giao diện, cùng job Resume tới COMPLETED **3/3**, gồm 1 PER, 2 FIX, 0 FAILED. Verifier chạy lại chỉ đọc và cho báo cáo giống `verification.json`. Hai hash checkpoint, hai hash archive và năm hash export đều khớp. G5-A trước đó được giữ riêng.

Deployment `pc-c05-r03-v1` v3, workspace `van21727`, môi trường `main`, được dùng lại. PO báo đã cập nhật Secret hiện có bằng `Secret.update()` trên SDK 1.6.4. Hai biên nhận hoàn tất xác nhận worker đã chấp nhận phạm vi server/client. Secret dùng khóa `C05_MODAL_ADMIN_JSON` với giá trị chuỗi JSON của `ProductionConfig`. Các trường riêng của UI như `auto_resume` và `poll_interval_seconds` ở tệp cục bộ. Không cần tạo lại Secret hoặc deploy để thay giá trị của khóa này.

## Lỗi và bản sửa

- API Resume trước đây khởi động luồng theo dõi rồi trả đối tượng job vẫn giữ snapshot PARTIAL. Nếu GET trạng thái đầu tiên tới trước khi luồng nền cập nhật, UI nhận PARTIAL cũ, coi đó là trạng thái dừng và ngừng poll. Nay backend công bố STARTING khi bắt đầu gửi yêu cầu, giữ tiến độ checkpoint và dùng UNKNOWN nếu chưa xác nhận được kết quả gửi. UI khóa Resume, theo dõi lượt mới, bỏ qua PARTIAL cũ và tự tải kết quả đã xác minh. Kết quả, lịch sử, Dashboard và xuất tệp cập nhật không cần tải lại trang.
- Dashboard trước đây dùng bộ đếm cục bộ, không có giá trị lịch sử sau restart nên hiện `0.0s`. Màn hình xử lý đọc thời gian từ artifact, vốn là thời gian worker **tích lũy** sau Resume. Cả hai màn hình nay hiển thị thời lượng của lượt đã xác minh. Lượt Resume được tính bằng chênh lệch với archive cha đã kiểm hash. Màn hình xử lý ghi riêng thời gian worker tích lũy và ghi rõ tổng thời gian thực từ đầu đến cuối không được đo. Với job nghiệm thu, các giá trị lần lượt xấp xỉ **35,5 s** cho lượt một, **23,8 s** cho lượt hai và **59,3 s** worker tích lũy. Các số này không bao gồm thời gian giữa hai lượt.

## Quy trình operator đóng quyền của lượt nghiệm thu

Codex chỉ kiểm trạng thái Modal ở chế độ đọc. Lần kiểm tra thấy app `deployed`, **0 task và 0 container đang chạy**. Cả bảy lượt gần nhất của `run_gpu` đều ở trạng thái `success` của Modal. Artifact đã xác minh là bằng chứng ứng dụng cho job nghiệm thu.

1. Dừng UI nghiệm thu trên cổng 8595 bằng Ctrl+C. Đánh dấu approval đã dùng hết một job và hai lượt. Giữ `integration-qa/admin.json` cùng bằng chứng. Không dùng lại tệp này để khởi động UI hoặc cấp quyền cho job khác.
2. Kiểm tra lại trạng thái chỉ đọc trước khi khóa Secret phía server. Nếu có lượt đang chạy hoặc chưa rõ, theo dõi đúng lượt đó. Nếu scope secret hiện còn dùng cho một tác vụ khác có phê duyệt riêng, quản trị viên xác minh quyền của tác vụ đó trước khi sửa cấu hình dùng chung.

```powershell
$profile = 'van21727'
$envName = 'main'
$appName = 'pc-c05-r03-v1'
$current = python -m modal profile current
if ($LASTEXITCODE -or $current -ne $profile) { throw 'Chon dung Modal profile truoc khi tiep tuc' }
$rawCalls = python -m modal function calls "$appName/run_gpu" --tail 30 --env $envName --profile $profile --json
if ($LASTEXITCODE) { throw 'Khong doc duoc trang thai luot Modal' }
$calls = $rawCalls | ConvertFrom-Json
$calls | Group-Object status | Select-Object Name, Count
if ($calls | Where-Object status -notin @('success','failure','timeout','cancelled','terminated')) {
    throw 'Con luot dang chay hoac chua xac dinh'
}
$rawApps = python -m modal app list --env $envName --profile $profile --json
if ($LASTEXITCODE) { throw 'Khong doc duoc danh sach app' }
$apps = $rawApps | ConvertFrom-Json
$app = @($apps | Where-Object description -eq $appName)
if ($app.Count -ne 1 -or $app[0].tasks -ne '0') { throw 'Kiem tra lai app va task truoc khi dong scope' }
$rawContainers = python -m modal container list --app-id $app[0].app_id --env $envName --profile $profile --json
if ($LASTEXITCODE -or @($rawContainers | ConvertFrom-Json | ForEach-Object { $_ }).Count -ne 0) {
    throw 'Chua xac nhan duoc 0 container dang chay'
}
```

3. Khi profile đúng và app hết lượt hoạt động, operator dùng SDK để sao cấu hình khóa cục bộ và cập nhật **đúng khóa scope hiện có** với `provider_permitted=false`. Quy trình giống lần cập nhật scope thành công của PO. Lệnh dưới đây giữ tệp nghiệm thu và các khóa khác của Secret. Chạy từ repo root với profile `van21727` đang hoạt động.

```powershell
$env:PYTHONPATH = "$PWD/src"
@'
import json
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
import modal
from product_classifier.ui_backend import AdminRemoteConfig

root = Path("C:/private/r03/modal")
source = root / "integration-qa/admin.json"
config = AdminRemoteConfig.load(source).to_production_config()
assert version("modal") == "1.6.4"
assert config and (config.provider, config.modal_app, config.modal_environment) == (
    "modal", "pc-c05-r03-v1", "main"
)
locked = dict(json.loads(source.read_bytes()), provider_permitted=False, auto_resume=False)
path = root / "integration-qa-closed-admin.json"
if not path.exists():
    with path.open("x", encoding="utf-8") as stream:
        json.dump(locked, stream, ensure_ascii=False, indent=2)
assert json.loads(path.read_bytes()) == locked
assert AdminRemoteConfig.load(path).to_production_config() is None
worker = dict(asdict(config), provider_permitted=False)
modal.Secret.from_name("pc-c05-r03-v1-scope", environment_name="main").update({
    "C05_MODAL_ADMIN_JSON": json.dumps(worker)
})
print("Acceptance scope closed locally and on Modal. No FunctionCall submitted.")
'@ | python -X utf8 -
if ($LASTEXITCODE) { throw 'Chua dong duoc scope Modal' }
```

4. Hạn lưu dữ liệu thử nghiệm mới là **23:59:59 ngày 07/12/2026, Asia/Ho_Chi_Minh (UTC+7)**. Trước hạn, người quản trị đối chiếu job ID và hai prefix `<job-id>/a1`, `<job-id>/a2` trong Volume, cùng snapshot, checkpoint, bản tải, receipt và log kỹ thuật liên quan. Chỉ xử lý dữ liệu tạm của job này theo quyền đã ghi nhận. Đối chiếu riêng thời hạn lưu log và metadata do Modal quản lý. Không áp dụng dọn dẹp cho job G5-A cũ hoặc model cache. Phiên sửa lỗi này không xóa dữ liệu.

## Trạng thái cổng

`python -X utf8 -m pytest -q tests -ra --tb=short` đạt **296 passed, 0 failed, 0 skipped** trong 57,49 giây. `node --test tests/ui/r03_browser_races.cjs` đạt **6 passed, 0 failed, 0 skipped**. Bài test JavaScript chạy mã UI thực với DOM và HTTP mô phỏng, gồm trường hợp PARTIAL cũ và mất phản hồi Resume. Kiểm tra cú pháp JavaScript và các khối PowerShell của runbook đều đạt.

Nghiệm thu Modal tích hợp đã đạt và được đối soát chỉ đọc. Bản sửa Resume được xác minh offline. PO xác nhận Microsoft Excel native mở `Combined.xlsx` đúng **3 dòng dữ liệu, 16 cột**, hiển thị tiếng Việt và thông tin truy vết dòng nguồn. PO cũng xác nhận đã khóa scope bằng `Secret.update()` khi Modal có bảy lượt transport thành công gần nhất, 0 task và 0 container. Cấu hình khóa cục bộ `C:/private/r03/modal/integration-qa-closed-admin.json` đã được kiểm ở chế độ chỉ đọc, với `provider_permitted=false`. Bằng chứng và cấu hình nghiệm thu gốc được giữ nguyên. Không gửi thêm job. G5-B và G6 vẫn mở. [Kế hoạch kiểm HTTPS và dự thảo pilot](R03_G5B_SECURITY_ACCEPTANCE.md)
