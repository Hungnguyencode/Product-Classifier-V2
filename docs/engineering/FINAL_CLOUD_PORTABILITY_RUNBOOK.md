# Onboarding Modal do công ty quản lý

## Chuẩn bị của IT

Tạo workspace thuộc công ty, environment pilot riêng, app name riêng và billing do công ty kiểm soát. Tách quyền triển khai khỏi quyền chạy. Khi gói Modal hỗ trợ service user, cấp quyền nhỏ nhất đủ để lookup Function, gọi hàm đã deploy, ghi/đọc Volume jobs và truy cập Dict của environment pilot. Kiểm quyền thực tế với SDK **1.6.4**. Tránh cấp quyền owner hoặc quyền quản lý billing cho operator. Nếu quyền provider chưa đủ chi tiết theo từng đối tượng, dùng environment riêng và giới hạn thành viên. Đặt cảnh báo/ngân sách workspace và environment trong Dashboard, kiểm cả phần quota, compute, storage, log và egress. `max_seconds` của C05 là giới hạn xử lý lượt. [Service users](https://modal.com/docs/guide/service-users) · [Billing và hạn mức](https://modal.com/docs/guide/billing)

IT cấp approval bằng văn bản cho đúng workspace, bộ dữ liệu, allowlist HTTPS, phạm vi mục đích, hạn hiệu lực, retention và ngân sách. Không tái sử dụng scope G5-A hoặc chuyển credential, dữ liệu, checkpoint, Volume, Dict, Secret hay model cache từ workspace cá nhân. Tạo cache mới và chỉ tải các model theo revision/hash đã ghim. Chọn credential mới **không triển khai app**. Nếu app hoặc hàm kiểm scope chưa có ở workspace đích, kết nối bị từ chối.

## Triển khai sau khi được duyệt riêng

Trong PowerShell quản trị, dùng môi trường Python build với `modal==1.6.4`. Tạo profile CLI riêng bằng quy trình nội bộ, đặt các biến dưới đây theo hồ sơ IT và kiểm workspace thực bằng `lookup_workspace()` từ mã nhánh này trước khi thực hiện lệnh có tác động. Ở phiên deploy dùng một hồ sơ CLI được quản lý. Xóa các biến `MODAL_TOKEN_*`/`MODAL_OAUTH_*`, `MODAL_SERVER_URL` thừa kế trong **phiên deploy mới** để không ghi đè hồ sơ đã chọn. Lệnh `app list` chỉ là đọc.

```powershell
$env:PYTHONPATH = "$PWD/src"
$env:MODAL_PROFILE = '<profile-deploy-IT>'
$env:PC_MODAL_APP = '<app-cong-ty-da-duyet>'
$env:PC_MODAL_ENVIRONMENT = '<environment-pilot>'
$env:MODAL_ENVIRONMENT = $env:PC_MODAL_ENVIRONMENT
$expectedWorkspace = '<workspace-cong-ty>'
python -m modal --version
$actualWorkspace = python -c 'import modal; from product_classifier.modal_connection import lookup_workspace; print(lookup_workspace(modal.Client.from_env()))'
if ($LASTEXITCODE -or $actualWorkspace -cne $expectedWorkspace) { throw 'Sai Modal workspace' }
python -m modal app list --env $env:PC_MODAL_ENVIRONMENT --profile $env:MODAL_PROFILE
```

Qua quy trình quản lý Secret của IT, tạo `<app>-scope` **trong environment công ty** với `C05_MODAL_ADMIN_JSON` là **chuỗi** JSON của đối tượng `scope` bên dưới. Chỉ bật `provider_permitted` và điền hai tham chiếu sau phê duyệt. Dùng đúng cùng nội dung scope cho client và server. `expires_at` nằm ở profile client, không đưa vào `ProductionConfig` phía worker. Không đưa token vào Secret scope này. Deploy sau khi có thẩm quyền và ngân sách:

```powershell
python -m modal deploy --env $env:PC_MODAL_ENVIRONMENT --profile $env:MODAL_PROFILE verification/r03/modal_app.py
```

App tạo Volume `<app>-jobs`, `<app>-models` và Dict `<app>-attempts` trong đúng environment khi deploy. Secret được gắn theo tên `<app>-scope` trong environment đó. `MODAL_PROFILE` và thông tin xác thực CLI vẫn áp dụng cho công cụ kỹ thuật như deploy và preflight. Dùng phiên IT đã xác minh workspace cho các lệnh này. Desktop và API chọn profile dùng đường xác thực riêng.

Chỉ sau phê duyệt compute riêng, operator có thể dùng preflight hiện hành để khởi tạo cache từ upstream theo pins, đối chiếu bốn model và cache commit. Tạo thư mục evidence mới dành riêng cho workspace công ty, giữ ticket độc lập và không retry bằng cách xóa ticket. Sau đó thực hiện đúng một smoke được duyệt với bản cài sau rebuild, gồm Start, PARTIAL, restart/chọn lại profile gốc, Resume và năm exports. Theo dõi usage thực tế ở workspace công ty. [Preflight và kiểm tra phạm vi](R03_GPU_02_MODAL.md)

```powershell
$evidence = 'C:/private/pc-company-modal/preflight'
New-Item -Path $evidence -ItemType Directory -ErrorAction Stop | Out-Null
python -X utf8 -m verification.r03.modal_preflight start-once --root $evidence
```

## Hồ sơ trên máy vận hành

IT đặt `%LOCALAPPDATA%\ProductClassifierV2\config\modal-profiles.json` và `modal-credentials/company-pilot.json` trong thư mục `config`. Chỉ tài khoản Windows chạy app và quản trị IT được đọc credential; đặt ACL phù hợp và phân phối qua kênh bí mật của công ty. Tệp credential là object JSON có đúng hai khóa `token_id` và `token_secret`, mỗi giá trị là chuỗi. Chỉ cặp riêng trong tệp này được dùng để mở client. Token thừa kế, OAuth, `.modal.toml` và profile mặc định của SDK không được dùng làm credential dự phòng. SDK 1.6.4 bị từ chối nếu endpoint RPC kế thừa khác endpoint chính thức.

Mẫu scope an toàn dưới đây cố ý không hợp lệ để bật kết nối. IT thay các giá trị theo approval thật và ghi hạn có offset. `kaggle_owner` là slug kế thừa trong C05, dùng làm ID vận hành thống nhất ở client và server.

```json
{
  "company-pilot": {
    "workspace": "company-workspace",
    "expires_at": "2026-12-31T23:59:59+07:00",
    "scope": {
      "provider": "modal", "modal_app": "pc-company-pilot", "modal_environment": "pilot",
      "kaggle_owner": "company-ops", "provider_permitted": false,
      "written_approval": "", "data_approval": "", "media_hosts": [],
      "qwen_devices": [0], "max_seconds": 120
    }
  }
}
```

Desktop mới mặc định disconnected và bỏ qua `admin.json` legacy cho backend. Danh sách cho phép xem lịch sử cục bộ khi chưa kết nối. Chọn profile qua API UI, không lưu trạng thái đăng nhập qua restart. Kết nối đọc workspace từ RPC `WorkspaceNameLookup`, app/environment từ `AppGetByDeploymentName` và phiên bản từ `AppDeploymentHistory` trên SDK 1.6.4. Hàm `check_connection_scope` dùng CPU cùng Secret, không mount dữ liệu, chỉ trả boolean. Chọn, Check và trước mỗi Start/Resume có thể phát sinh lần gọi CPU trong workspace công ty. Sau deploy hoặc dựng lại storage, binding thay đổi; không tự di chuyển checkpoint/job. [API cho UI](FINAL_CLOUD_PORTABILITY_API.md)

## Ngừng sử dụng

Hoàn tất đối soát job active/UNKNOWN và xuất bằng chứng được phép lưu. Disconnect cục bộ, rồi IT gỡ profile và credential trên máy, thu hồi credential provider theo phê duyệt và đóng scope server theo quy trình công ty. Kiểm usage, tác vụ còn chạy và retention của Volume jobs, Dict, log và backup. Bảo toàn lịch sử hợp lệ cục bộ; chỉ xóa artifact trong phạm vi đã duyệt. Chỉ gỡ app/cache ở workspace công ty sau khi admin duyệt và kiểm kê. Không tác động workspace cá nhân.
