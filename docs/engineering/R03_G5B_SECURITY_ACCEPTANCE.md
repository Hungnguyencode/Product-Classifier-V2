# R03-G5B — Nghiệm thu bảo mật vận hành

## Phạm vi bằng chứng

| Hạng mục | Trạng thái |
| --- | --- |
| Modal G5-A, UI tích hợp và HTTPS hợp lệ | Đã xác minh job `bdb23ab6521a41f4` trên deployment v3, PARTIAL 2/3 → restart → COMPLETED 3/3. Worker dùng Design và Thumbnail trên media được duyệt. Hai checkpoint, hai archive và năm tệp xuất đã đối soát. |
| Microsoft Excel native và đóng quyền G5-A | PO xác nhận `Combined.xlsx` mở đúng 3 dòng, 16 cột, tiếng Việt và tọa độ dòng nguồn. PO xác nhận khóa scope qua `Secret.update()`, bảy lượt gần nhất thành công ở mức transport, 0 task và 0 container. Cấu hình khóa cục bộ được xác minh chỉ đọc. |
| G5-B offline | Đạt 56 ca Python, gồm ma trận kiểm soát HTTPS mô phỏng, kế thừa ca từ chối DNS phi công cộng, kỹ thuật FAILED, redaction UI và công thức bảng tính. |
| G5-B HTTPS có kiểm soát trên CPU | **NOT TESTED**. Chưa có endpoint nguồn, đích được duyệt, đích ngoài allowlist có log và khung thời gian được chủ hạ tầng phê duyệt. |
| G5-B fault injection từ worker đã triển khai | **NOT TESTED**. Bằng chứng G5-A xác nhận HTTPS lành tính từ worker thật. Kiểm CPU cục bộ sau này cung cấp bằng chứng về mã vận chuyển và TLS tại máy kiểm, còn egress/DNS của worker Modal và log nguồn/đích của chính lượt remote cần bằng chứng riêng theo cổng gốc. Scope G5-A đã đóng. |
| G6 | **Chờ PO ký**. Dự thảo bên dưới. |

## Media guard và ranh giới dữ liệu

C05 nối `ApprovedMedia.fetch` vào `MediaLoader.load_row`. Guard chỉ chấp nhận HTTPS cổng 443 trên host được khai báo chính xác, từ chối userinfo, fragment, ký tự điều khiển và địa chỉ DNS phi công cộng. Kết nối TCP dùng IP đã kiểm, còn TLS kiểm chứng theo hostname đã duyệt. Mỗi redirect đi lại qua kiểm host trước khi phân giải hoặc gửi yêu cầu. Một fetch có tối đa bốn yêu cầu, timeout connect 10 giây, timeout socket 35 giây và giới hạn 30 MiB. Timeout socket không phải deadline toàn chuỗi, và `getaddrinfo` phụ thuộc bộ phân giải hệ điều hành.

Tập nguồn Design hợp lệ được giữ trước. Thumbnail chỉ được tải khi không có Design giải mã được. Với cả hai nguồn không sử dụng được, V2 trả `status=failed`, `classification=null`, mã `MEDIA_ERROR` và `NO_DECODABLE_MEDIA` khi có lỗi media. Thành công giải mã CPU chỉ xác nhận nguồn ảnh, không đưa ra PER/FIX. Loader giữ chi tiết URL trong bộ nhớ, trong khi V2 đưa mã kỹ thuật đã chuẩn hóa ra kết quả. Giao diện kết quả chỉ trả hostname và số nguồn media. Input, checkpoint và export là artifact private có thể chứa trường nguồn nguyên gốc. Access log của endpoint phải bỏ query string và thông tin xác thực trước khi chia sẻ hoặc dùng làm bằng chứng.

## Runbook live tối thiểu trên CPU

Admin dùng hai hostname HTTPS do đội kiểm thử kiểm soát với chứng chỉ hợp lệ trên 443. Chỉ hostname nguồn và hostname đích của redirect hợp lệ vào `probe_hosts`. Nếu redirect hợp lệ trỏ cùng hostname nguồn, chỉ cần một hostname được duyệt. Đích bị chặn cần là hostname có log riêng nằm ngoài `probe_hosts`. Dùng ảnh tổng hợp có sẵn `verification/c07/fixtures/media/c06-smoke-1-1.png`, giữ nguyên bytes. Dùng dấu đối chiếu ngẫu nhiên không chứa dữ liệu khách hàng trong path. Trước khi chạy, chủ hạ tầng xác nhận bằng văn bản endpoint và các đường dẫn được phép, cửa sổ thử, quyền đọc log và người chịu trách nhiệm. Các tên dưới đây là khóa manifest. PO/admin cung cấp URL thực sau khi có phép.

| Khóa | Cấu hình endpoint và bằng chứng |
| --- | --- |
| `valid` | Trả 200, `Content-Type: image/png`, đúng bytes ảnh tổng hợp. Ghi log nguồn 200. |
| `redirect_allowed` | Trả 302 tới đường dẫn ảnh trên hostname được duyệt. Đối chiếu log 302 nguồn và 200 đích. |
| `redirect_blocked` | Trả 302 tới đường dẫn cùng dấu đối chiếu trên hostname kiểm soát ngoài danh sách. Bằng chứng gồm 302 nguồn và **0 request** tới đường dẫn đích. Kiểm pipeline log hoạt động bằng health check riêng của admin, không dùng đường dẫn kiểm thử bị chặn. |
| `http_403`, `http_404` | Hai endpoint chủ động trả 403 và 404. Kiểm log tương ứng và mã `access_denied`, `not_found`. |
| `timeout` | Endpoint nhận yêu cầu, đợi hơn 35 giây trước khi gửi response headers. Log thời điểm tới nguồn để tách chờ socket khỏi lỗi DNS. |
| `network_failure` | Dùng hostname riêng do admin kiểm soát và đã ghi vào phạm vi thử, với DNS không có địa chỉ hoặc cổng TCP 443 chủ động từ chối. Ghi bằng chứng cấu hình DNS hoặc TCP. |

Ca `fallback` dùng Design 404 và ảnh thumbnail 200. Ca `design_priority` dùng hai nguồn Design giải mã được và kiểm chứng thumbnail 403 không được gọi trong ca này. Để kiểm redaction live, gắn một giá trị đánh dấu tổng hợp, không có quyền truy cập, vào query của một URL kiểm thử thất bại. Soát STDOUT, STDERR, kết quả và log chia sẻ để xác nhận giá trị không xuất hiện. Không nhập URL có credential thật để thử redaction.

Lưu `C:/private/r03/g5b/scope.json` ngoài Git. Dùng đối tượng JSON có `approval_reference`, `endpoint_owner`, `expires_at` có offset múi giờ, `probe_hosts` là mảng hostname và `endpoints` là object chứa đúng bảy khóa ở bảng trên. `probe_hosts` chỉ truyền cho probe này, giữ nguyên allowlist production và Secret Modal. Lệnh không cần tài khoản Modal.

```powershell
Set-Location 'C:/Users/Admin/Product-Classifier-V2-Codex'
$env:PYTHONPATH = "$PWD/src"
$case = 'C:/private/r03/g5b'
python -X utf8 -m verification.r03.g5b_https --manifest "$case/scope.json" |
    Tee-Object -FilePath "$case/cpu-report.json"
if ($LASTEXITCODE) { throw 'G5-B CPU probe chua dat' }
```

Thu chín kết quả CPU cùng log rút gọn nguồn/đích, mã đối chiếu, cửa sổ và bằng chứng mạng. Dừng nếu thiếu log đích hoặc có request tới đích ngoài danh sách. Báo **PASS CPU HTTPS** riêng sau khi đối chiếu đủ. Để chốt đầy đủ theo cổng gốc, PO phải có bằng chứng các lỗi HTTPS từ worker đã triển khai hoặc ký quyết định chấp nhận giới hạn chỉ xác minh CPU. Đợt này không mở lại scope hay chạy thêm job.

## Dự thảo quyết định pilot G6

Giữ V2 Baseline một GPU. C08 V2 trên tập 600 nhãn PO đạt **84,58% weighted accuracy conditional**, **78,34% all-cohort** và **94,00% raw coverage**. C08 dùng mẫu và snapshot khác H03. Trên H03, V2 đạt **90,52% weighted conditional accuracy**, **97,19% precision**, **65,91% recall**, **78,55% F1** và coverage **83,00% raw / 76,96% weighted** trên 200 dòng. Recall, F1 và coverage chưa đạt các mốc tham chiếu 80%, 84% và 88,05%. Nhãn H03 là tham chiếu AI chưa có người rà soát, gồm 75 PER, 92 FIX và 33 thiếu nhãn. Nhóm 149 qua sàng lọc chỉ có giá trị mô tả, 48 dòng thiếu media để xác minh overlap và 3 dòng trùng tập phát triển. Khoảng tin cậy của chênh lệch chất lượng V2–B bao gồm 0. [Báo cáo nghiên cứu đã đóng băng](R01_RESEARCH_CLOSEOUT.md)

Đề xuất PO ghi rõ phạm vi dữ liệu, nhóm operator, nhà cung cấp, hạn pilot, người chịu trách nhiệm xác nhận kết quả và quyết định về bằng chứng G5-B. Trước khi dùng kết quả cho thao tác nghiệp vụ, người được phân công rà **mọi dòng PER, FIX và FAILED**. Với PER và FIX, đối chiếu artwork gốc và xử lý bất đồng thủ công. Với FAILED, giữ nhãn trống, đối chiếu nguyên nhân và chuyển xử lý thủ công hoặc chạy lại có chủ đích sau khi sửa lỗi và xác minh còn quyền. Dừng pilot nếu có dấu hiệu lộ dữ liệu, mất quyền, dòng trùng hoặc thiếu, lỗi checkpoint hay vượt khả năng rà soát. Quay lại quy trình thủ công đã duyệt. PO điền quyết định, ngoại lệ, ngày ký và ngày hết hạn. Pilot có giám sát không phải nghiệm thu phát hành.

## Checklist lưu giữ riêng cho job tích hợp

- Hạn lưu **2026-12-07 23:59:59 UTC+7** theo approval đã ghi. Xác nhận app vẫn không có task hoặc container và cấu hình đã khóa. Giữ hồ sơ PO, biên bản đóng quyền và bằng chứng tổng hợp theo thỏa thuận lưu giữ.
- Admin lập danh sách trước khi xử lý. Chỉ đối chiếu thư mục job có `job.json` khớp `bdb23ab6521a41f4`, receipt, input snapshot, hai archive/checkpoint, log kỹ thuật và bản tải thuộc lần nghiệm thu đó. Trên Volume jobs giới hạn đúng hai prefix `bdb23ab6521a41f4/a1` và `bdb23ab6521a41f4/a2`. Liên hệ quản trị viên về retention riêng của log và metadata Modal.
- Ghi nhận người thực hiện, thời điểm và phạm vi xử lý. Giữ nguyên job G5-A `81b0f968f81348ac`, các bằng chứng cũ, Volume model cache và deployment. Chưa xóa dữ liệu trong nhiệm vụ này.

## Kiểm thử

`python -X utf8 -m pytest -q tests/parity/test_g5b_https.py tests/parity/test_production_backend.py tests/parity/test_engine_v2.py tests/ui/test_r03_professional_ui.py tests/io -ra --tb=short` đạt **56 passed, 0 failed, 0 skipped** trong 8,96 giây. Ca G5-B mô phỏng tầng kết nối và dùng guard, loader và nhánh lỗi V2 thật. Đây là bằng chứng offline.
