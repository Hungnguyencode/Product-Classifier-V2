# Kiểm toán tích hợp và bàn giao RC.3

**PASS kiểm toán tích hợp và xác minh gói trên máy phát triển.** RC.3 sẵn sàng để PO thực hiện nghiệm thu AI thật theo phạm vi mới được duyệt. Gói chưa qua nghiệm thu độc lập trên máy sạch.

Phạm vi kiểm toán từ rc.2 `f339d887742f1b9a1a13eeb8ba32541ab7c38f61` đến nhánh `qa/final-rc3`, qua backend `209b7fbbfebed80d24a18a327f47140cdc8ced01` và UI `0d122c1de5a65d6f4437ce37f52661d2b01f857a`. Bản đóng gói Windows x64 `0.4.0-rc.3` (`0.4.0.3`) lấy từ commit sạch `e62decc945ea5ea60018c974f2c855e740de7838`. Commit và worktree của Anti, `main`, artifact rc.2 và Handover rev2 được giữ nguyên. Hash Setup và Portable rc.2 đã được đối chiếu lại.

## Kết quả kiểm toán tích hợp

| Nội dung | Kiểm tra và kết luận |
| --- | --- |
| Danh tính và credential | Desktop mới khởi động Disconnected/Demo, bỏ qua `admin.json` legacy và không dùng token/OAuth kế thừa hay profile mặc định. Mỗi kết nối dùng credential rõ ràng của hồ sơ IT cho một client Modal SDK 1.6.4. Function, Volume, Dict và lượt gọi sử dụng client đó. Kiểm tra workspace, app/environment, phiên bản deploy, định danh function và scope server. Đổi kết nối sau khi xác minh xong, khởi động lại yêu cầu chọn lại hồ sơ. Đã kiểm mã, SDK ghim và hồi quy offline. |
| Job và bí mật | Kết nối mới và Resume kiểm binding đầy đủ ở backend, bao gồm scope và storage. Không đổi/ngắt khi còn job active hoặc UNKNOWN. Lịch sử và kết quả cục bộ vẫn xem được. API trả định danh và mã lỗi đã giới hạn. Token không có trong body hoặc phản hồi browser. Bảo toàn kiểm tra scope worker và HTTPS đối với dữ liệu sản xuất. |
| Khôi phục UI | Sửa khóa nhầm bộ chọn hồ sơ khi app vừa restart ở trạng thái Disconnected với job active/UNKNOWN. UI hướng dẫn gắn lại hồ sơ trùng workspace/environment/app gốc. Backend xác minh đầy đủ trước khi theo dõi. Resume yêu cầu trùng cả app ID, deployment version và function ID. |
| Job bị từ chối trước lần gửi đầu | Khi bước kiểm quyền từ chối job vẫn ở `PREPARED` với số lượt bằng 0, UI hiển thị lỗi kỹ thuật và dừng thăm dò, tránh mắc kẹt ở `STARTING`. Bản ghi và bảo vệ gửi trùng được giữ nguyên. |
| Hiển thị và xuất tệp | Dashboard dùng bộ đếm/trạng thái đã ghi nhận, Demo ghi rõ điểm giả lập, điểm mô hình không đo độ chính xác. Pilot yêu cầu người duyệt 100% PER/FIX/FAILED. Excel/CSV có lựa chọn nguồn giữ worksheet và dòng dữ liệu gốc, với 16 cột khi có metadata và 14 cột cho hợp đồng cũ. Năm tệp export được giữ nguyên. FAILED là trạng thái kỹ thuật, ô phân loại trống. |
| Worker | Cả 21 tệp nguồn worker C05 khớp byte với baseline rc.2. Gói Portable chứa bản tương ứng của cả 21 tệp và ba asset giao diện cục bộ. |

## Kiểm thử và artifact

- `python -X utf8 -m pytest -q tests -ra --tb=short` — **316 thu thập, 316 đạt, 0 lỗi, 0 bỏ qua**, 69,30 giây. Đủ chín nguồn riêng và đã chạy toàn bộ các ca phụ thuộc nguồn riêng trong bộ test, gồm 103 ca được ghi nhận ở R02. Dùng checkout mới cho notebook được sinh, với `core.autocrlf=true` và `.gitattributes` quy định LF. Hai notebook so khớp byte với generator, không sửa notebook hoặc assertion. Lượt dưới sandbox bị dừng vì TCP localhost bị chặn (`WinError 10013`). Kết quả trên là lượt chạy trọn vẹn với TCP loopback được phép.
- `node --test tests/ui/*.cjs` — **10 thu thập, 10 đạt, 0 lỗi, 0 bỏ qua**, gồm `final_ui_cloud_connection.cjs`.
- `verify_r04_installed.py` **12/12** và `verify_r05_lifecycle_gaps.py` **6/6** trên máy phát triển, dùng installer thật, đường dẫn và dữ liệu tổng hợp cô lập. Frozen self-check qua binary cài và binary từ Portable. Kiểm install/uninstall, mở lặp, tranh chấp cổng, Demo CSV/XLSX, năm export, format Excel và công thức, restart, giữ lịch sử, cùng vòng cài lại cùng phiên bản. Nhật ký riêng trong `runtime/r07/`.
- Bản đóng gói chạy với token/profile môi trường giả và `admin.json` legacy vẫn Disconnected, chặn Start thật và từ chối hồ sơ thiếu/sai credential với mã lỗi đã lọc. Hai job Demo CSV/XLSX phục hồi sau restart. Cả năm export mỗi job được đọc lại, đúng 14/16 cột và nguồn dòng 2, 4, 5 cho Excel. Chrome kiểm 1.280 và 390 px, menu thu gọn, Dark/Light, giữ theme khi reload, nhập XLSX qua UI, đổi sheet/ánh xạ/chọn khoảng có dòng trống, khởi chạy Demo và hiển thị năm link tải. Mọi request của trang đều cùng localhost.
- Đối chiếu độc lập SHA-256, kích thước và metadata, ZIP 1.062 tệp, AMD64 và 21 nguồn worker. Không phát hiện tệp cấu hình riêng, credential, notebook, dữ liệu, checkpoint hay trọng số. Gói chưa ký. Dùng kênh được IT duyệt và dừng khi có cảnh báo endpoint.

Artifact trong `runtime/r04-dist/0.4.0-rc.3/`.

| Tệp | Byte | SHA-256 |
| --- | ---: | --- |
| `ProductClassifierV2-0.4.0-rc.3-x64-Setup.exe` | 22.957.813 | `54d92f9552f4ced8c5538cd58c88ea41741f289c53d17a8dac2fb3ab25dd197a` |
| `ProductClassifierV2-0.4.0-rc.3-x64-Portable.zip` | 30.399.560 | `1cdb68b694eb4e59fae7136d0486ca28790c9bc11e4d78f87906a0c0f68f46b9` |
| `SHA256.json` | 770 | `c45939abc391b640d4f90add791d44e39236005cedcbfc94e73ca3d81a588dfb` |

Lệnh build trên máy phát triển, từ cây mã sạch của commit build. Hướng dẫn cài dependency đã ghim nằm trong [R04](R04_WINDOWS_PACKAGING.md).

```powershell
& ./packaging/windows/build.ps1 -Python runtime/r04-build-env/Scripts/python.exe `
  -MakeNsis runtime/r04-tools/mingw64/bin/makensis.exe -Version '0.4.0-rc.3'
& ./verification/r05/clean_machine_check.ps1 -DistDir runtime/r04-dist/0.4.0-rc.3
```

## Nghiệm thu AI thật dành cho PO

1. Dùng một scope mới được phê duyệt riêng cho đúng workspace, deployment, ngân sách, ba dòng tổng hợp và host HTTPS được phép. Phê duyệt phải bao gồm Start và đúng một lượt Resume. IT xác nhận app đã triển khai trước khi chọn profile. Việc chọn hồ sơ không tự triển khai app. Dùng [quy trình IT](FINAL_CLOUD_PORTABILITY_RUNBOOK.md) để chuẩn bị scope, profile và credential.
2. Nhận Portable và manifest qua kênh IT. Dùng thư mục mới, chạy khối lệnh dưới đây từ repo hoặc đổi `$dist` thành nơi nhận gói đã duyệt. Sau khi thấy Disconnected, thoát bằng cửa sổ điều khiển. IT đặt `config/modal-profiles.json` và `config/modal-credentials/<profile-id>.json` tại `$data`, cấp ACL theo tài khoản chạy và quản trị viên. Giữ token trong tệp cục bộ. Dùng lại dòng cuối cho mọi lần mở tiếp theo.

   ```powershell
   $dist = 'C:/Users/Admin/Product-Classifier-V2-Codex/runtime/r04-dist/0.4.0-rc.3'
   $zip = Join-Path $dist 'ProductClassifierV2-0.4.0-rc.3-x64-Portable.zip'
   $expected = (Get-Content "$dist/SHA256.json" -Raw | ConvertFrom-Json).artifacts |
     Where-Object name -CEQ (Split-Path $zip -Leaf)
   if (@($expected).Count -ne 1 -or (Get-FileHash $zip).Hash -ne $expected.sha256) { throw 'Sai SHA-256' }
   $case = Join-Path $env:LOCALAPPDATA 'ProductClassifierV2-rc3-po-synthetic'
   if (Test-Path $case) { throw 'Chon thu muc nghiem thu moi' }
   Expand-Archive -LiteralPath $zip -DestinationPath "$case/app"
   $exe = "$case/app/ProductClassifierV2/ProductClassifierV2.exe"
   $data = "$case/data"
   & $exe --data-dir $data
   ```

3. Trong **Cài đặt & Kết nối**, chọn hồ sơ IT, bấm **Kết nối**, rồi **Kiểm tra kết nối**. Đối chiếu workspace/environment/app và phiên bản triển khai đã được server xác minh với hồ sơ IT. Chỉ tiếp tục khi kết nối và scope đạt. Trong **Phân loại mới**, nhập XLSX tổng hợp đã duyệt (sáu trường `provider`, `title`, `product_type`, `size`, `thumbnail`, `designs`), chọn sheet và đúng ba dòng dữ liệu. Trong **Tùy chọn chia đợt xử lý (nâng cao)** đặt giới hạn lượt đầu **2**, chọn **Tắt (tạm dừng để kiểm tra)** và bấm **Phân loại bằng AI thật** một lần.
4. Chờ PARTIAL 2/3 và lưu receipt/hash lượt đầu vào bằng chứng được duyệt. Thoát app, khởi động lại cùng `$data`, chọn lại hồ sơ và deployment gốc, mở phiên trong **Lịch sử phiên** và bấm **Tiếp tục phiên** một lần. Chờ COMPLETED 3/3 và đối chiếu job ID, checkpoint, số dòng nguồn theo lượt và năm export (`Personalized.csv`, `Fixed.csv`, `Failed.csv`, `Combined.csv`, `Combined.xlsx`). Mở Excel native và rà soát thủ công cả ba dòng. Nếu UNKNOWN, dùng binding gốc để đối soát lượt cũ theo runbook, tránh gửi lại.

   Dùng cửa sổ PowerShell lúc kiểm PARTIAL. Đặt `$data` như bước 2. Sau COMPLETED, đối chiếu SHA-256 lượt đầu và ghi nhận SHA-256 lượt hai cùng năm tệp tải xuống. Worker và backend đã kiểm checkpoint cha khi Resume.

   ```powershell
   $id = Read-Host 'Ma job tu man hinh xu ly'
   $matched = @(Get-ChildItem "$data/jobs/c05_jobs" -Directory | Where-Object {
     $meta = Join-Path $_.FullName 'job.json'
     (Test-Path $meta) -and ((Get-Content $meta -Raw | ConvertFrom-Json).job_id -ceq $id)
   })
   if ($matched.Count -ne 1) { throw 'Khong tim thay duy nhat job da chon' }
   $job = $matched[0].FullName
   Get-FileHash "$job/result-a1.zip" -Algorithm SHA256
   ```

5. Sau khi không còn lượt active/UNKNOWN, ngắt kết nối. IT xác nhận workspace không còn lượt hoạt động, ghi nhận usage và đóng scope mới theo hạn lưu đã duyệt. Biên bản cho workspace công ty phải tách khỏi mọi smoke ở workspace nhà phát triển. Ghi nhận riêng danh tính workspace, chủ thể billing và usage của đúng job.

Đợt RC.3 không gọi Modal, cấp credential, thay đổi Secret, deploy hoặc kích hoạt GPU. G6, G7, Resume thật bằng RC.3 và nghiệm thu workspace/billing công ty còn mở. Kết quả kiểm trước đây của rc.2 không thay thế các mục này.
